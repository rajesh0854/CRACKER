import { useState, useEffect, useRef, useCallback } from 'react';
import { ScreenQualityPreset, ScreenROIRect, ScreenShareStatus } from '../types';

const SCREEN_MAGIC = 0x53; // 'S'
const CODEC_H264 = 1;
const CODEC_JPEG = 2;
const CODEC_WEBP = 3;
const CODEC_TILE_BATCH = 4;
const FLAG_KEYFRAME = 0x01;

export interface ScreenTelemetry {
  fps: number;
  width: number;
  height: number;
  codecLabel: string;
  bitrateKbps: number;
}

export interface UseScreenShareOptions {
  sessionCode: string;
  wingmanName: string;
  enabled: boolean;
  autoAccept?: boolean;
  autoControl?: boolean;
  canvasRef: React.RefObject<HTMLCanvasElement | null>;
}

async function detectH264Support(): Promise<string | null> {
  try {
    const VD = (window as any).VideoDecoder;
    if (!window.isSecureContext || typeof VD !== 'function' || typeof VD.isConfigSupported !== 'function') {
      return null;
    }
    for (const codec of ['avc1.42E01F', 'avc1.42001f', 'avc1.4d002a']) {
      try {
        const res = await VD.isConfigSupported({ codec, optimizeForLatency: true });
        if (res?.supported) return codec;
      } catch {}
    }
  } catch {}
  return null;
}

