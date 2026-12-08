import React, { useState, useRef, useEffect, useCallback } from 'react';
import { ScreenQualityPreset } from '../../types';
import { useScreenShare } from '../../hooks/useScreenShare';
import {
  Monitor,
  MousePointer2,
  Hand,
  Maximize2,
  Minimize2,
  ExternalLink,
  X,
  Clipboard,
  Keyboard,
  Camera,
  Crop,
  Sliders,
  ShieldAlert,
  Play,
  Square,
  Download,
  Send,
  Sparkles,
} from 'lucide-react';

type ScreenShareHandle = ReturnType<typeof useScreenShare>;

interface RemoteScreenPaneProps {
  sessionCode: string;
  wingmanName: string;
  canvasRef: React.RefObject<HTMLCanvasElement | null>;
  screen: ScreenShareHandle;
  isPopout?: boolean;
  isExpanded?: boolean;
  onToggleExpand?: () => void;
  onClose?: () => void;
  onSnapToAi?: (imageDataUrl: string, mode: 'coding' | 'qa') => void;
}

const SPECIAL_COMBOS: Array<{ label: string; codes: string[] }> = [
  { label: 'Ctrl + C (Copy / Interrupt)', codes: ['ControlLeft', 'KeyC'] },
  { label: 'Ctrl + V (Paste)', codes: ['ControlLeft', 'KeyV'] },
  { label: 'Ctrl + Shift + V', codes: ['ControlLeft', 'ShiftLeft', 'KeyV'] },
  { label: 'Cmd + Space (Spotlight)', codes: ['MetaLeft', 'Space'] },
  { label: 'Alt + Tab (Switch App)', codes: ['AltLeft', 'Tab'] },
  { label: 'Cmd + Tab (macOS Switch)', codes: ['MetaLeft', 'Tab'] },
  { label: 'Escape', codes: ['Escape'] },
];

