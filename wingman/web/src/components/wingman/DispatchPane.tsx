import React, { useRef, useEffect } from 'react';
import { AnswerItem } from '../../types';
import {
  Mic,
  MicOff,
  Loader2,
  Wifi,
  AlertTriangle,
  Sparkles,
  X,
  Plus,
  Send,
  Volume2,
  VolumeX,
  Radio,
  Check,
  CheckCircle2,
  XCircle,
} from 'lucide-react';

interface DispatchPaneProps {
  // Voice dictation
  isListening: boolean;
  isInitializing: boolean;
  interimText: string;
  dictationError: string | null;
  isDictationSupported: boolean;
  needsSecureContextSetup: boolean;
  onStartDictation: () => void;
  onStopDictation: () => void;
  onClearDictationError: () => void;
  onOpenLanSetup: () => void;

  // Manual dispatch & type
  answerType: 'text' | 'approach' | 'code';
  onChangeAnswerType: (t: 'text' | 'approach' | 'code') => void;
  isLiveTypeStreaming: boolean;
  onToggleLiveTypeStreaming: (v: boolean) => void;
  inputText: string;
  onTypingChange: (v: string) => void;
  onCommitManual: () => void;
  onInsertDivider: () => void;

  // Live interview speech
  rawTranscriptText?: string | null;
  isAudioListening: boolean;
  onToggleAudioListen: () => void;
  onSendTranscriptToAi: (text: string) => void;

  // Recently delivered (last 3) + Right/Wrong verdict tracking
  recentAnswers: AnswerItem[];
  totalAnswersCount: number;
  verdicts: Record<string, 'correct' | 'wrong' | null>;
  onRateAnswer: (answerId: string, verdict: 'correct' | 'wrong' | null) => void;
  onLogManualVerdict: (verdict: 'correct' | 'wrong') => void;
}