export function useScreenShare({
  sessionCode,
  wingmanName,
  enabled,
  autoAccept = true,
  autoControl = true,
  canvasRef,
}: UseScreenShareOptions) {
  const [wsConnected, setWsConnected] = useState(false);
  const [viewerId, setViewerId] = useState<string | null>(null);
  const [status, setStatus] = useState<ScreenShareStatus | null>(null);
  const [hasVideo, setHasVideo] = useState<boolean>(false);
  const [controlNotice, setControlNotice] = useState<string | null>(null);
  const [runnerClipboard, setRunnerClipboard] = useState<string | null>(null);
  const [isViewing, setIsViewing] = useState<boolean>(false);

  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pingTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const noticeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const isUnmountedRef = useRef<boolean>(false);

  // Zero-rerender telemetry ref + subscribers
  const telemetryRef = useRef<ScreenTelemetry>({
    fps: 0,
    width: 0,
    height: 0,
    codecLabel: '',
    bitrateKbps: 0,
  });
  const telemetryListenersRef = useRef<Set<(t: ScreenTelemetry) => void>>(new Set());
  const fpsCounterRef = useRef<{ count: number; bytes: number; lastTs: number }>({
    count: 0,
    bytes: 0,
    lastTs: performance.now(),
  });
  const hasVideoRef = useRef<boolean>(false);

  // Video decoding refs
  const h264CodecStringRef = useRef<string | null>(null);
  const h264DecoderRef = useRef<any>(null);
  const h264ConfiguredRef = useRef<boolean>(false);
  const h264ConfiguredDimsRef = useRef<{ w: number; h: number }>({ w: 0, h: 0 });
  const h264WaitingKeyframeRef = useRef<boolean>(true);
  const imgDecodingRef = useRef<boolean>(false);
  const pendingFrameWorkRef = useRef<(() => Promise<void>) | null>(null);
  const tileWorkQueueRef = useRef<Array<() => Promise<void>>>([]);

  const emitTelemetry = useCallback(() => {
    const snap = { ...telemetryRef.current };
    telemetryListenersRef.current.forEach((fn) => fn(snap));
  }, []);

  const subscribeTelemetry = useCallback((listener: (t: ScreenTelemetry) => void) => {
    telemetryListenersRef.current.add(listener);
    listener({ ...telemetryRef.current });
    return () => {
      telemetryListenersRef.current.delete(listener);
    };
  }, []);

  const showNotice = useCallback((msg: string) => {
    setControlNotice(msg);
    if (noticeTimerRef.current) clearTimeout(noticeTimerRef.current);
    noticeTimerRef.current = setTimeout(() => setControlNotice(null), 4000);
  }, []);

  const sendJson = useCallback((payload: Record<string, any>) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(payload));
    }
  }, []);

  const recordRenderedFrame = useCallback((w: number, h: number, byteLength: number, codecLabel: string) => {
    if (!hasVideoRef.current && w > 0 && h > 0) {
      hasVideoRef.current = true;
      setHasVideo(true);
    }
    telemetryRef.current.width = w;
    telemetryRef.current.height = h;
    telemetryRef.current.codecLabel = codecLabel;
    fpsCounterRef.current.count += 1;
    fpsCounterRef.current.bytes += byteLength;

    const now = performance.now();
    const dt = now - fpsCounterRef.current.lastTs;
    if (dt >= 1000) {
      telemetryRef.current.fps = Math.round((fpsCounterRef.current.count * 1000) / dt);
      telemetryRef.current.bitrateKbps = Math.round((fpsCounterRef.current.bytes * 8) / dt);
      fpsCounterRef.current.count = 0;
      fpsCounterRef.current.bytes = 0;
      fpsCounterRef.current.lastTs = now;
      emitTelemetry();
    }
  }, [emitTelemetry]);

  const drawFullToCanvas = useCallback((source: CanvasImageSource, w: number, h: number, byteLen: number, label: string) => {
    const canvas = canvasRef.current;
    if (!canvas || w <= 0 || h <= 0) return;
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    const ctx = canvas.getContext('2d', { alpha: false });
    if (!ctx) return;
    ctx.drawImage(source, 0, 0, w, h);
    recordRenderedFrame(w, h, byteLen, label);
  }, [canvasRef, recordRenderedFrame]);

  const closeH264Decoder = useCallback(() => {
    if (h264DecoderRef.current) {
      try {
        h264DecoderRef.current.close();
      } catch {}
      h264DecoderRef.current = null;
    }
    h264ConfiguredRef.current = false;
    h264ConfiguredDimsRef.current = { w: 0, h: 0 };
    h264WaitingKeyframeRef.current = true;
  }, []);

  const ensureH264Decoder = useCallback((width: number, height: number) => {
    const VD = (window as any).VideoDecoder;
    const codecStr = h264CodecStringRef.current || 'avc1.42E01F';
    if (!VD) return null;
    if (!h264DecoderRef.current || h264DecoderRef.current.state === 'closed') {
      h264ConfiguredRef.current = false;
      h264WaitingKeyframeRef.current = true;
      h264DecoderRef.current = new VD({
        output: (frame: any) => {
          try {
            const fw = frame.displayWidth || frame.codedWidth || width;
            const fh = frame.displayHeight || frame.codedHeight || height;
            drawFullToCanvas(frame, fw, fh, 0, 'H.264 GPU');
          } finally {
            frame.close();
          }
        },
        error: () => {
          closeH264Decoder();
          sendJson({ type: 'request_keyframe' });
        },
      });
    }
    const dimsChanged = h264ConfiguredDimsRef.current.w !== width || h264ConfiguredDimsRef.current.h !== height;
    if ((!h264ConfiguredRef.current || dimsChanged) && h264DecoderRef.current) {
      try {
        h264DecoderRef.current.configure({
          codec: codecStr,
          codedWidth: width,
          codedHeight: height,
          optimizeForLatency: true,
          hardwareAcceleration: 'prefer-hardware',
        });
        h264ConfiguredRef.current = true;
        h264ConfiguredDimsRef.current = { w: width, h: height };
      } catch {
        closeH264Decoder();
        return null;
      }
    }
    return h264DecoderRef.current;
  }, [drawFullToCanvas, closeH264Decoder, sendJson]);

  const enqueueImageWork = useCallback((work: () => Promise<void>, isTileDelta: boolean = false) => {
    const drainNext = () => {
      imgDecodingRef.current = false;
      const fullNext = pendingFrameWorkRef.current;
      if (fullNext) {
        pendingFrameWorkRef.current = null;
        tileWorkQueueRef.current = [];
        enqueueImageWork(fullNext, false);
        return;
      }
      const tileNext = tileWorkQueueRef.current.shift();
      if (tileNext) {
        enqueueImageWork(tileNext, true);
      }
    };

    if (imgDecodingRef.current) {
      if (isTileDelta) {
        if (tileWorkQueueRef.current.length < 4) {
          tileWorkQueueRef.current.push(work);
        }
      } else {
        tileWorkQueueRef.current = [];
        pendingFrameWorkRef.current = work;
      }
      return;
    }
    imgDecodingRef.current = true;
    work()
      .catch(() => {})
      .finally(drainNext);
  }, []);

  const handleBinaryFrame = useCallback((buffer: ArrayBuffer) => {
    if (buffer.byteLength < 16) return;
    const view = new DataView(buffer);
    if (view.getUint8(0) !== SCREEN_MAGIC) return;

    const codec = view.getUint8(1);
    const flags = view.getUint8(2);
    const width = view.getUint16(4, true);
    const height = view.getUint16(6, true);
    const tsMs = view.getUint32(12, true);
    const isKeyframe = Boolean(flags & FLAG_KEYFRAME);
    const payload = new Uint8Array(buffer, 16);

    if (codec === CODEC_H264) {
      fpsCounterRef.current.bytes += buffer.byteLength;
      if (h264WaitingKeyframeRef.current && !isKeyframe) {
        return;
      }
      const decoder = ensureH264Decoder(width, height);
      const ChunkCtor = (window as any).EncodedVideoChunk;
      if (!decoder || !ChunkCtor) {
        sendJson({ type: 'configure_stream', codec: 'jpeg' });
        return;
      }
      if (isKeyframe) {
        h264WaitingKeyframeRef.current = false;
      }
      try {
        const chunk = new ChunkCtor({
          type: isKeyframe ? 'key' : 'delta',
          timestamp: tsMs * 1000,
          data: payload,
        });
        decoder.decode(chunk);
      } catch {
        h264WaitingKeyframeRef.current = true;
        sendJson({ type: 'request_keyframe' });
      }
    } else if (codec === CODEC_WEBP || codec === CODEC_JPEG) {
      const mime = codec === CODEC_WEBP ? 'image/webp' : 'image/jpeg';
      const label = codec === CODEC_WEBP ? 'WebP' : 'JPEG';
      const blob = new Blob([payload], { type: mime });
      const byteLen = buffer.byteLength;
      enqueueImageWork(async () => {
        const bitmap = await createImageBitmap(blob);
        try {
          drawFullToCanvas(bitmap, bitmap.width || width, bitmap.height || height, byteLen, label);
        } finally {
          bitmap.close();
        }
      });
    } else if (codec === CODEC_TILE_BATCH) {
      if (payload.byteLength < 4) return;
      const pview = new DataView(buffer, 16);
      const tileCount = pview.getUint16(0, true);
      const tileCodec = pview.getUint8(2);
      const mime = tileCodec === CODEC_WEBP ? 'image/webp' : 'image/jpeg';
      const label = tileCodec === CODEC_WEBP ? 'WebP Δ' : 'JPEG Δ';

      const tiles: Array<{ tx: number; ty: number; tw: number; th: number; blob: Blob }> = [];
      let off = 4;
      for (let i = 0; i < tileCount; i++) {
        if (off + 12 > payload.byteLength) break;
        const tx = pview.getUint16(off, true);
        const ty = pview.getUint16(off + 2, true);
        const tw = pview.getUint16(off + 4, true);
        const th = pview.getUint16(off + 6, true);
        const len = pview.getUint32(off + 8, true);
        off += 12;
        if (off + len > payload.byteLength) break;
        const slice = new Uint8Array(buffer, 16 + off, len);
        tiles.push({ tx, ty, tw, th, blob: new Blob([slice], { type: mime }) });
        off += len;
      }
      if (tiles.length === 0) return;

      const byteLen = buffer.byteLength;
      enqueueImageWork(async () => {
        const bitmaps = await Promise.all(tiles.map((t) => createImageBitmap(t.blob)));
        try {
          const canvas = canvasRef.current;
          if (!canvas) return;
          if (canvas.width !== width || canvas.height !== height) {
            canvas.width = width;
            canvas.height = height;
          }
          const ctx = canvas.getContext('2d', { alpha: false });
          if (!ctx) return;
          for (let i = 0; i < tiles.length; i++) {
            const t = tiles[i];
            ctx.drawImage(bitmaps[i], t.tx, t.ty, t.tw, t.th);
          }
          recordRenderedFrame(width, height, byteLen, label);
        } finally {
          for (const bm of bitmaps) bm.close();
        }
      }, true);
    }
  }, [ensureH264Decoder, enqueueImageWork, drawFullToCanvas, canvasRef, recordRenderedFrame, sendJson]);

  useEffect(() => {
    isUnmountedRef.current = false;
    if (!enabled || !sessionCode) {
      closeH264Decoder();
      setWsConnected(false);
      setIsViewing(false);
      hasVideoRef.current = false;
      setHasVideo(false);
      return;
    }

    const connect = async () => {
      if (isUnmountedRef.current) return;

      // Await WebCodecs H.264 probe cleanly BEFORE opening WebSocket (fixes 60ms race)
      if (h264CodecStringRef.current === null) {
        h264CodecStringRef.current = await detectH264Support();
      }
      if (isUnmountedRef.current) return;

      if (wsRef.current) {
        try {
          wsRef.current.onopen = null;
          wsRef.current.onclose = null;
          wsRef.current.onerror = null;
          wsRef.current.onmessage = null;
          wsRef.current.close();
        } catch {}
      }

      const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const host = window.location.host;
      const h264Flag = h264CodecStringRef.current ? 1 : 0;
      const autoAcceptFlag = autoAccept ? 1 : 0;
      const autoControlFlag = autoControl ? 1 : 0;
      const wsUrl = `${protocol}//${host}/ws/screen/${sessionCode.toUpperCase()}/wingman?name=${encodeURIComponent(
        wingmanName || 'Wingman'
      )}&h264=${h264Flag}&auto_accept=${autoAcceptFlag}&auto_control=${autoControlFlag}`;

      const ws = new WebSocket(wsUrl);
      ws.binaryType = 'arraybuffer';
      wsRef.current = ws;

      ws.onopen = () => {
        setWsConnected(true);
        if (autoAccept) setIsViewing(true);
        if (pingTimerRef.current) clearInterval(pingTimerRef.current);
        pingTimerRef.current = setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: 'ping', time: Date.now() }));
          }
        }, 10000);
      };

      ws.onclose = () => {
        setWsConnected(false);
        if (pingTimerRef.current) clearInterval(pingTimerRef.current);
        if (!isUnmountedRef.current && enabled) {
          if (reconnectTimerRef.current) clearTimeout(reconnectTimerRef.current);
          reconnectTimerRef.current = setTimeout(() => {
            connect();
          }, 2000);
        }
      };

      ws.onmessage = (event) => {
        if (event.data instanceof ArrayBuffer) {
          handleBinaryFrame(event.data);
          return;
        }
        try {
          const data = JSON.parse(event.data);
          switch (data.type) {
            case 'screen_welcome':
              setViewerId(data.viewer_id || null);
              setStatus(data);
              break;
            case 'screen_status':
              setStatus(data);
              break;
            case 'agent_stats':
              if (data.bitrate_kbps) {
                telemetryRef.current.bitrateKbps = Number(data.bitrate_kbps);
                emitTelemetry();
              }
              break;
            case 'control_revoked':
              showNotice(data.reason ? `Control released: ${data.reason}` : 'Control released');
              break;
            case 'control_denied':
              showNotice(data.reason || 'Control denied');
              break;
            case 'clipboard_data':
              setRunnerClipboard(String(data.text || ''));
              break;
            default:
              break;
          }
        } catch {}
      };
    };

    connect();

    return () => {
      isUnmountedRef.current = true;
      if (reconnectTimerRef.current) clearTimeout(reconnectTimerRef.current);
      if (pingTimerRef.current) clearInterval(pingTimerRef.current);
      if (noticeTimerRef.current) clearTimeout(noticeTimerRef.current);
      if (wsRef.current) {
        try {
          wsRef.current.close();
        } catch {}
        wsRef.current = null;
      }
      closeH264Decoder();
    };
  }, [enabled, sessionCode, wingmanName, autoAccept, autoControl, handleBinaryFrame, closeH264Decoder, showNotice, emitTelemetry]);

  const isControlling = Boolean(viewerId && status?.controller_id && viewerId === status.controller_id);

  // Auto-upgrade from View-Only to Control when Runner grants Accessibility permission live
  const prevCanControlRef = useRef<boolean>(false);
  useEffect(() => {
    const canNow = Boolean(status?.can_control);
    if (canNow && !prevCanControlRef.current && autoControl && isViewing && !status?.controller_id) {
      sendJson({ type: 'take_control' });
    }
    prevCanControlRef.current = canNow;
  }, [status?.can_control, status?.controller_id, autoControl, isViewing, sendJson]);

  const acceptShare = useCallback((preset?: ScreenQualityPreset, displayIdx?: number) => {
    setIsViewing(true);
    h264WaitingKeyframeRef.current = true;
    sendJson({
      type: 'accept_share',
      preset,
      display_idx: displayIdx,
      supports_h264: Boolean(h264CodecStringRef.current),
      auto_control: autoControl,
    });
  }, [sendJson, autoControl]);

  const stopViewing = useCallback(() => {
    setIsViewing(false);
    hasVideoRef.current = false;
    setHasVideo(false);
    sendJson({ type: 'stop_view' });
    closeH264Decoder();
  }, [sendJson, closeH264Decoder]);

  const takeControl = useCallback(() => {
    sendJson({ type: 'take_control' });
  }, [sendJson]);

  const releaseControl = useCallback(() => {
    sendJson({ type: 'release_control' });
  }, [sendJson]);

  const configureStream = useCallback((opts: {
    preset?: ScreenQualityPreset;
    displayIdx?: number;
    codec?: string;
    roi?: ScreenROIRect | null;
  }) => {
    h264WaitingKeyframeRef.current = true;
    const payload: Record<string, any> = { type: 'configure_stream' };
    if (opts.preset !== undefined) payload.preset = opts.preset;
    if (opts.displayIdx !== undefined) payload.display_idx = opts.displayIdx;
    if (opts.codec !== undefined) payload.codec = opts.codec;
    if ('roi' in opts) payload.roi = opts.roi;
    sendJson(payload);
  }, [sendJson]);

  const sendInput = useCallback((inputPayload: Record<string, any>) => {
    sendJson({ type: 'input', ...inputPayload });
  }, [sendJson]);

  const sendReleaseAllKeys = useCallback(() => {
    sendJson({ type: 'release_all_keys' });
  }, [sendJson]);

  const sendClipboard = useCallback((text: string, autoPaste: boolean = false) => {
    sendJson({ type: 'clipboard_set', text, auto_paste: autoPaste });
  }, [sendJson]);

  const requestRunnerClipboard = useCallback(() => {
    sendJson({ type: 'clipboard_get' });
  }, [sendJson]);

  const ghostType = useCallback((
    text: string,
    delayMs: number = 24,
    stripLeadingIndent: boolean = false,
    smartIndent: boolean = true,
    humanJitter: boolean = true,
  ) => {
    sendJson({
      type: 'ghost_type',
      text,
      delay_ms: delayMs,
      strip_leading_indent: stripLeadingIndent,
      smart_indent: smartIndent,
      human_jitter: humanJitter,
    });
  }, [sendJson]);

  const captureSnapshot = useCallback((crop?: { nx: number; ny: number; nw: number; nh: number }): string | null => {
    const canvas = canvasRef.current;
    if (!canvas || canvas.width === 0 || canvas.height === 0) return null;
    if (!crop || crop.nw < 0.02 || crop.nh < 0.02) {
      return canvas.toDataURL('image/jpeg', 0.9);
    }
    const sx = Math.max(0, Math.floor(crop.nx * canvas.width));
    const sy = Math.max(0, Math.floor(crop.ny * canvas.height));
    const sw = Math.max(16, Math.min(canvas.width - sx, Math.floor(crop.nw * canvas.width)));
    const sh = Math.max(16, Math.min(canvas.height - sy, Math.floor(crop.nh * canvas.height)));
    const off = document.createElement('canvas');
    off.width = sw;
    off.height = sh;
    const octx = off.getContext('2d');
    if (!octx) return null;
    octx.drawImage(canvas, sx, sy, sw, sh, 0, 0, sw, sh);
    return off.toDataURL('image/jpeg', 0.92);
  }, [canvasRef]);

  return {
    wsConnected,
    viewerId,
    status,
    hasVideo,
    controlNotice,
    runnerClipboard,
    isViewing,
    isControlling,
    subscribeTelemetry,
    acceptShare,
    stopViewing,
    takeControl,
    releaseControl,
    configureStream,
    sendInput,
    sendReleaseAllKeys,
    sendClipboard,
    requestRunnerClipboard,
    ghostType,
    captureSnapshot,
  };
}