export const RemoteScreenPane: React.FC<RemoteScreenPaneProps> = ({
  sessionCode,
  wingmanName,
  canvasRef,
  screen,
  isPopout = false,
  isExpanded = false,
  onToggleExpand,
  onClose,
  onSnapToAi,
}) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);

  const [canvasFocused, setCanvasFocused] = useState(false);
  const [smartShortcuts, setSmartShortcuts] = useState(true);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [showSpecialKeys, setShowSpecialKeys] = useState(false);
  const [showClipboardDrawer, setShowClipboardDrawer] = useState(false);
  const [clipDraft, setClipDraft] = useState('');
  const [stripIndent, setStripIndent] = useState(false);
  const [cropMode, setCropMode] = useState(false);
  const [cropDrag, setCropDrag] = useState<{ x0: number; y0: number; x1: number; y1: number } | null>(null);
  const [snapFeedback, setSnapFeedback] = useState<string | null>(null);

  // Coalesced 60Hz mouse move queue
  const pendingMoveRef = useRef<{ nx: number; ny: number } | null>(null);
  const rafMoveIdRef = useRef<number | null>(null);

  const {
    wsConnected,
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
  } = screen;

  // Compute normalized [0..1] coordinates relative to the actual rendered video rect inside <canvas>
  const getNormalizedCoords = useCallback((clientX: number, clientY: number): { nx: number; ny: number } | null => {
    const canvas = canvasRef.current;
    if (!canvas) return null;
    const rect = canvas.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return null;

    const vidW = canvas.width || rect.width;
    const vidH = canvas.height || rect.height;
    const elemAspect = rect.width / rect.height;
    const vidAspect = vidW / vidH;

    let drawW = rect.width;
    let drawH = rect.height;
    let offsetX = 0;
    let offsetY = 0;

    if (elemAspect > vidAspect) {
      drawW = rect.height * vidAspect;
      offsetX = (rect.width - drawW) / 2;
    } else {
      drawH = rect.width / vidAspect;
      offsetY = (rect.height - drawH) / 2;
    }

    const nx = (clientX - rect.left - offsetX) / drawW;
    const ny = (clientY - rect.top - offsetY) / drawH;
    return {
      nx: Math.max(0, Math.min(1, nx)),
      ny: Math.max(0, Math.min(1, ny)),
    };
  }, [canvasRef]);

  // Flush coalesced mouse move at display refresh rate
  const scheduleMoveSend = useCallback((nx: number, ny: number) => {
    pendingMoveRef.current = { nx, ny };
    if (rafMoveIdRef.current !== null) return;
    rafMoveIdRef.current = requestAnimationFrame(() => {
      rafMoveIdRef.current = null;
      const pt = pendingMoveRef.current;
      pendingMoveRef.current = null;
      if (pt && isControlling) {
        sendInput({ kind: 'mouse_move', nx: pt.nx, ny: pt.ny });
      }
    });
  }, [isControlling, sendInput]);

  useEffect(() => {
    return () => {
      if (rafMoveIdRef.current !== null) cancelAnimationFrame(rafMoveIdRef.current);
    };
  }, []);

  // Stuck-key safety watchdog on browser blur / tab switch
  useEffect(() => {
    const handleWindowBlur = () => {
      if (isControlling) {
        sendReleaseAllKeys();
        setCanvasFocused(false);
      }
    };
    const handleFsChange = () => {
      setIsFullscreen(Boolean(document.fullscreenElement));
    };
    window.addEventListener('blur', handleWindowBlur);
    document.addEventListener('fullscreenchange', handleFsChange);
    return () => {
      window.removeEventListener('blur', handleWindowBlur);
      document.removeEventListener('fullscreenchange', handleFsChange);
    };
  }, [isControlling, sendReleaseAllKeys]);

  // Populate clipboard drawer when Runner clipboard arrives
  useEffect(() => {
    if (runnerClipboard !== null) {
      setClipDraft(runnerClipboard);
    }
  }, [runnerClipboard]);

  const handleToggleFullscreen = async () => {
    try {
      if (!document.fullscreenElement) {
        await containerRef.current?.requestFullscreen();
      } else {
        await document.exitFullscreen();
      }
    } catch {}
  };

  const handleOpenPopout = () => {
    const url = `/screen?session=${encodeURIComponent(sessionCode)}&name=${encodeURIComponent(wingmanName)}`;
    window.open(url, `cracker_screen_${sessionCode}`, 'width=1280,height=800,menubar=no,toolbar=no,location=no');
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const pt = getNormalizedCoords(e.clientX, e.clientY);
    if (!pt) return;

    if (cropMode) {
      e.preventDefault();
      e.currentTarget.setPointerCapture(e.pointerId);
      setCropDrag({ x0: pt.nx, y0: pt.ny, x1: pt.nx, y1: pt.ny });
      return;
    }

    if (!isControlling) return;
    e.preventDefault();
    stageRef.current?.focus();
    setCanvasFocused(true);
    e.currentTarget.setPointerCapture(e.pointerId);

    const btn = e.button === 2 ? 'right' : e.button === 1 ? 'middle' : 'left';
    sendInput({ kind: 'mouse_click', action: 'down', button: btn, nx: pt.nx, ny: pt.ny });
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const pt = getNormalizedCoords(e.clientX, e.clientY);
    if (!pt) return;

    if (cropMode && cropDrag) {
      setCropDrag((prev) => (prev ? { ...prev, x1: pt.nx, y1: pt.ny } : null));
      return;
    }

    if (!isControlling) return;
    scheduleMoveSend(pt.nx, pt.ny);
  };

  const handlePointerUp = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const pt = getNormalizedCoords(e.clientX, e.clientY);
    if (e.currentTarget.hasPointerCapture(e.pointerId)) {
      e.currentTarget.releasePointerCapture(e.pointerId);
    }

    if (cropMode && cropDrag) {
      const nx = Math.min(cropDrag.x0, cropDrag.x1);
      const ny = Math.min(cropDrag.y0, cropDrag.y1);
      const nw = Math.abs(cropDrag.x1 - cropDrag.x0);
      const nh = Math.abs(cropDrag.y1 - cropDrag.y0);
      setCropDrag(null);
      setCropMode(false);
      if (nw >= 0.03 && nh >= 0.03 && onSnapToAi) {
        const snap = captureSnapshot({ nx, ny, nw, nh });
        if (snap) {
          onSnapToAi(snap, 'coding');
          setSnapFeedback('Cropped region sent to AI Co-Pilot');
          setTimeout(() => setSnapFeedback(null), 2500);
        }
      }
      return;
    }

    if (!isControlling || !pt) return;
    e.preventDefault();
    const btn = e.button === 2 ? 'right' : e.button === 1 ? 'middle' : 'left';
    sendInput({ kind: 'mouse_click', action: 'up', button: btn, nx: pt.nx, ny: pt.ny });
  };

  const handleWheel = (e: React.WheelEvent<HTMLCanvasElement>) => {
    if (!isControlling || cropMode) return;
    e.preventDefault();
    const pt = getNormalizedCoords(e.clientX, e.clientY);
    sendInput({
      kind: 'wheel',
      dx: e.deltaX,
      dy: e.deltaY,
      nx: pt?.nx,
      ny: pt?.ny,
    });
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (!isControlling || !canvasFocused) return;
    // Emergency unfocus escape hatch: Ctrl+Shift+Escape
    if (e.ctrlKey && e.shiftKey && e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      sendReleaseAllKeys();
      setCanvasFocused(false);
      stageRef.current?.blur();
      return;
    }
    e.preventDefault();
    e.stopPropagation();
    sendInput({
      kind: 'key',
      action: 'down',
      code: e.code,
      key: e.key,
      repeat: e.repeat,
      smart_shortcuts: smartShortcuts,
      mods: {
        ctrl: e.ctrlKey,
        alt: e.altKey,
        shift: e.shiftKey,
        meta: e.metaKey,
      },
    });
  };

  const handleKeyUp = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (!isControlling || !canvasFocused) return;
    e.preventDefault();
    e.stopPropagation();
    sendInput({
      kind: 'key',
      action: 'up',
      code: e.code,
      key: e.key,
      smart_shortcuts: smartShortcuts,
      mods: {
        ctrl: e.ctrlKey,
        alt: e.altKey,
        shift: e.shiftKey,
        meta: e.metaKey,
      },
    });
  };

  const handleFullSnap = (mode: 'coding' | 'qa') => {
    if (!onSnapToAi) return;
    const snap = captureSnapshot();
    if (snap) {
      onSnapToAi(snap, mode);
      setSnapFeedback(mode === 'coding' ? 'Screen snapped to Coding AI' : 'Screen snapped to Theory AI');
      setTimeout(() => setSnapFeedback(null), 2500);
    }
  };

  const displays = status?.displays || [];
  const activePreset = (status?.active_preset as ScreenQualityPreset) || 'crisp';
  const agentOnline = Boolean(status?.available);
  const canControl = Boolean(status?.can_control);
  const pausedByRunner = Boolean(status?.paused_by_runner);
  const localYield = Boolean(status?.local_input_yield);
  const otherController = status?.controller_name && !isControlling ? status.controller_name : null;

  return (
    <div
      ref={containerRef}
      className={`flex flex-col h-full min-h-0 rounded-2xl border overflow-hidden transition-colors ${
        isControlling && canvasFocused
          ? 'border-emerald-500 ring-2 ring-emerald-500/40 bg-neutral-950'
          : isControlling
          ? 'border-amber-500/70 bg-neutral-950'
          : 'border-neutral-200 dark:border-neutral-800 bg-neutral-950'
      }`}
    >
      {/* Top Control HUD */}
      <div className="px-2.5 py-2 bg-neutral-900 border-b border-neutral-800 flex flex-wrap items-center justify-between gap-2 text-neutral-100 flex-shrink-0">
        <div className="flex items-center gap-2 flex-wrap">
          <div className="flex items-center gap-1.5 text-xs font-mono font-bold">
            <Monitor className="w-3.5 h-3.5 text-indigo-400" />
            <span>REMOTE SCREEN</span>
            {status?.agent_os && (
              <span className="px-1.5 py-0.5 rounded bg-neutral-800 text-[10px] text-neutral-300 uppercase">
                {status.agent_os}
              </span>
            )}
          </div>

          {/* Live Status Pill */}
          {!wsConnected ? (
            <span className="px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-neutral-800 text-neutral-400">
              CONNECTING...
            </span>
          ) : !agentOnline ? (
            <span className="px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-neutral-800 text-amber-400">
              AGENT OFFLINE
            </span>
          ) : pausedByRunner ? (
            <span className="px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-rose-600/20 text-rose-400 border border-rose-500/40">
              PAUSED BY RUNNER
            </span>
          ) : localYield ? (
            <span className="px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-amber-500/20 text-amber-300 border border-amber-500/40 animate-pulse">
              RUNNER MOVING MOUSE
            </span>
          ) : isControlling ? (
            <span className="px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-emerald-500/20 text-emerald-300 border border-emerald-500/50 flex items-center gap-1">
              <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
              <span>{canvasFocused ? 'CONTROL LOCKED' : 'CONTROL READY'}</span>
            </span>
          ) : otherController ? (
            <span className="px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-amber-500/20 text-amber-300">
              CONTROLLED BY {otherController}
            </span>
          ) : isViewing ? (
            <span className="px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-indigo-500/20 text-indigo-300 border border-indigo-500/40">
              VIEW ONLY
            </span>
          ) : (
            <span className="px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-neutral-800 text-neutral-300">
              STANDBY
            </span>
          )}

          {/* Primary Accept / Take Control / Release Action */}
          {agentOnline && !isViewing && !pausedByRunner && (
            <button
              type="button"
              onClick={() => acceptShare(activePreset)}
              className="px-2.5 py-1 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-[11px] font-semibold flex items-center gap-1 transition"
            >
              <Play className="w-3 h-3" />
              <span>Start Viewing</span>
            </button>
          )}

          {agentOnline && isViewing && !pausedByRunner && (
            isControlling ? (
              <button
                type="button"
                onClick={releaseControl}
                className="px-2.5 py-1 rounded-lg bg-amber-600 hover:bg-amber-500 text-white text-[11px] font-semibold flex items-center gap-1 transition"
              >
                <Hand className="w-3 h-3" />
                <span>Release Control</span>
              </button>
            ) : (
              <button
                type="button"
                disabled={!canControl}
                onClick={takeControl}
                title={canControl ? 'Take mouse & keyboard control of Runner machine' : (status?.control_reason || 'Remote control unavailable on Runner')}
                className="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-white text-[11px] font-semibold flex items-center gap-1 transition"
              >
                <MousePointer2 className="w-3 h-3" />
                <span>{otherController ? 'Take Over Control' : 'Take Control'}</span>
              </button>
            )
          )}
        </div>

        {/* Right Toolbar Controls */}
        <div className="flex items-center gap-1.5 flex-wrap relative">
          {/* Quality Preset Selector */}
          {agentOnline && isViewing && (
            <div className="flex items-center gap-1 bg-neutral-800 rounded-lg px-1.5 py-0.5 border border-neutral-700">
              <Sliders className="w-3 h-3 text-neutral-400" />
              <select
                value={activePreset}
                onChange={(e) => configureStream({ preset: e.target.value as ScreenQualityPreset })}
                className="bg-transparent text-[11px] font-mono text-neutral-200 focus:outline-none cursor-pointer"
                title="Stream Quality Preset"
              >
                <option value="crisp" className="bg-neutral-900">Crisp Code</option>
                <option value="smooth" className="bg-neutral-900">Smooth 30fps</option>
                <option value="low_bw" className="bg-neutral-900">Low BW</option>
              </select>
            </div>
          )}

          {/* Monitor Picker (multi-monitor Runners) */}
          {displays.length > 1 && isViewing && (
            <select
              value={status?.active_display ?? 0}
              onChange={(e) => configureStream({ displayIdx: Number(e.target.value) })}
              className="bg-neutral-800 border border-neutral-700 rounded-lg px-2 py-1 text-[11px] font-mono text-neutral-200 focus:outline-none cursor-pointer"
              title="Select Runner Monitor"
            >
              {displays.map((d) => (
                <option key={d.id} value={d.id} className="bg-neutral-900">
                  {d.name} ({d.logical_width}×{d.logical_height})
                </option>
              ))}
            </select>
          )}

          {/* Smart OS Shortcut Mapping Toggle */}
          {isControlling && (
            <button
              type="button"
              onClick={() => setSmartShortcuts((v) => !v)}
              title="Auto-map Cmd ↔ Ctrl across macOS & Ubuntu"
              className={`px-2 py-1 rounded-lg text-[10px] font-mono font-bold border transition ${
                smartShortcuts
                  ? 'bg-emerald-600/20 border-emerald-500/50 text-emerald-300'
                  : 'bg-neutral-800 border-neutral-700 text-neutral-400'
              }`}
            >
              Cmd↔Ctrl
            </button>
          )}

          {/* Special Keys Dropdown */}
          {isControlling && (
            <div className="relative">
              <button
                type="button"
                onClick={() => {
                  setShowSpecialKeys((v) => !v);
                  setShowClipboardDrawer(false);
                }}
                className="px-2 py-1 rounded-lg bg-neutral-800 hover:bg-neutral-700 border border-neutral-700 text-[11px] font-medium flex items-center gap-1"
                title="Send OS-intercepted key combos"
              >
                <Keyboard className="w-3 h-3" />
                <span className="hidden xl:inline">Keys</span>
              </button>
              {showSpecialKeys && (
                <div className="absolute right-0 mt-1.5 w-52 rounded-xl bg-neutral-900 border border-neutral-700 shadow-2xl p-1.5 z-40 space-y-1">
                  {SPECIAL_COMBOS.map((combo) => (
                    <button
                      key={combo.label}
                      type="button"
                      onClick={() => {
                        sendInput({ kind: 'combo', codes: combo.codes });
                        setShowSpecialKeys(false);
                      }}
                      className="w-full text-left px-2.5 py-1.5 rounded-lg hover:bg-neutral-800 text-[11px] font-mono text-neutral-200 transition"
                    >
                      {combo.label}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Clipboard & Ghost-Type Drawer */}
          {agentOnline && canControl && (
            <button
              type="button"
              onClick={() => {
                setShowClipboardDrawer((v) => !v);
                setShowSpecialKeys(false);
              }}
              className={`px-2 py-1 rounded-lg border text-[11px] font-medium flex items-center gap-1 transition ${
                showClipboardDrawer
                  ? 'bg-indigo-600 border-indigo-500 text-white'
                  : 'bg-neutral-800 hover:bg-neutral-700 border-neutral-700 text-neutral-200'
              }`}
              title="Clipboard Sync & Ghost-Type Injector"
            >
              <Clipboard className="w-3 h-3" />
              <span className="hidden xl:inline">Paste / Type</span>
            </button>
          )}

          {/* Snap-to-AI Actions */}
          {onSnapToAi && isViewing && frameSize.width > 0 && (
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => handleFullSnap('coding')}
                className="px-2 py-1 rounded-lg bg-violet-600/80 hover:bg-violet-500 text-white text-[11px] font-semibold flex items-center gap-1 transition"
                title="Capture Runner screen and solve in Coding AI"
              >
                <Camera className="w-3 h-3" />
                <span className="hidden xl:inline">Snap AI</span>
              </button>
              <button
                type="button"
                onClick={() => setCropMode((v) => !v)}
                className={`p-1.5 rounded-lg border transition ${
                  cropMode
                    ? 'bg-amber-500 border-amber-400 text-neutral-950'
                    : 'bg-neutral-800 hover:bg-neutral-700 border-neutral-700 text-neutral-200'
                }`}
                title="Drag a box on Runner screen to crop & send to Coding AI"
              >
                <Crop className="w-3.5 h-3.5" />
              </button>
            </div>
          )}

          {/* Theater Expand / Fullscreen / Pop-out */}
          {onToggleExpand && !isPopout && (
            <button
              type="button"
              onClick={onToggleExpand}
              className="p-1.5 rounded-lg bg-neutral-800 hover:bg-neutral-700 border border-neutral-700 text-neutral-200"
              title={isExpanded ? 'Return to Split View' : 'Expand Theater View'}
            >
              {isExpanded ? <Minimize2 className="w-3.5 h-3.5" /> : <Maximize2 className="w-3.5 h-3.5" />}
            </button>
          )}

          <button
            type="button"
            onClick={handleToggleFullscreen}
            className="p-1.5 rounded-lg bg-neutral-800 hover:bg-neutral-700 border border-neutral-700 text-neutral-200"
            title={isFullscreen ? 'Exit Fullscreen' : 'Fullscreen Remote Control'}
          >
            {isFullscreen ? <Minimize2 className="w-3.5 h-3.5" /> : <Maximize2 className="w-3.5 h-3.5" />}
          </button>

          {!isPopout && (
            <button
              type="button"
              onClick={handleOpenPopout}
              className="p-1.5 rounded-lg bg-neutral-800 hover:bg-neutral-700 border border-neutral-700 text-neutral-200"
              title="Pop out Remote Screen to a 2nd monitor window"
            >
              <ExternalLink className="w-3.5 h-3.5" />
            </button>
          )}

          {isViewing && (
            <button
              type="button"
              onClick={stopViewing}
              className="p-1.5 rounded-lg bg-neutral-800 hover:bg-rose-600 border border-neutral-700 text-neutral-200 transition"
              title="Stop streaming (returns Runner to 0% CPU Standby)"
            >
              <Square className="w-3.5 h-3.5" />
            </button>
          )}

          {onClose && !isPopout && (
            <button
              type="button"
              onClick={() => {
                stopViewing();
                onClose();
              }}
              className="p-1.5 rounded-lg bg-neutral-800 hover:bg-neutral-700 border border-neutral-700 text-neutral-300"
              title="Close Screen Pane"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Actionable Permission / View-Only Explanation Banner */}
      {agentOnline && isViewing && !canControl && !pausedByRunner && (
        <div className="px-3 py-1.5 bg-amber-950/90 border-b border-amber-700/60 flex items-center gap-2 text-[11px] font-mono text-amber-200 flex-shrink-0">
          <ShieldAlert className="w-3.5 h-3.5 text-amber-400 flex-shrink-0" />
          <span>
            <strong>View-Only:</strong>{' '}
            {status?.control_reason || 'Enable Accessibility permission on the Runner machine to unlock mouse & keyboard control (activates automatically once granted).'}
          </span>
        </div>
      )}

      {/* Optional Clipboard & Ghost-Type Drawer */}
      {showClipboardDrawer && (
        <div className="px-3 py-2.5 bg-neutral-900/95 border-b border-neutral-800 space-y-2 flex-shrink-0">
          <div className="flex items-center justify-between text-[11px] font-mono text-neutral-300">
            <span className="font-bold">CLIPBOARD SYNC & GHOST-TYPE INJECTOR</span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={requestRunnerClipboard}
                className="px-2 py-0.5 rounded bg-neutral-800 hover:bg-neutral-700 border border-neutral-700 text-[10px] flex items-center gap-1"
              >
                <Download className="w-3 h-3" />
                <span>Pull Runner Clipboard</span>
              </button>
              <label className="flex items-center gap-1 text-[10px] text-neutral-400 cursor-pointer">
                <input
                  type="checkbox"
                  checked={stripIndent}
                  onChange={(e) => setStripIndent(e.target.checked)}
                />
                <span>IDE Auto-Indent Safe</span>
              </label>
            </div>
          </div>
          <textarea
            value={clipDraft}
            onChange={(e) => setClipDraft(e.target.value)}
            rows={3}
            placeholder="Paste code or text to send to Runner clipboard OR Ghost-Type directly into focused IDE..."
            className="w-full rounded-lg bg-neutral-950 border border-neutral-700 px-2.5 py-1.5 text-xs font-mono text-neutral-100 focus:outline-none focus:border-indigo-500"
          />
          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              disabled={!clipDraft}
              onClick={() => {
                sendClipboard(clipDraft, false);
                setShowClipboardDrawer(false);
              }}
              className="px-2.5 py-1 rounded-lg bg-neutral-800 hover:bg-neutral-700 disabled:opacity-40 text-neutral-200 text-[11px] font-semibold"
            >
              Copy to Runner Clipboard
            </button>
            <button
              type="button"
              disabled={!clipDraft}
              onClick={() => {
                sendClipboard(clipDraft, true);
                setShowClipboardDrawer(false);
              }}
              className="px-2.5 py-1 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 text-white text-[11px] font-semibold flex items-center gap-1"
            >
              <Send className="w-3 h-3" />
              <span>Clipboard + Paste</span>
            </button>
            <button
              type="button"
              disabled={!clipDraft}
              onClick={() => {
                ghostType(clipDraft, 12, stripIndent);
                setShowClipboardDrawer(false);
              }}
              className="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-white text-[11px] font-semibold flex items-center gap-1"
              title="Types text character-by-character as real OS keystrokes (bypasses web paste blockers)"
            >
              <Sparkles className="w-3 h-3" />
              <span>Ghost-Type Keystrokes</span>
            </button>
          </div>
        </div>
      )}

      {/* Interactive Video Stage */}
      <div
        ref={stageRef}
        tabIndex={0}
        onKeyDown={handleKeyDown}
        onKeyUp={handleKeyUp}
        onBlur={() => {
          setCanvasFocused(false);
          if (isControlling) sendReleaseAllKeys();
        }}
        className="relative flex-1 min-h-0 w-full bg-black flex items-center justify-center overflow-hidden select-none outline-none"
      >
        <canvas
          ref={canvasRef}
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onWheel={handleWheel}
          onContextMenu={(e) => {
            if (isControlling) e.preventDefault();
          }}
          className={`w-full h-full object-contain ${
            cropMode ? 'cursor-crosshair' : isControlling ? 'cursor-none' : 'cursor-default'
          }`}
        />

        {/* Crop Selection Visual Overlay */}
        {cropMode && (
          <div className="pointer-events-none absolute top-3 left-1/2 -translate-x-1/2 px-3 py-1 rounded-full bg-amber-500 text-neutral-950 text-xs font-mono font-bold shadow-lg">
            Drag to crop region for Coding AI (click Crop icon again to cancel)
          </div>
        )}
        {cropDrag && (
          <div
            className="pointer-events-none absolute border-2 border-amber-400 bg-amber-400/15"
            style={{
              left: `${Math.min(cropDrag.x0, cropDrag.x1) * 100}%`,
              top: `${Math.min(cropDrag.y0, cropDrag.y1) * 100}%`,
              width: `${Math.abs(cropDrag.x1 - cropDrag.x0) * 100}%`,
              height: `${Math.abs(cropDrag.y1 - cropDrag.y0) * 100}%`,
            }}
          />
        )}

        {/* Empty / Standby / Paused Overlay */}
        {(!agentOnline || !isViewing || pausedByRunner || frameSize.width === 0) && (
          <div className="absolute inset-0 flex flex-col items-center justify-center bg-neutral-950/85 text-center p-6 space-y-3">
            <Monitor className="w-10 h-10 text-neutral-600" />
            {!agentOnline ? (
              <>
                <div className="text-sm font-mono font-bold text-neutral-200">
                  Waiting for Runner Stealth Screen Agent
                </div>
                <p className="text-xs font-mono text-neutral-400 max-w-md">
                  Launch <code className="text-emerald-400">./runner/ubuntu/start.sh</code> or{' '}
                  <code className="text-emerald-400">./runner/macos/start.sh</code> on the Runner machine (starts Overlay + Screen Agent together for session <span className="text-emerald-400 font-bold">{sessionCode}</span>).
                </p>
              </>
            ) : pausedByRunner ? (
              <>
                <ShieldAlert className="w-8 h-8 text-rose-400" />
                <div className="text-sm font-mono font-bold text-rose-300">
                  Screen Sharing Paused by Runner
                </div>
              </>
            ) : !isViewing ? (
              <>
                <div className="text-sm font-mono font-bold text-neutral-200">
                  Runner Screen Ready (Armed Standby)
                </div>
                <button
                  type="button"
                  onClick={() => acceptShare(activePreset)}
                  className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold flex items-center gap-1.5 shadow-lg transition"
                >
                  <Play className="w-4 h-4" />
                  <span>Accept & View Live Screen</span>
                </button>
              </>
            ) : (
              <div className="text-xs font-mono text-neutral-400 animate-pulse">
                Negotiating low-latency video stream...
              </div>
            )}
          </div>
        )}

        {/* Transient Notices */}
        {(controlNotice || snapFeedback) && (
          <div className="pointer-events-none absolute top-3 right-3 px-3 py-1.5 rounded-lg bg-neutral-900/90 border border-neutral-700 text-xs font-mono text-emerald-300 shadow-lg">
            {snapFeedback || controlNotice}
          </div>
        )}

        {/* Bottom Telemetry & Focus Hint Bar */}
        {isViewing && frameSize.width > 0 && (
          <div className="pointer-events-none absolute bottom-2 left-2 right-2 flex items-center justify-between text-[10px] font-mono text-neutral-300">
            <div className="px-2 py-0.5 rounded bg-black/70 border border-white/10">
              {isControlling
                ? canvasFocused
                  ? 'Keyboard locked to Runner • Press Ctrl+Shift+Esc or click outside to type in AI Chat'
                  : 'Control Active • Click screen to lock keyboard to Runner'
                : 'View-Only • Click "Take Control" above to control mouse & keyboard'}
            </div>
            <div className="px-2 py-0.5 rounded bg-black/70 border border-white/10 flex items-center gap-2">
              <span>{activeCodecLabel || status?.active_codec?.toUpperCase()}</span>
              <span>{frameSize.width}×{frameSize.height}</span>
              <span>{clientFps || agentStats?.fps || 0} FPS</span>
              {agentStats?.bitrate_kbps ? <span>{(agentStats.bitrate_kbps / 1000).toFixed(1)} Mbps</span> : null}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