export const DispatchPane: React.FC<DispatchPaneProps> = React.memo(({
  isListening,
  isInitializing,
  interimText,
  dictationError,
  isDictationSupported,
  needsSecureContextSetup,
  onStartDictation,
  onStopDictation,
  onClearDictationError,
  onOpenLanSetup,
  answerType,
  onChangeAnswerType,
  isLiveTypeStreaming,
  onToggleLiveTypeStreaming,
  inputText,
  onTypingChange,
  onCommitManual,
  onInsertDivider,
  rawTranscriptText,
  isAudioListening,
  onToggleAudioListen,
  onSendTranscriptToAi,
  recentAnswers,
  totalAnswersCount,
  verdicts,
  onRateAnswer,
  onLogManualVerdict,
}) => {
  const feedScrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (feedScrollRef.current) {
      feedScrollRef.current.scrollTop = feedScrollRef.current.scrollHeight;
    }
  }, [rawTranscriptText]);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
      e.preventDefault();
      onCommitManual();
    }
  };

  return (
    <section className="flex flex-col gap-3 min-h-0 h-full">
      {/* ================================================================= */}
      {/* 1. TOP: START VOICE DICTATION + QUICK DISPATCH (NO SMART STALL)   */}
      {/* ================================================================= */}
      <div className="bg-white dark:bg-[#18191c] border border-neutral-200 dark:border-neutral-800 rounded-2xl shadow-sm overflow-hidden flex-shrink-0">
        <div className="px-3 py-2 border-b border-neutral-200 dark:border-neutral-800 bg-neutral-50 dark:bg-[#1d1e22] flex items-center justify-between gap-2">
          <span className="font-mono font-bold text-[11px] tracking-wider uppercase text-neutral-700 dark:text-neutral-200">
            VOICE DICTATION & DISPATCH
          </span>

          <div className="flex items-center bg-neutral-200/80 dark:bg-neutral-800 rounded-lg p-0.5 border border-neutral-300/80 dark:border-neutral-700 text-[10px] font-mono">
            {(['text', 'approach', 'code'] as const).map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => onChangeAnswerType(t)}
                className={`px-2 py-0.5 rounded capitalize font-semibold transition ${
                  answerType === t
                    ? 'bg-white dark:bg-neutral-900 text-neutral-900 dark:text-white shadow-xs'
                    : 'text-neutral-500 hover:text-neutral-800 dark:hover:text-neutral-200'
                }`}
              >
                {t}
              </button>
            ))}
          </div>
        </div>

        <div className="p-3 space-y-2.5">
          {dictationError && (
            <div className={`p-2.5 rounded-xl border text-xs flex flex-col gap-2 ${
              needsSecureContextSetup
                ? 'bg-amber-50 dark:bg-amber-950/30 border-amber-200 dark:border-amber-900 text-amber-800 dark:text-amber-300'
                : 'bg-rose-50 dark:bg-rose-950/30 border-rose-200 dark:border-rose-900 text-rose-700 dark:text-rose-300'
            }`}>
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-start gap-2">
                  <AlertTriangle className="w-4 h-4 flex-shrink-0 mt-0.5" />
                  <div>
                    <p className="font-bold">
                      {needsSecureContextSetup ? 'Multi-Device WiFi Mode: Microphone Permissions Needed' : dictationError}
                    </p>
                    {needsSecureContextSetup && (
                      <p className="text-[11px] opacity-90 mt-0.5">
                        Over LAN HTTP, enable the browser flag or HTTPS for mic access.
                      </p>
                    )}
                  </div>
                </div>
                <button type="button" onClick={onClearDictationError} className="p-0.5 rounded hover:bg-black/10">
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>
              {needsSecureContextSetup && (
                <button
                  type="button"
                  onClick={onOpenLanSetup}
                  className="self-start px-3 py-1 rounded-lg bg-amber-600 hover:bg-amber-500 text-white font-bold text-xs flex items-center gap-1.5"
                >
                  <Sparkles className="w-3.5 h-3.5" />
                  <span>Open WiFi Setup Guide</span>
                </button>
              )}
            </div>
          )}

          {/* Primary Start Voice Dictation Row */}
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => (isListening ? onStopDictation() : onStartDictation())}
              disabled={isInitializing || !isDictationSupported}
              className={`flex-1 py-2.5 px-4 rounded-xl font-bold text-xs font-mono transition-all flex items-center justify-center gap-2 shadow-xs select-none ${
                isListening
                  ? 'bg-rose-600 hover:bg-rose-500 text-white ring-2 ring-rose-400/70 animate-pulse'
                  : isInitializing
                  ? 'bg-neutral-700 text-white cursor-wait'
                  : !isDictationSupported
                  ? 'bg-neutral-200 dark:bg-neutral-800 text-neutral-400 cursor-not-allowed'
                  : 'bg-emerald-600 hover:bg-emerald-500 text-white'
              }`}
            >
              {isListening ? (
                <>
                  <Mic className="w-4 h-4 animate-pulse" />
                  <span>DICTATING LIVE (CLICK TO FINISH)</span>
                </>
              ) : isInitializing ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" />
                  <span>INITIALIZING MIC...</span>
                </>
              ) : !isDictationSupported ? (
                <>
                  <MicOff className="w-4 h-4" />
                  <span>DICTATION UNSUPPORTED</span>
                </>
              ) : (
                <>
                  <Mic className="w-4 h-4" />
                  <span>START VOICE DICTATION</span>
                </>
              )}
            </button>

            <button
              type="button"
              onClick={onOpenLanSetup}
              className="py-2.5 px-3 rounded-xl border border-neutral-200 dark:border-neutral-700 bg-neutral-50 dark:bg-neutral-800 hover:bg-neutral-100 dark:hover:bg-neutral-700 text-neutral-700 dark:text-neutral-200 transition text-xs font-mono font-semibold flex items-center gap-1.5 flex-shrink-0"
              title="WiFi / HTTPS Mic Setup Guide"
            >
              <Wifi className="w-3.5 h-3.5 text-emerald-600" />
              <span className="hidden sm:inline">WiFi</span>
            </button>
          </div>

          {isListening && (
            <div className="p-2 rounded-lg bg-neutral-900 border border-emerald-500/50 text-emerald-300 text-xs font-mono flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 overflow-hidden">
                <span className="w-2 h-2 rounded-full bg-emerald-400 animate-ping flex-shrink-0" />
                <span className="truncate">{interimText || 'Listening for speech...'}</span>
              </div>
              <span className="text-[10px] text-emerald-400/80 flex-shrink-0">LIVE</span>
            </div>
          )}

          {/* Compact Manual Typing Box */}
          <div className="space-y-1.5 pt-1 border-t border-neutral-100 dark:border-neutral-800">
            <div className="flex items-center justify-between text-[11px]">
              <label className="flex items-center gap-1.5 cursor-pointer text-neutral-600 dark:text-neutral-400 select-none">
                <input
                  type="checkbox"
                  checked={isLiveTypeStreaming}
                  onChange={(e) => onToggleLiveTypeStreaming(e.target.checked)}
                  className="accent-emerald-600 rounded"
                />
                <span>Live-stream typing</span>
              </label>
              <span className="text-[10px] font-mono text-neutral-400">Ctrl/Cmd+Enter send • Ctrl+Space mic</span>
            </div>

            <textarea
              rows={2}
              value={inputText}
              onChange={(e) => onTypingChange(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Type instructions or code to stream to Runner overlay..."
              className="w-full bg-neutral-50 dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-700 rounded-xl p-2 text-xs text-neutral-900 dark:text-neutral-100 placeholder-neutral-400 focus:outline-none focus:ring-2 focus:ring-neutral-400"
            />

            <div className="flex items-center justify-between gap-2">
              <button
                type="button"
                onClick={onInsertDivider}
                className="px-2.5 py-1.5 rounded-lg bg-neutral-100 dark:bg-neutral-800 hover:bg-neutral-200 dark:hover:bg-neutral-700 text-neutral-700 dark:text-neutral-200 border border-neutral-200 dark:border-neutral-700 font-mono font-bold text-[11px] transition flex items-center gap-1"
                title="Insert question divider (Ctrl+D)"
              >
                <Plus className="w-3.5 h-3.5 text-emerald-600" />
                <span>Divider [{answerType.toUpperCase()}]</span>
              </button>

              <button
                type="button"
                onClick={onCommitManual}
                disabled={!inputText.trim()}
                className="px-3.5 py-1.5 rounded-lg bg-neutral-900 hover:bg-neutral-800 dark:bg-neutral-100 dark:hover:bg-white text-white dark:text-neutral-900 font-semibold text-xs transition flex items-center gap-1.5 disabled:opacity-40"
              >
                <span>Send</span>
                <Send className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* ================================================================= */}
      {/* 2. MIDDLE: LIVE INTERVIEW SPEECH FEED                             */}
      {/* ================================================================= */}
      <div className="bg-white dark:bg-[#18191c] border border-neutral-200 dark:border-neutral-800 rounded-2xl shadow-sm overflow-hidden flex flex-col min-h-[115px] max-h-[165px] flex-shrink-0">
        <div className="px-3 py-2 border-b border-neutral-200 dark:border-neutral-800 bg-neutral-50 dark:bg-[#1d1e22] flex items-center justify-between flex-shrink-0">
          <div className="flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
            <span className="font-mono font-bold text-[11px] tracking-wider uppercase text-neutral-700 dark:text-neutral-200">
              LIVE INTERVIEW SPEECH
            </span>
          </div>

          <button
            type="button"
            onClick={onToggleAudioListen}
            className={`flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-mono font-semibold border transition ${
              isAudioListening
                ? 'bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300 border-emerald-200 dark:border-emerald-900'
                : 'bg-neutral-100 dark:bg-neutral-800 text-neutral-600 dark:text-neutral-400 border-neutral-200 dark:border-neutral-700'
            }`}
          >
            {isAudioListening ? <Volume2 className="w-3 h-3 animate-pulse" /> : <VolumeX className="w-3 h-3" />}
            <span>{isAudioListening ? 'Audio ON' : 'Audio Muted'}</span>
          </button>
        </div>

        <div ref={feedScrollRef} className="flex-1 p-2.5 overflow-y-auto text-xs leading-relaxed">
          {rawTranscriptText ? (
            <div className="p-2.5 rounded-xl bg-neutral-50 dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-800 text-neutral-800 dark:text-neutral-200">
              <div className="flex items-center justify-between text-[10px] font-mono text-neutral-400 mb-1">
                <span>SPEECH DETECTED</span>
                <button
                  type="button"
                  onClick={() => onSendTranscriptToAi(rawTranscriptText)}
                  className="text-neutral-700 dark:text-neutral-200 font-semibold hover:underline flex items-center gap-1"
                >
                  <Sparkles className="w-2.5 h-2.5" />
                  <span>Ask AI</span>
                </button>
              </div>
              <div className="font-sans leading-relaxed">{rawTranscriptText}</div>
            </div>
          ) : (
            <div className="h-full flex flex-col items-center justify-center text-center text-neutral-400 dark:text-neutral-500 py-3">
              <Radio className="w-5 h-5 mb-1 text-emerald-500 opacity-50" />
              <span className="font-mono text-[11px]">Listening for live interview speech...</span>
            </div>
          )}
        </div>
      </div>

      {/* ================================================================= */}
      {/* 3. BOTTOM: RECENTLY DELIVERED (LAST 3) + RIGHT / WRONG TRACKING   */}
      {/* ================================================================= */}
      <div className="flex-1 min-h-[150px] flex flex-col bg-white dark:bg-[#18191c] border border-neutral-200 dark:border-neutral-800 rounded-2xl shadow-sm overflow-hidden">
        <div className="px-3 py-2 border-b border-neutral-200 dark:border-neutral-800 bg-neutral-50 dark:bg-[#1d1e22] flex items-center justify-between gap-2 flex-shrink-0">
          <span className="font-mono font-bold text-[11px] tracking-wider uppercase text-neutral-700 dark:text-neutral-200">
            RECENTLY DELIVERED (LAST 3 of {totalAnswersCount})
          </span>

          {/* Quick verbal-answer Right/Wrong logging */}
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => onLogManualVerdict('correct')}
              className="px-2 py-0.5 rounded-md bg-emerald-50 hover:bg-emerald-100 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-900 text-[10px] font-mono font-bold flex items-center gap-0.5 transition"
              title="Log a verbal Right answer for analytics"
            >
              <Check className="w-3 h-3" />
              <span>+Right</span>
            </button>
            <button
              type="button"
              onClick={() => onLogManualVerdict('wrong')}
              className="px-2 py-0.5 rounded-md bg-rose-50 hover:bg-rose-100 dark:bg-rose-950/40 text-rose-700 dark:text-rose-300 border border-rose-200 dark:border-rose-900 text-[10px] font-mono font-bold flex items-center gap-0.5 transition"
              title="Log a verbal Wrong answer for analytics"
            >
              <X className="w-3 h-3" />
              <span>+Wrong</span>
            </button>
          </div>
        </div>

        <div className="flex-1 min-h-0 p-2.5 overflow-y-auto space-y-2 text-xs">
          {recentAnswers.length === 0 ? (
            <p className="text-neutral-400 dark:text-neutral-500 text-center py-6 font-mono text-xs">
              No messages delivered yet.
            </p>
          ) : (
            recentAnswers.map((item) => {
              const currentVerdict = verdicts[item.id] ?? item.verdict ?? null;
              return (
                <div
                  key={item.id}
                  className={`p-2.5 rounded-xl border transition ${
                    currentVerdict === 'correct'
                      ? 'bg-emerald-50/60 dark:bg-emerald-950/20 border-emerald-200 dark:border-emerald-900/60'
                      : currentVerdict === 'wrong'
                      ? 'bg-rose-50/60 dark:bg-rose-950/20 border-rose-200 dark:border-rose-900/60'
                      : 'bg-neutral-50 dark:bg-neutral-900/70 border-neutral-200 dark:border-neutral-800'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 mb-1">
                    <span className="text-[10px] font-mono uppercase font-bold text-neutral-500 dark:text-neutral-400">
                      {item.answer_type} • {item.sender_name}
                    </span>

                    <div className="flex items-center gap-1 flex-shrink-0">
                      <button
                        type="button"
                        onClick={() => onRateAnswer(item.id, currentVerdict === 'correct' ? null : 'correct')}
                        className={`px-2 py-0.5 rounded-md text-[10px] font-mono font-bold border flex items-center gap-1 transition ${
                          currentVerdict === 'correct'
                            ? 'bg-emerald-600 text-white border-emerald-600'
                            : 'bg-white dark:bg-neutral-800 text-neutral-600 dark:text-neutral-300 border-neutral-200 dark:border-neutral-700 hover:border-emerald-400 hover:text-emerald-700'
                        }`}
                        title="Mark answer as Right"
                      >
                        <CheckCircle2 className="w-3 h-3" />
                        <span>Right</span>
                      </button>

                      <button
                        type="button"
                        onClick={() => onRateAnswer(item.id, currentVerdict === 'wrong' ? null : 'wrong')}
                        className={`px-2 py-0.5 rounded-md text-[10px] font-mono font-bold border flex items-center gap-1 transition ${
                          currentVerdict === 'wrong'
                            ? 'bg-rose-600 text-white border-rose-600'
                            : 'bg-white dark:bg-neutral-800 text-neutral-600 dark:text-neutral-300 border-neutral-200 dark:border-neutral-700 hover:border-rose-400 hover:text-rose-700'
                        }`}
                        title="Mark answer as Wrong"
                      >
                        <XCircle className="w-3 h-3" />
                        <span>Wrong</span>
                      </button>
                    </div>
                  </div>

                  <div className="text-neutral-800 dark:text-neutral-200 font-sans leading-relaxed whitespace-pre-wrap line-clamp-3">
                    {item.text}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>
    </section>
  );
});
