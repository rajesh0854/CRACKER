import { useState, useEffect, useRef, useCallback } from 'react';
import { ScreenAgentStats, ScreenQualityPreset, ScreenShareStatus } from '../types';

const SCREEN_MAGIC = 0x53; // 'S'
const CODEC_H264 = 1;
const CODEC_JPEG = 2;
const CODEC_WEBP = 3;
const FLAG_KEYFRAME = 0x01;

export interface UseScreenShareOptions {
  sessionCode: string;
  wingmanName: string;
  enabled: boolean;
  autoAccept?: boolean;
  autoControl?: boolean;
  canvasRef: React.RefObject<HTMLCanvasElement | null>;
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
  const [agentStats, setAgentStats] = useState<ScreenAgentStats | null>(null);
  const [clientFps, setClientFps] = useState<number>(0);
  const [frameSize, setFrameSize] = useState<{ width: number; height: number }>({ width: 0, height: 0 });
  const [activeCodecLabel, setActiveCodecLabel] = useState<string>('');
  const [controlNotice, setControlNotice] = useState<string | null>(null);
  const [runnerClipboard, setRunnerClipboard] = useState<string | null>(null);
  const [isViewing, setIsViewing] = useState<boolean>(false);

  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pingTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const noticeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const isUnmountedRef = useRef<boolean>(false);

  // Video decoding refs
  const h264DecoderRef = useRef<any>(null);
  const h264ConfiguredRef = useRef<boolean>(false);
  const h264WaitingKeyframeRef = useRef<boolean>(true);
  const imgDecodingRef = useRef<boolean>(false);
  const pendingImgBlobRef = useRef<{ blob: Blob; w: number; h: number } | null>(null);
  const fpsCounterRef = useRef<{ count: number; lastTs: number }>({ count: 0, lastTs: performance.now() });
  const supportsH264Ref = useRef<boolean>(false);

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

  const recordRenderedFrame = useCallback((w: number, h: number) => {
    if (w > 0 && h > 0) {
      setFrameSize((prev) => (prev.width === w && prev.height === h ? prev : { width: w, height: h }));
    }
    fpsCounterRef.current.count += 1;
    const now = performance.now();
    const dt = now - fpsCounterRef.current.lastTs;
    if (dt >= 1000) {
      setClientFps(Math.round((fpsCounterRef.current.count * 1000) / dt));
      fpsCounterRef.current.count = 0;
      fpsCounterRef.current.lastTs = now;
    }
  }, []);

  const drawFrameToCanvas = useCallback((source: CanvasImageSource, w: number, h: number) => {
    const canvas = canvasRef.current;
    if (!canvas || w <= 0 || h <= 0) return;
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    const ctx = canvas.getContext('2d', { alpha: false });
    if (!ctx) return;
    ctx.drawImage(source, 0, 0, w, h);
    recordRenderedFrame(w, h);
  }, [canvasRef, recordRenderedFrame]);

  const closeH264Decoder = useCallback(() => {
    if (h264DecoderRef.current) {
      try {
        h264DecoderRef.current.close();
      } catch {}
      h264DecoderRef.current = null;
    }
    h264ConfiguredRef.current = false;
    h264WaitingKeyframeRef.current = true;
  }, []);

