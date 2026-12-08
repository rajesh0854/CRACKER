import React, { useState, useRef, useEffect, useCallback, useMemo } from 'react';
import { useCrackerSocket } from '../hooks/useCrackerSocket';
import { ChatMessage, SignalType } from '../types';
import { TacticalSignalsBar } from './wingman/TacticalSignalsBar';
import { AnalyticsModal } from './AnalyticsModal';
import { ThemeToggle } from './ThemeToggle';
import { useVoiceDictation } from '../hooks/useVoiceDictation';
import { LanSecureModal } from './wingman/LanSecureModal';
import { audioRelayPlayer } from '../lib/audioRelayPlayer';
import { AIChatPane, AiMode } from './wingman/AIChatPane';
import { DispatchPane } from './wingman/DispatchPane';
import { RemoteScreenPane } from './wingman/RemoteScreenPane';
import { useScreenShare } from '../hooks/useScreenShare';
import { CodingSectionsConfig, PromptSettingsModal } from './wingman/PromptSettingsModal';
import {
  Wifi,
  WifiOff,
  Users,
  Volume2,
  VolumeX,
  BarChart3,
  CheckCircle2,
  XCircle,
  AlertTriangle,
  X,
  Monitor,
  MousePointer2,
} from 'lucide-react';

interface WingmanViewProps {
  sessionCode: string;
  wingmanName?: string;
  onExit?: () => void;
}

const DEFAULT_SECTIONS: CodingSectionsConfig = {
  approach: true,
  code: true,
  complexity: true,
  script: true,
};

const INITIAL_THEORY_WELCOME: ChatMessage = {
  id: 'welcome-theory',
  sender: 'ai',
  text: 'Theory Questions ready. Ask any conceptual, architecture, or behavioral question to get a natural spoken answer plus a deeper explanation with an example.',
  timestamp: Date.now(),
};

const INITIAL_CODING_WELCOME: ChatMessage = {
  id: 'welcome-coding',
  sender: 'ai',
  text: 'Coding Assistant ready. Enter any DSA or coding problem to get clean human-style code (no comments/docstrings), speakable points, and code-specific follow-ups.',
  timestamp: Date.now(),
};

const serializeHistoryForBackend = (messages: ChatMessage[]) => {
  return messages
    .filter((m) => !m.id.startsWith('welcome-') && !m.id.startsWith('err-'))
    .slice(-8)
    .map((m) => {
      let codeCtx: string | undefined = undefined;
      let textContent = m.text;
      if (m.theory) {
        textContent = m.theory.short_answer;
        if (m.theory.detailed_explanation) {
          textContent += `\nExplanation: ${m.theory.detailed_explanation}`;
        }
      } else if (m.solution) {
        if (m.solution.code) {
          codeCtx = m.solution.code;
        }
        if (m.solution.approach) {
          textContent += `\nApproach: ${m.solution.approach}`;
        }
        if (m.solution.followup_answer) {
          textContent += `\nFollow-up: ${m.solution.followup_answer}`;
        }
      }
      return {
        role: m.sender === 'user' ? 'user' : 'model',
        content: textContent,
        code_context: codeCtx,
      };
    });
};

export const WingmanView: React.FC<WingmanViewProps> = ({
  sessionCode,
  wingmanName = 'Wingman 1',
  onExit,
}) => {
  const [showAnalytics, setShowAnalytics] = useState<boolean>(false);
  const [isAudioListening, setIsAudioListening] = useState<boolean>(false);
  const [lastSentSignal, setLastSentSignal] = useState<SignalType | null>(null);
  const [showLanSecureModal, setShowLanSecureModal] = useState<boolean>(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  // Chatbot state with SEPARATE memories for Theory vs Coding
  const [aiMode, setAiMode] = useState<AiMode>('qa');
  const [programmingLanguage, setProgrammingLanguage] = useState<string>('python');
  const [aiQuery, setAiQuery] = useState<string>('');
  const [isAiLoading, setIsAiLoading] = useState<boolean>(false);

  const [theoryMessages, setTheoryMessages] = useState<ChatMessage[]>([INITIAL_THEORY_WELCOME]);
  const [codingMessages, setCodingMessages] = useState<ChatMessage[]>([INITIAL_CODING_WELCOME]);

  // System Prompts Settings Modal
  const [showPromptModal, setShowPromptModal] = useState<boolean>(false);
  const [theoryPrompt, setTheoryPrompt] = useState<string>(() => localStorage.getItem('cracker_theory_prompt') || '');
  const [codingPrompt, setCodingPrompt] = useState<string>(() => localStorage.getItem('cracker_coding_prompt') || '');
  const [codingSections, setCodingSections] = useState<CodingSectionsConfig>(() => {
    try {
      const cached = localStorage.getItem('cracker_coding_sections');
      if (cached) return JSON.parse(cached);
    } catch {}
    return DEFAULT_SECTIONS;
  });
  const [isSavingPrompts, setIsSavingPrompts] = useState<boolean>(false);

  // Dispatch state
  const [inputText, setInputText] = useState<string>('');
  const [answerType, setAnswerType] = useState<'text' | 'approach' | 'code'>('text');
  const [isLiveTypeStreaming, setIsLiveTypeStreaming] = useState<boolean>(true);

  // Right / Wrong tracking state (optimistic + persisted in DuckDB)
  const [verdicts, setVerdicts] = useState<Record<string, 'correct' | 'wrong' | null>>({});
  const [manualCounts, setManualCounts] = useState<{ correct: number; wrong: number }>({ correct: 0, wrong: 0 });

  // Screen Sharing & Remote Control state
  const [showScreenPane, setShowScreenPane] = useState<boolean>(false);
  const [screenExpanded, setScreenExpanded] = useState<boolean>(false);
  const [screenSideTab, setScreenSideTab] = useState<'ai' | 'dispatch'>('ai');
  const [dismissedScreenOffer, setDismissedScreenOffer] = useState<boolean>(false);
  const screenCanvasRef = useRef<HTMLCanvasElement | null>(null);

  const voiceStreamIdRef = useRef<string>(`voice-${Date.now()}`);
  const voiceAccumulatedTextRef = useRef<string>('');
  const typeStreamIdRef = useRef<string>(`type-${Date.now()}`);
  const interimThrottleTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pendingInterimTextRef = useRef<string | null>(null);

  const {
    isConnected,
    latency,
    answers,
    roster,
    liveTranscription,
    audioRelayChunk,
    runnerSignal,
    screenStatus,
    clearRunnerSignal,
    sendAnswer,
    sendStreamDraft,
    commitAnswer,
    sendSignal,
    toggleAudioListen,
  } = useCrackerSocket({
    sessionCode,
    role: 'wingman',
    name: wingmanName,
  });

  const screenShare = useScreenShare({
    sessionCode,
    wingmanName,
    enabled: showScreenPane,
    autoAccept: true,
    autoControl: true,
    canvasRef: screenCanvasRef,
  });

  // Reset dismissed flag whenever a fresh Screen Agent becomes available
  const prevScreenAvailRef = useRef<boolean>(false);
  useEffect(() => {
    const avail = Boolean(screenStatus?.available);
    if (avail && !prevScreenAvailRef.current) {
      setDismissedScreenOffer(false);
    }
    prevScreenAvailRef.current = avail;
  }, [screenStatus?.available]);

  // Load prompts once
  useEffect(() => {
    fetch('/api/ai/prompts')
      .then((res) => res.json())
      .then((data) => {
        if (data.theory) {
          setTheoryPrompt(data.theory);
          localStorage.setItem('cracker_theory_prompt', data.theory);
        }
        if (data.coding) {
          setCodingPrompt(data.coding);
          localStorage.setItem('cracker_coding_prompt', data.coding);
        }
        if (data.coding_sections) {
          const parsed = typeof data.coding_sections === 'string' ? JSON.parse(data.coding_sections) : data.coding_sections;
          setCodingSections(parsed);
          localStorage.setItem('cracker_coding_sections', JSON.stringify(parsed));
        }
      })
      .catch((err) => console.error('Failed to load prompts:', err));
  }, []);

  // Hydrate persisted verdicts on session load
  useEffect(() => {
    fetch(`/api/sessions/${sessionCode}/history`)
      .then((res) => res.json())
      .then((data) => {
        if (!Array.isArray(data.answers)) return;
        const map: Record<string, 'correct' | 'wrong' | null> = {};
        let manRight = 0;
        let manWrong = 0;
        for (const item of data.answers) {
          if (item.answer_type === 'verdict') {
            if (item.verdict === 'correct') manRight += 1;
            else if (item.verdict === 'wrong') manWrong += 1;
          } else if (item.id && (item.verdict === 'correct' || item.verdict === 'wrong')) {
            map[item.id] = item.verdict;
          }
        }
        setVerdicts((prev) => ({ ...map, ...prev }));
        setManualCounts({ correct: manRight, wrong: manWrong });
      })
      .catch(() => {});
  }, [sessionCode]);

  // Audible chime on Runner emergency signal
  useEffect(() => {
    if (runnerSignal) {
      try {
        const ctx = new (window.AudioContext || (window as any).webkitAudioContext)();
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.type = 'sine';
        osc.frequency.setValueAtTime(880, ctx.currentTime);
        osc.frequency.setValueAtTime(440, ctx.currentTime + 0.15);
        gain.gain.setValueAtTime(0.15, ctx.currentTime);
        gain.gain.exponentialRampToValueAtTime(0.01, ctx.currentTime + 0.35);
        osc.start();
        osc.stop(ctx.currentTime + 0.35);
      } catch {}
    }
  }, [runnerSignal]);

  // Audio relay playback
  useEffect(() => {
    if (isAudioListening && audioRelayChunk) {
      audioRelayPlayer.playChunk(audioRelayChunk);
    }
  }, [audioRelayChunk, isAudioListening]);

  const throttledSendStreamDraft = useCallback((fullText: string) => {
    pendingInterimTextRef.current = fullText;
    if (!interimThrottleTimerRef.current) {
      sendStreamDraft(voiceStreamIdRef.current, fullText, false, answerType);
      interimThrottleTimerRef.current = setTimeout(() => {
        interimThrottleTimerRef.current = null;
        if (pendingInterimTextRef.current && pendingInterimTextRef.current !== fullText) {
          sendStreamDraft(voiceStreamIdRef.current, pendingInterimTextRef.current, false, answerType);
        }
      }, 40);
    }
  }, [sendStreamDraft, answerType]);

  const {
    isListening,
    isInitializing,
    interimText,
    error: dictationError,
    isSupported: isDictationSupported,
    needsSecureContextSetup,
    startListening,
    stopListening,
    clearError: clearDictationError,
  } = useVoiceDictation({
    onInterimTranscript: (interim) => {
      const base = voiceAccumulatedTextRef.current;
      const combined = !base
        ? interim
        : base.endsWith('\n\n') || base.endsWith('\n')
        ? `${base}${interim}`
        : `${base} ${interim}`;
      if (combined.trim()) {
        throttledSendStreamDraft(combined);
      }
    },
    onFinalTranscript: (finalChunk) => {
      const base = voiceAccumulatedTextRef.current;
      const combined = !base
        ? finalChunk
        : base.endsWith('\n\n') || base.endsWith('\n')
        ? `${base}${finalChunk}`
        : `${base} ${finalChunk}`;
      voiceAccumulatedTextRef.current = combined;
      if (interimThrottleTimerRef.current) {
        clearTimeout(interimThrottleTimerRef.current);
        interimThrottleTimerRef.current = null;
      }
      sendStreamDraft(voiceStreamIdRef.current, combined, false, answerType);
    },
  });

  const handleStartVoiceDictation = useCallback(async () => {
    voiceAccumulatedTextRef.current = '';
    voiceStreamIdRef.current = `voice-${Date.now()}`;
    await startListening();
  }, [startListening]);

  const handleStopVoiceDictation = useCallback(() => {
    stopListening();
    const finalAccumulated = voiceAccumulatedTextRef.current.trim();
    if (finalAccumulated) {
      commitAnswer(voiceStreamIdRef.current, finalAccumulated, answerType);
    } else {
      sendStreamDraft(voiceStreamIdRef.current, '', true, answerType);
    }
    voiceAccumulatedTextRef.current = '';
    voiceStreamIdRef.current = `voice-${Date.now()}`;
  }, [stopListening, commitAnswer, sendStreamDraft, answerType]);

  const handleInsertQuestionDivider = useCallback(() => {
    const dividerTag = answerType.toUpperCase();
    const dividerText = `\n\n────────── [ ${dividerTag} ] ──────────\n\n`;

    if (isListening) {
      const current = voiceAccumulatedTextRef.current.replace(/\s+$/, '');
      const withDivider = current ? `${current}${dividerText}` : `────────── [ ${dividerTag} ] ──────────\n\n`;
      voiceAccumulatedTextRef.current = withDivider;
      if (interimThrottleTimerRef.current) {
        clearTimeout(interimThrottleTimerRef.current);
        interimThrottleTimerRef.current = null;
      }
      sendStreamDraft(voiceStreamIdRef.current, withDivider, false, answerType);
    } else {
      commitAnswer(`div-${Date.now()}`, `────────── [ ${dividerTag} ] ──────────\n\n`, answerType);
    }
  }, [answerType, isListening, sendStreamDraft, commitAnswer]);

  const handleTypingChange = useCallback((val: string) => {
    setInputText(val);
    if (isLiveTypeStreaming && val.trim()) {
      sendStreamDraft(typeStreamIdRef.current, val, false, answerType);
    }
  }, [isLiveTypeStreaming, sendStreamDraft, answerType]);

  const handleSendCustomAnswer = useCallback(() => {
    const trimmed = inputText.trim();
    if (!trimmed) return;
    if (isLiveTypeStreaming) {
      commitAnswer(typeStreamIdRef.current, trimmed, answerType);
      typeStreamIdRef.current = `type-${Date.now()}`;
    } else {
      sendAnswer(trimmed, answerType);
    }
    setInputText('');
  }, [inputText, isLiveTypeStreaming, commitAnswer, sendAnswer, answerType]);

  const handleTriggerSignal = useCallback((type: SignalType, customNote?: string) => {
    sendSignal(type, customNote || '');
    setLastSentSignal(type);
    setTimeout(() => setLastSentSignal(null), 2500);
  }, [sendSignal]);

  // Stable global keyboard handler via ref (prevents re-binding on every render)
  const shortcutStateRef = useRef({
    isListening,
    runnerSignal,
    clearRunnerSignal,
    handleInsertQuestionDivider,
    handleTriggerSignal,
    handleStartVoiceDictation,
    handleStopVoiceDictation,
  });
  shortcutStateRef.current = {
    isListening,
    runnerSignal,
    clearRunnerSignal,
    handleInsertQuestionDivider,
    handleTriggerSignal,
    handleStartVoiceDictation,
    handleStopVoiceDictation,
  };

  useEffect(() => {
    const handleGlobalKeyDown = (e: KeyboardEvent) => {
      const s = shortcutStateRef.current;
      if (e.key === 'Escape' && s.runnerSignal) {
        s.clearRunnerSignal();
        e.preventDefault();
        return;
      }
      const hasModifier = e.ctrlKey || e.metaKey;
      if (hasModifier) {
        if ((e.key === 'd' || e.key === 'D') && !e.shiftKey) {
          e.preventDefault();
          s.handleInsertQuestionDivider();
          return;
        }
        if (['1', '2', '3', '4', '5'].includes(e.key)) {
          e.preventDefault();
          const sigs: SignalType[] = ['DONT_ANSWER', 'ASK_CLARIFICATION', 'SLOW_DOWN', 'GO_DEEPER', 'CODE_COMING'];
          const idx = parseInt(e.key, 10) - 1;
          if (sigs[idx]) s.handleTriggerSignal(sigs[idx]);
          return;
        }
      }
      if ((e.altKey && e.code === 'Space') || (e.ctrlKey && e.code === 'Space')) {
        e.preventDefault();
        if (s.isListening) s.handleStopVoiceDictation();
        else s.handleStartVoiceDictation();
      }
    };
    window.addEventListener('keydown', handleGlobalKeyDown);
    return () => window.removeEventListener('keydown', handleGlobalKeyDown);
  }, []);

  const handleCopy = useCallback((text: string, id: string) => {
    navigator.clipboard.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 2000);
  }, []);

  const rawTranscriptText = typeof liveTranscription === 'object' ? liveTranscription?.text : liveTranscription;

  const handlePushToRunner = useCallback((text: string, type: 'text' | 'approach' | 'code' = 'text') => {
    if (!text) return;
    commitAnswer(`ai-push-${Date.now()}`, text, type);
  }, [commitAnswer]);

  const handleGhostTypeToRunner = useCallback((code: string) => {
    if (!code) return;
    if (!showScreenPane) {
      setShowScreenPane(true);
    }
    screenShare.ghostType(code, 28, false, true, true);
  }, [showScreenPane, screenShare]);

  const handleSnapToAi = useCallback(async (imageDataUrl: string, mode: 'coding' | 'qa') => {
    if (!imageDataUrl) return;
    setAiMode(mode);
    setScreenSideTab('ai');
    if (screenExpanded) setScreenExpanded(false);

    const setTargetMessages = mode === 'coding' ? setCodingMessages : setTheoryMessages;
    const userMsg: ChatMessage = {
      id: `user-snap-${Date.now()}`,
      sender: 'user',
      text: mode === 'coding'
        ? `[Snapped Runner Screen → Solve in ${programmingLanguage}]`
        : '[Snapped Runner Screen → Explain / Answer]',
      timestamp: Date.now(),
    };
    setTargetMessages((prev) => [...prev, userMsg]);
    setIsAiLoading(true);

    try {
      const res = await fetch('/api/ai/analyze-screen', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          image_base64: imageDataUrl,
          mode,
          language: programmingLanguage,
          context: rawTranscriptText || '',
          sections: codingSections,
        }),
      });
      const data = await res.json();
      if (mode === 'coding') {
        const aiMsg: ChatMessage = {
          id: `ai-snap-${Date.now()}`,
          sender: 'ai',
          text: data.detected_question
            ? `From Runner Screen: "${data.detected_question}" (${programmingLanguage})`
            : `Solution from Runner Screen (${programmingLanguage}):`,
          solution: data,
          language: programmingLanguage,
          timestamp: Date.now(),
        };
        setCodingMessages((prev) => [...prev, aiMsg]);
      } else {
        const shortAns = data.short_answer || data.answer || 'No response generated.';
        const aiMsg: ChatMessage = {
          id: `ai-snap-${Date.now()}`,
          sender: 'ai',
          text: shortAns,
          theory: {
            short_answer: shortAns,
            detailed_explanation: data.detailed_explanation || '',
            follow_ups: data.follow_ups || [],
          },
          timestamp: Date.now(),
        };
        setTheoryMessages((prev) => [...prev, aiMsg]);
      }
    } catch (err) {
      console.error('Snap to AI failed:', err);
      setTargetMessages((prev) => [
        ...prev,
        {
          id: `err-snap-${Date.now()}`,
          sender: 'ai',
          text: 'Failed to analyze Runner screenshot. Verify Gemini API key and backend status.',
          timestamp: Date.now(),
        },
      ]);
    } finally {
      setIsAiLoading(false);
    }
  }, [programmingLanguage, rawTranscriptText, codingSections, screenExpanded]);

  const handleClearMemory = useCallback(() => {
    if (aiMode === 'coding') {
      setCodingMessages([
        {
          id: `welcome-coding-${Date.now()}`,
          sender: 'ai',
          text: 'Coding memory reset. Ready for a new coding problem.',
          timestamp: Date.now(),
        },
      ]);
    } else {
      setTheoryMessages([
        {
          id: `welcome-theory-${Date.now()}`,
          sender: 'ai',
          text: 'Theory memory reset. Ready for a new conceptual or behavioral question.',
          timestamp: Date.now(),
        },
      ]);
    }
  }, [aiMode]);

  const handleRunAiQuery = useCallback(async (queryOverride?: string) => {
    const query = (queryOverride || aiQuery).trim();
    if (!query) return;

    const targetMode = aiMode;
    const currentHistory = targetMode === 'coding' ? codingMessages : theoryMessages;
    const historyPayload = serializeHistoryForBackend(currentHistory);
    const setTargetMessages = targetMode === 'coding' ? setCodingMessages : setTheoryMessages;

    const userMsg: ChatMessage = {
      id: `user-${Date.now()}`,
      sender: 'user',
      text: query,
      timestamp: Date.now(),
    };
    setTargetMessages((prev) => [...prev, userMsg]);
    if (!queryOverride) setAiQuery('');
    setIsAiLoading(true);

    const contextText = rawTranscriptText || '';

    try {
      if (targetMode === 'coding') {
        const res = await fetch('/api/ai/solve-coding', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            problem: query,
            language: programmingLanguage,
            context: contextText,
            sections: codingSections,
            history: historyPayload,
          }),
        });
        const data = await res.json();
        const aiMsg: ChatMessage = {
          id: `ai-${Date.now()}`,
          sender: 'ai',
          text: data.code
            ? `Solution for "${query}" (${programmingLanguage}):`
            : `Follow-up for "${query}":`,
          solution: data,
          language: programmingLanguage,
          timestamp: Date.now(),
        };
        setCodingMessages((prev) => [...prev, aiMsg]);
      } else {
        const res = await fetch('/api/ai/quick-answer', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            question: query,
            context: contextText,
            history: historyPayload,
          }),
        });
        const data = await res.json();
        const shortAns = data.short_answer || data.answer || 'No response generated.';
        const aiMsg: ChatMessage = {
          id: `ai-${Date.now()}`,
          sender: 'ai',
          text: shortAns,
          theory: {
            short_answer: shortAns,
            detailed_explanation: data.detailed_explanation || '',
            follow_ups: data.follow_ups || [],
          },
          timestamp: Date.now(),
        };
        setTheoryMessages((prev) => [...prev, aiMsg]);
      }
    } catch (err) {
      console.error('AI Query failed:', err);
      setTargetMessages((prev) => [
        ...prev,
        {
          id: `err-${Date.now()}`,
          sender: 'ai',
          text: 'Error communicating with AI Co-Pilot. Verify backend is running and Gemini API key is configured.',
          timestamp: Date.now(),
        },
      ]);
    } finally {
      setIsAiLoading(false);
    }
  }, [aiQuery, aiMode, codingMessages, theoryMessages, rawTranscriptText, programmingLanguage, codingSections]);

  const handleSavePrompts = useCallback(async () => {
    setIsSavingPrompts(true);
    try {
      localStorage.setItem('cracker_theory_prompt', theoryPrompt);
      localStorage.setItem('cracker_coding_prompt', codingPrompt);
      localStorage.setItem('cracker_coding_sections', JSON.stringify(codingSections));

      const res = await fetch('/api/ai/prompts', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          theory_prompt: theoryPrompt,
          coding_prompt: codingPrompt,
          coding_sections: codingSections,
        }),
      });
      if (res.ok) setShowPromptModal(false);
    } catch (err) {
      console.error('Failed to save prompts:', err);
    } finally {
      setIsSavingPrompts(false);
    }
  }, [theoryPrompt, codingPrompt, codingSections]);

  const handleResetDefaultPrompts = useCallback(() => {
    setTheoryPrompt(
      'You are an experienced Indian software engineer helping a candidate in a live technical interview. Speak naturally in crisp, everyday Indian English — direct, clear, and conversational, with zero salutations. Provide a short 2-4 sentence spoken answer plus a clear detailed explanation with a simple example.'
    );
    setCodingPrompt(
      'You are an experienced Indian software engineer helping a candidate in a live coding interview. Write clean, optimal code with ZERO comments, ZERO docstrings, and natural human variable names (res, seen, left, right, curr, cnt, mp, ans). Provide 3-6 short numbered approach points, 2-4 short numbered complexity points, and a natural numbered Indian-English verbal script with zero salutations.'
    );
    setCodingSections(DEFAULT_SECTIONS);
  }, []);

  const handleToggleAudioListen = useCallback(() => {
    const next = !isAudioListening;
    setIsAudioListening(next);
    toggleAudioListen(next);
    if (next) audioRelayPlayer.enable();
    else audioRelayPlayer.disable();
  }, [isAudioListening, toggleAudioListen]);

  const handleRateAnswer = useCallback(async (answerId: string, verdict: 'correct' | 'wrong' | null) => {
    setVerdicts((prev) => ({ ...prev, [answerId]: verdict }));
    try {
      await fetch(`/api/sessions/${sessionCode}/answers/${encodeURIComponent(answerId)}/verdict`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ verdict }),
      });
    } catch (err) {
      console.error('Failed to update answer verdict:', err);
    }
  }, [sessionCode]);

  const handleLogManualVerdict = useCallback(async (verdict: 'correct' | 'wrong') => {
    setManualCounts((prev) => ({
      ...prev,
      [verdict]: prev[verdict] + 1,
    }));
    try {
      await fetch(`/api/sessions/${sessionCode}/verdicts`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ verdict }),
      });
    } catch (err) {
      console.error('Failed to log manual verdict:', err);
    }
  }, [sessionCode]);

  const runnerParticipant = roster.find((p) => p.role === 'overlay' || p.role === 'runner');
  const runnerOnline = Boolean(runnerParticipant);
  const runnerOsLabel = runnerParticipant?.os
    ? runnerParticipant.os.toLowerCase() === 'macos' || runnerParticipant.os.toLowerCase() === 'darwin'
      ? 'macOS'
      : runnerParticipant.os.toLowerCase() === 'ubuntu' || runnerParticipant.os.toLowerCase() === 'linux'
      ? 'Ubuntu'
      : runnerParticipant.os
    : null;

  const activeMessages = aiMode === 'coding' ? codingMessages : theoryMessages;
  const validTurnCount = useMemo(
    () => activeMessages.filter((m) => !m.id.startsWith('welcome-') && !m.id.startsWith('err-')).length,
    [activeMessages]
  );

  // Last 3 delivered messages (newest first)
  const recentThreeAnswers = useMemo(() => answers.slice(-3).reverse(), [answers]);

  // Aggregate Right / Wrong counts for live header badge
  const { rightTotal, wrongTotal } = useMemo(() => {
    let r = manualCounts.correct;
    let w = manualCounts.wrong;
    const seenIds = new Set<string>();
    for (const a of answers) {
      seenIds.add(a.id);
      const v = verdicts[a.id] ?? a.verdict ?? null;
      if (v === 'correct') r += 1;
      else if (v === 'wrong') w += 1;
    }
    for (const [id, v] of Object.entries(verdicts)) {
      if (!seenIds.has(id)) {
        if (v === 'correct') r += 1;
        else if (v === 'wrong') w += 1;
      }
    }
    return { rightTotal: r, wrongTotal: w };
  }, [answers, verdicts, manualCounts]);

  return (
    <div className="min-h-dvh lg:h-dvh lg:overflow-hidden bg-neutral-100 dark:bg-[#111214] text-neutral-900 dark:text-neutral-100 flex flex-col font-sans transition-colors duration-200">
      {/* Top Light Grey Navigation Bar */}
      <header className="sticky top-0 z-30 bg-white/95 dark:bg-[#18191c]/95 backdrop-blur border-b border-neutral-200 dark:border-neutral-800 px-3 sm:px-4 py-2 flex flex-wrap items-center justify-between gap-2 flex-shrink-0">
        <div className="flex items-center gap-2 sm:gap-3 flex-wrap">
          <div className="flex items-center gap-2">
            <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 animate-pulse" />
            <span className="font-mono font-bold tracking-wider text-xs sm:text-sm text-neutral-900 dark:text-white">
              WINGMAN CONTROL
            </span>
          </div>

          <div className="bg-neutral-100 dark:bg-neutral-800 px-2.5 py-1 rounded-md text-xs font-mono font-bold text-neutral-700 dark:text-neutral-200 border border-neutral-200 dark:border-neutral-700 flex items-center gap-1.5">
            <span className="text-neutral-400">CODE:</span>
            <span className="text-emerald-600 dark:text-emerald-400">{sessionCode}</span>
          </div>

          <div className="hidden md:flex items-center gap-1.5 text-xs bg-neutral-100 dark:bg-neutral-800 px-2.5 py-1 rounded-md border border-neutral-200 dark:border-neutral-700">
            <Users className="w-3.5 h-3.5 text-neutral-500" />
            {runnerOnline ? (
              <span className="text-emerald-700 dark:text-emerald-400 font-semibold flex items-center gap-1">
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                <span>Runner Connected{runnerOsLabel ? ` (${runnerOsLabel})` : ''}</span>
              </span>
            ) : (
              <span className="text-amber-600 dark:text-amber-400 font-medium">Waiting for Runner...</span>
            )}
          </div>

          {runnerSignal && (
            <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-rose-600 text-white text-xs font-mono shadow-xs animate-pulse">
              <AlertTriangle className="w-3.5 h-3.5 flex-shrink-0" />
              <span className="font-bold">{runnerSignal.signal_type.replace(/_/g, ' ')}</span>
              <button
                type="button"
                onClick={clearRunnerSignal}
                className="ml-1 px-1.5 py-0.5 rounded bg-white/20 hover:bg-white text-white hover:text-rose-700 text-[10px] font-bold uppercase flex items-center gap-0.5"
              >
                <span>ACK</span>
                <X className="w-2.5 h-2.5" />
              </button>
            </div>
          )}

          {/* Incoming Screen Share Offer Banner */}
          {screenStatus?.available && !showScreenPane && !dismissedScreenOffer && (
            <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-indigo-600 text-white text-xs font-mono shadow-sm">
              <Monitor className="w-3.5 h-3.5 flex-shrink-0 animate-pulse" />
              <span className="font-bold">
                Screen Ready{screenStatus.agent_os ? ` (${screenStatus.agent_os.toUpperCase()})` : ''}
              </span>
              <button
                type="button"
                onClick={() => setShowScreenPane(true)}
                className="ml-1 px-2 py-0.5 rounded bg-white text-indigo-700 hover:bg-indigo-50 text-[10px] font-black uppercase transition"
              >
                {screenStatus.can_control ? 'Accept & Control' : 'Accept'}
              </button>
              <button
                type="button"
                onClick={() => setDismissedScreenOffer(true)}
                className="p-0.5 rounded hover:bg-white/20 text-white/90"
                title="Dismiss banner"
              >
                <X className="w-3 h-3" />
              </button>
            </div>
          )}
        </div>

        <div className="flex items-center gap-1.5 sm:gap-2 flex-wrap">
          {/* Remote Screen Toggle Pill */}
          <button
            type="button"
            onClick={() => {
              if (showScreenPane) {
                screenShare.stopViewing();
                setShowScreenPane(false);
                setScreenExpanded(false);
              } else {
                setShowScreenPane(true);
              }
            }}
            className={`flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-lg border font-semibold transition ${
              screenShare.isControlling
                ? 'bg-emerald-600 border-emerald-600 text-white'
                : showScreenPane
                ? 'bg-indigo-600 border-indigo-600 text-white'
                : screenStatus?.available
                ? 'bg-indigo-50 dark:bg-indigo-950/40 border-indigo-300 dark:border-indigo-700 text-indigo-700 dark:text-indigo-300 hover:bg-indigo-100'
                : 'bg-neutral-100 dark:bg-neutral-800 border-neutral-200 dark:border-neutral-700 text-neutral-700 dark:text-neutral-300 hover:bg-neutral-200 dark:hover:bg-neutral-700'
            }`}
            title="Open or close Runner Stealth Screen Sharing & Remote Control"
          >
            {screenShare.isControlling ? (
              <MousePointer2 className="w-3.5 h-3.5 animate-pulse" />
            ) : (
              <Monitor className="w-3.5 h-3.5" />
            )}
            <span className="hidden sm:inline">
              {screenShare.isControlling
                ? 'Controlling'
                : showScreenPane
                ? 'Screen Live'
                : screenStatus?.available
                ? 'Accept Screen'
                : 'Screen'}
            </span>
          </button>
          {/* Live Right / Wrong Score Pill */}
          <button
            type="button"
            onClick={() => setShowAnalytics(true)}
            className="flex items-center gap-2 text-xs px-2.5 py-1.5 rounded-lg bg-neutral-100 dark:bg-neutral-800 hover:bg-neutral-200 dark:hover:bg-neutral-700 border border-neutral-200 dark:border-neutral-700 font-mono font-bold transition"
            title="View Right / Wrong Answer Analytics"
          >
            <span className="flex items-center gap-1 text-emerald-700 dark:text-emerald-400">
              <CheckCircle2 className="w-3.5 h-3.5" />
              <span>{rightTotal}</span>
            </span>
            <span className="text-neutral-300 dark:text-neutral-600">/</span>
            <span className="flex items-center gap-1 text-rose-700 dark:text-rose-400">
              <XCircle className="w-3.5 h-3.5" />
              <span>{wrongTotal}</span>
            </span>
          </button>

          {/* Audio Listen Toggle */}
          <button
            type="button"
            onClick={handleToggleAudioListen}
            className={`flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-lg border font-semibold transition ${
              isAudioListening
                ? 'bg-emerald-600 border-emerald-600 text-white'
                : 'bg-neutral-100 dark:bg-neutral-800 border-neutral-200 dark:border-neutral-700 text-neutral-700 dark:text-neutral-300 hover:bg-neutral-200 dark:hover:bg-neutral-700'
            }`}
            title="Listen to Runner room audio"
          >
            {isAudioListening ? <Volume2 className="w-3.5 h-3.5 animate-pulse" /> : <VolumeX className="w-3.5 h-3.5" />}
            <span className="hidden sm:inline">{isAudioListening ? 'Listening' : 'Listen Mic'}</span>
          </button>

          {/* Analytics Button */}
          <button
            type="button"
            onClick={() => setShowAnalytics(true)}
            className="flex items-center gap-1 text-xs px-2.5 py-1.5 rounded-lg bg-neutral-100 dark:bg-neutral-800 hover:bg-neutral-200 dark:hover:bg-neutral-700 border border-neutral-200 dark:border-neutral-700 text-neutral-700 dark:text-neutral-200 font-semibold transition"
          >
            <BarChart3 className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">Analytics</span>
          </button>

          {/* Latency Badge */}
          <div className="flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-lg bg-neutral-100 dark:bg-neutral-800 border border-neutral-200 dark:border-neutral-700 font-mono">
            {isConnected ? (
              <>
                <Wifi className="w-3.5 h-3.5 text-emerald-600" />
                <span className="text-emerald-700 dark:text-emerald-400 text-[11px]">
                  {latency !== null ? `${latency}ms` : 'LIVE'}
                </span>
              </>
            ) : (
              <>
                <WifiOff className="w-3.5 h-3.5 text-rose-500" />
                <span className="text-rose-600 text-[11px]">OFFLINE</span>
              </>
            )}
          </div>

          <ThemeToggle />

          {onExit && (
            <button
              type="button"
              onClick={onExit}
              className="text-xs px-2.5 py-1.5 rounded-lg bg-neutral-100 dark:bg-neutral-800 hover:bg-neutral-200 dark:hover:bg-neutral-700 text-neutral-700 dark:text-neutral-300 border border-neutral-200 dark:border-neutral-700 transition font-medium"
            >
              Exit
            </button>
          )}
        </div>
      </header>

      {/* Lighter Pastel Signals Toolbar */}
      <TacticalSignalsBar
        onTriggerSignal={handleTriggerSignal}
        lastSentSignal={lastSentSignal}
      />

      {/* Responsive Command Grid: Classic 2-Pane OR Remote Screen Split / Theater Mode */}
      <main className="flex-1 min-h-0 p-2.5 sm:p-3 grid grid-cols-1 lg:grid-cols-12 gap-3 max-w-[1800px] w-full mx-auto lg:overflow-hidden">
        {showScreenPane ? (
          <>
            <div className={`${screenExpanded ? 'lg:col-span-12' : 'lg:col-span-7'} h-[540px] lg:h-full min-h-0`}>
              <RemoteScreenPane
                sessionCode={sessionCode}
                wingmanName={wingmanName}
                canvasRef={screenCanvasRef}
                screen={screenShare}
                isExpanded={screenExpanded}
                onToggleExpand={() => setScreenExpanded((v) => !v)}
                onClose={() => {
                  setShowScreenPane(false);
                  setScreenExpanded(false);
                }}
                onSnapToAi={handleSnapToAi}
              />
            </div>

            {!screenExpanded && (
              <div className="lg:col-span-5 lg:h-full min-h-0 flex flex-col gap-2">
                <div className="flex items-center bg-neutral-200/80 dark:bg-neutral-800 p-0.5 rounded-xl border border-neutral-300/80 dark:border-neutral-700 text-xs font-semibold flex-shrink-0">
                  <button
                    type="button"
                    onClick={() => setScreenSideTab('ai')}
                    className={`flex-1 py-1.5 rounded-lg transition ${
                      screenSideTab === 'ai'
                        ? 'bg-white dark:bg-neutral-900 text-neutral-900 dark:text-white shadow-xs'
                        : 'text-neutral-600 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white'
                    }`}
                  >
                    AI Co-Pilot
                  </button>
                  <button
                    type="button"
                    onClick={() => setScreenSideTab('dispatch')}
                    className={`flex-1 py-1.5 rounded-lg transition ${
                      screenSideTab === 'dispatch'
                        ? 'bg-white dark:bg-neutral-900 text-neutral-900 dark:text-white shadow-xs'
                        : 'text-neutral-600 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white'
                    }`}
                  >
                    Live Dispatch & Mic
                  </button>
                </div>

                <div className="flex-1 min-h-0">
                  {screenSideTab === 'ai' ? (
                    <AIChatPane
                      aiMode={aiMode}
                      onChangeMode={setAiMode}
                      programmingLanguage={programmingLanguage}
                      onChangeLanguage={setProgrammingLanguage}
                      messages={activeMessages}
                      validTurnCount={validTurnCount}
                      aiQuery={aiQuery}
                      onChangeQuery={setAiQuery}
                      isAiLoading={isAiLoading}
                      rawTranscriptText={rawTranscriptText}
                      copiedId={copiedId}
                      onCopy={handleCopy}
                      onClearMemory={handleClearMemory}
                      onOpenSettings={() => setShowPromptModal(true)}
                      onAskAi={handleRunAiQuery}
                      onPushToRunner={handlePushToRunner}
                      canGhostType={Boolean(screenShare.status?.available && screenShare.status?.can_control)}
                      onGhostTypeToRunner={handleGhostTypeToRunner}
                    />
                  ) : (
                    <DispatchPane
                      isListening={isListening}
                      isInitializing={isInitializing}
                      interimText={interimText}
                      dictationError={dictationError}
                      isDictationSupported={isDictationSupported}
                      needsSecureContextSetup={needsSecureContextSetup}
                      onStartDictation={handleStartVoiceDictation}
                      onStopDictation={handleStopVoiceDictation}
                      onClearDictationError={clearDictationError}
                      onOpenLanSetup={() => setShowLanSecureModal(true)}
                      answerType={answerType}
                      onChangeAnswerType={setAnswerType}
                      isLiveTypeStreaming={isLiveTypeStreaming}
                      onToggleLiveTypeStreaming={setIsLiveTypeStreaming}
                      inputText={inputText}
                      onTypingChange={handleTypingChange}
                      onCommitManual={handleSendCustomAnswer}
                      onInsertDivider={handleInsertQuestionDivider}
                      rawTranscriptText={rawTranscriptText}
                      isAudioListening={isAudioListening}
                      onToggleAudioListen={handleToggleAudioListen}
                      onSendTranscriptToAi={(txt) => handleRunAiQuery(txt)}
                      recentAnswers={recentThreeAnswers}
                      totalAnswersCount={answers.length}
                      verdicts={verdicts}
                      onRateAnswer={handleRateAnswer}
                      onLogManualVerdict={handleLogManualVerdict}
                    />
                  )}
                </div>
              </div>
            )}
          </>
        ) : (
          <>
            <div className="lg:col-span-7 h-[640px] lg:h-full min-h-0">
              <AIChatPane
                aiMode={aiMode}
                onChangeMode={setAiMode}
                programmingLanguage={programmingLanguage}
                onChangeLanguage={setProgrammingLanguage}
                messages={activeMessages}
                validTurnCount={validTurnCount}
                aiQuery={aiQuery}
                onChangeQuery={setAiQuery}
                isAiLoading={isAiLoading}
                rawTranscriptText={rawTranscriptText}
                copiedId={copiedId}
                onCopy={handleCopy}
                onClearMemory={handleClearMemory}
                onOpenSettings={() => setShowPromptModal(true)}
                onAskAi={handleRunAiQuery}
                onPushToRunner={handlePushToRunner}
                canGhostType={Boolean(screenStatus?.available && screenStatus?.can_control)}
                onGhostTypeToRunner={handleGhostTypeToRunner}
              />
            </div>

            <div className="lg:col-span-5 lg:h-full min-h-0">
              <DispatchPane
                isListening={isListening}
                isInitializing={isInitializing}
                interimText={interimText}
                dictationError={dictationError}
                isDictationSupported={isDictationSupported}
                needsSecureContextSetup={needsSecureContextSetup}
                onStartDictation={handleStartVoiceDictation}
                onStopDictation={handleStopVoiceDictation}
                onClearDictationError={clearDictationError}
                onOpenLanSetup={() => setShowLanSecureModal(true)}
                answerType={answerType}
                onChangeAnswerType={setAnswerType}
                isLiveTypeStreaming={isLiveTypeStreaming}
                onToggleLiveTypeStreaming={setIsLiveTypeStreaming}
                inputText={inputText}
                onTypingChange={handleTypingChange}
                onCommitManual={handleSendCustomAnswer}
                onInsertDivider={handleInsertQuestionDivider}
                rawTranscriptText={rawTranscriptText}
                isAudioListening={isAudioListening}
                onToggleAudioListen={handleToggleAudioListen}
                onSendTranscriptToAi={(txt) => handleRunAiQuery(txt)}
                recentAnswers={recentThreeAnswers}
                totalAnswersCount={answers.length}
                verdicts={verdicts}
                onRateAnswer={handleRateAnswer}
                onLogManualVerdict={handleLogManualVerdict}
              />
            </div>
          </>
        )}
      </main>

      {showAnalytics && (
        <AnalyticsModal
          sessionCode={sessionCode}
          onClose={() => setShowAnalytics(false)}
        />
      )}

      <PromptSettingsModal
        isOpen={showPromptModal}
        theoryPrompt={theoryPrompt}
        codingPrompt={codingPrompt}
        codingSections={codingSections}
        isSaving={isSavingPrompts}
        onChangeTheoryPrompt={setTheoryPrompt}
        onChangeCodingPrompt={setCodingPrompt}
        onChangeCodingSections={setCodingSections}
        onResetDefaults={handleResetDefaultPrompts}
        onSave={handleSavePrompts}
        onClose={() => setShowPromptModal(false)}
      />

      <LanSecureModal
        isOpen={showLanSecureModal}
        onClose={() => setShowLanSecureModal(false)}
      />
    </div>
  );
};