  const ensureH264Decoder = useCallback((width: number, height: number) => {
    const VD = (window as any).VideoDecoder;
    if (!VD) return null;
    if (!h264DecoderRef.current || h264DecoderRef.current.state === 'closed') {
      h264ConfiguredRef.current = false;
      h264WaitingKeyframeRef.current = true;
      h264DecoderRef.current = new VD({
        output: (frame: any) => {
          try {
            const fw = frame.displayWidth || frame.codedWidth || width;
            const fh = frame.displayHeight || frame.codedHeight || height;
            drawFrameToCanvas(frame, fw, fh);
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
    if (!h264ConfiguredRef.current && h264DecoderRef.current) {
      try {
        h264DecoderRef.current.configure({
          codec: 'avc1.42E01F',
          codedWidth: width,
          codedHeight: height,
          optimizeForLatency: true,
          hardwareAcceleration: 'prefer-hardware',
        });
        h264ConfiguredRef.current = true;
      } catch {
        closeH264Decoder();
        return null;
      }
    }
    return h264DecoderRef.current;
  }, [drawFrameToCanvas, closeH264Decoder, sendJson]);

  const pumpImageBlob = useCallback(async (blob: Blob, w: number, h: number) => {
    if (imgDecodingRef.current) {
      pendingImgBlobRef.current = { blob, w, h };
      return;
    }
    imgDecodingRef.current = true;
    try {
      const bitmap = await createImageBitmap(blob);
      try {
        drawFrameToCanvas(bitmap, bitmap.width || w, bitmap.height || h);
      } finally {
        bitmap.close();
      }
    } catch {
      // Ignore corrupt/partial image frames
    } finally {
      imgDecodingRef.current = false;
      const next = pendingImgBlobRef.current;
      if (next) {
        pendingImgBlobRef.current = null;
        pumpImageBlob(next.blob, next.w, next.h);
      }
    }
  }, [drawFrameToCanvas]);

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
      setActiveCodecLabel('H.264');
      if (h264WaitingKeyframeRef.current && !isKeyframe) {
        return;
      }
      const decoder = ensureH264Decoder(width, height);
      const ChunkCtor = (window as any).EncodedVideoChunk;
      if (!decoder || !ChunkCtor) {
        sendJson({ type: 'configure_stream', codec: 'webp' });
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
      setActiveCodecLabel(codec === CODEC_WEBP ? 'WebP' : 'JPEG');
      const mime = codec === CODEC_WEBP ? 'image/webp' : 'image/jpeg';
      const blob = new Blob([payload], { type: mime });
      pumpImageBlob(blob, width, height);
    }
  }, [ensureH264Decoder, pumpImageBlob, sendJson]);

  // Detect WebCodecs H.264 capability once
  useEffect(() => {
    let cancelled = false;
    const detect = async () => {
      try {
        const VD = (window as any).VideoDecoder;
        if (window.isSecureContext && typeof VD === 'function' && typeof VD.isConfigSupported === 'function') {
          const res = await VD.isConfigSupported({
            codec: 'avc1.42E01F',
            optimizeForLatency: true,
          });
          if (!cancelled) {
            supportsH264Ref.current = Boolean(res?.supported);
          }
        }
      } catch {
        if (!cancelled) supportsH264Ref.current = false;
      }
    };
    detect();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    isUnmountedRef.current = false;
    if (!enabled || !sessionCode) {
      closeH264Decoder();
      setWsConnected(false);
      setIsViewing(false);
      return;
    }

    const connect = () => {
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
      const h264Flag = supportsH264Ref.current ? 1 : 0;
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
          reconnectTimerRef.current = setTimeout(connect, 2000);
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
              setAgentStats({
                fps: Number(data.fps || 0),
                bitrate_kbps: Number(data.bitrate_kbps || 0),
                codec: String(data.codec || ''),
                width: Number(data.width || 0),
                height: Number(data.height || 0),
              });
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

    // Tiny delay to allow async H.264 detection on very first mount
    const initTimer = setTimeout(connect, 60);

    return () => {
      isUnmountedRef.current = true;
      clearTimeout(initTimer);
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
  }, [enabled, sessionCode, wingmanName, autoAccept, autoControl, handleBinaryFrame, closeH264Decoder, showNotice]);

  const isControlling = Boolean(viewerId && status?.controller_id && viewerId === status.controller_id);

  // If Runner grants Accessibility permission live while Wingman is viewing, auto-upgrade to Control!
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
      supports_h264: supportsH264Ref.current,
      auto_control: autoControl,
    });
  }, [sendJson, autoControl]);

  const stopViewing = useCallback(() => {
    setIsViewing(false);
    sendJson({ type: 'stop_view' });
    closeH264Decoder();
  }, [sendJson, closeH264Decoder]);

  const takeControl = useCallback(() => {
    sendJson({ type: 'take_control' });
  }, [sendJson]);

  const releaseControl = useCallback(() => {
    sendJson({ type: 'release_control' });
  }, [sendJson]);

  const configureStream = useCallback((opts: { preset?: ScreenQualityPreset; displayIdx?: number; codec?: string }) => {
    h264WaitingKeyframeRef.current = true;
    sendJson({
      type: 'configure_stream',
      preset: opts.preset,
      display_idx: opts.displayIdx,
      codec: opts.codec,
    });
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

  const ghostType = useCallback((text: string, delayMs: number = 12, stripLeadingIndent: boolean = false) => {
    sendJson({
      type: 'ghost_type',
      text,
      delay_ms: delayMs,
      strip_leading_indent: stripLeadingIndent,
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
    agentStats,
    clientFps,
    frameSize,
    activeCodecLabel,
    controlNotice,
    runnerClipboard,
    isViewing,
    isControlling,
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
