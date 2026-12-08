import { useState, useEffect, useRef, useCallback } from 'react';
import { AnswerItem, Participant, Role, ScreenShareStatus, SignalEvent, SignalType, StreamingDraft } from '../types';

interface UseCrackerSocketOptions {
  sessionCode: string;
  role: Role;
  name: string;
  enabled?: boolean;
}

export function useCrackerSocket({ sessionCode, role, name, enabled = true }: UseCrackerSocketOptions) {
  const [isConnected, setIsConnected] = useState(false);
  const [latency, setLatency] = useState<number | null>(null);
  const [answers, setAnswers] = useState<AnswerItem[]>([]);
  const [activeSignal, setActiveSignal] = useState<SignalEvent | null>(null);
  const [signalHistory, setSignalHistory] = useState<SignalEvent[]>([]);
  const [roster, setRoster] = useState<Participant[]>([]);
  const [liveTranscription, setLiveTranscription] = useState<{ speaker: string; text: string; is_final: boolean } | null>(null);
  const [audioRelayChunk, setAudioRelayChunk] = useState<string | null>(null);
  const [streamingDraft, setStreamingDraft] = useState<StreamingDraft | null>(null);
  const [runnerSignal, setRunnerSignal] = useState<SignalEvent | null>(null);
  const [screenStatus, setScreenStatus] = useState<ScreenShareStatus | null>(null);

  const socketRef = useRef<WebSocket | null>(null);
  const pingIntervalRef = useRef<any>(null);
  const pingTimestampRef = useRef<number>(0);
  const activeSignalTimerRef = useRef<any>(null);
  const reconnectAttemptsRef = useRef<number>(0);
  const reconnectTimerRef = useRef<any>(null);
  const isUnmountedRef = useRef<boolean>(false);

  const clearActiveSignal = useCallback(() => {
    setActiveSignal(null);
  }, []);

  const clearRunnerSignal = useCallback(() => {
    setRunnerSignal(null);
  }, []);

  const triggerVibration = useCallback((signalType: SignalType) => {
    if (typeof window !== 'undefined' && 'vibrate' in navigator) {
      if (signalType === 'DONT_ANSWER' || signalType === 'DANGER_WRONG_TRACK') {
        navigator.vibrate([300, 100, 300, 100, 400]);
      } else {
        navigator.vibrate([150, 80, 150]);
      }
    }
  }, []);

  useEffect(() => {
    isUnmountedRef.current = false;
    if (!enabled || !sessionCode) return;

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const host = window.location.host;
    const wsUrl = `${protocol}//${host}/ws/${sessionCode.toUpperCase()}/${role}?name=${encodeURIComponent(name || role)}`;

    const connect = () => {
      if (isUnmountedRef.current) return;
      if (socketRef.current) {
        try {
          socketRef.current.onopen = null;
          socketRef.current.onclose = null;
          socketRef.current.onerror = null;
          socketRef.current.onmessage = null;
          socketRef.current.close();
        } catch {}
      }

      const ws = new WebSocket(wsUrl);
      socketRef.current = ws;

      ws.onopen = () => {
        setIsConnected(true);
        reconnectAttemptsRef.current = 0;
        if (pingIntervalRef.current) clearInterval(pingIntervalRef.current);
        // Start ping/pong keepalive every 5 seconds
        pingIntervalRef.current = setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) {
            pingTimestampRef.current = Date.now();
            ws.send(JSON.stringify({ type: 'ping', time: pingTimestampRef.current }));
          }
        }, 5000);
      };

      ws.onclose = () => {
        setIsConnected(false);
        if (pingIntervalRef.current) clearInterval(pingIntervalRef.current);

        if (!isUnmountedRef.current && enabled) {
          // Exponential backoff: 1s, 1.5s, 2.25s, ... capped at 8s
          const delay = Math.min(1000 * Math.pow(1.5, reconnectAttemptsRef.current), 8000);
          reconnectAttemptsRef.current += 1;
          console.warn(`[WebSocket] Disconnected from session. Reconnecting in ${(delay / 1000).toFixed(1)}s (attempt ${reconnectAttemptsRef.current})...`);
          if (reconnectTimerRef.current) clearTimeout(reconnectTimerRef.current);
          reconnectTimerRef.current = setTimeout(() => {
            connect();
          }, delay);
        }
      };

      ws.onerror = (err) => {
        console.error('[WebSocket Error]', err);
      };

      ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);

          switch (data.type) {
            case 'welcome':
              if (data.roster) setRoster(data.roster);
              if (data.history && Array.isArray(data.history)) {
                setAnswers(data.history);
              }
              if (data.screen_status) {
                setScreenStatus(data.screen_status);
              }
              break;

            case 'pong':
              if (pingTimestampRef.current) {
                setLatency(Date.now() - pingTimestampRef.current);
              }
              break;

            case 'roster_update':
              if (data.roster) setRoster(data.roster);
              break;

            case 'new_answer':
              setAnswers((prev) => {
                const existingIdx = prev.findIndex((a) => a.id === data.id);
                if (existingIdx !== -1) {
                  const next = [...prev];
                  next[existingIdx] = data;
                  return next;
                }
                return [...prev, data];
              });
              setStreamingDraft((curr) => (curr && curr.streamId === data.id ? null : curr));
              break;

            case 'stream_draft':
              if (data.is_final) {
                setStreamingDraft(null);
              } else {
                setStreamingDraft({
                  streamId: data.stream_id,
                  text: data.text,
                  isFinal: false,
                  senderName: data.sender_name,
                  senderRole: data.sender_role,
                  answerType: data.answer_type,
                  timestamp: data.timestamp,
                });
              }
              break;

            case 'signal_alert':
              setActiveSignal(data);
              setSignalHistory((prev) => [data, ...prev.slice(0, 19)]);
              triggerVibration(data.signal_type);
              
              // Auto dismiss signal after 12 seconds unless new one arrives
              if (activeSignalTimerRef.current) clearTimeout(activeSignalTimerRef.current);
              activeSignalTimerRef.current = setTimeout(() => {
                setActiveSignal(null);
              }, 12000);
              break;

            case 'runner_signal':
              setRunnerSignal(data);
              triggerVibration('DONT_ANSWER');
              break;

            case 'live_transcription':
              setLiveTranscription({
                speaker: data.speaker,
                text: data.text,
                is_final: data.is_final,
              });
              break;

            case 'audio_relay':
              if (data.audio) {
                setAudioRelayChunk(data.audio);
              }
              break;

            case 'screen_status':
              setScreenStatus({
                session_code: data.session_code,
                available: Boolean(data.available),
                streaming: Boolean(data.streaming),
                paused_by_runner: Boolean(data.paused_by_runner),
                local_input_yield: Boolean(data.local_input_yield),
                can_control: Boolean(data.can_control),
                control_reason: data.control_reason || '',
                agent_os: data.agent_os || '',
                agent_name: data.agent_name || '',
                displays: Array.isArray(data.displays) ? data.displays : [],
                codecs: Array.isArray(data.codecs) ? data.codecs : [],
                active_codec: data.active_codec || 'jpeg',
                active_preset: data.active_preset || 'crisp',
                active_display: Number(data.active_display ?? 0),
                active_roi: data.active_roi ?? null,
                viewer_count: Number(data.viewer_count ?? 0),
                controller_id: data.controller_id ?? null,
                controller_name: data.controller_name ?? null,
              });
              break;

            default:
              break;
          }
        } catch (e) {
          console.error('Failed to parse WS message:', e);
        }
      };
    };

    connect();

    return () => {
      isUnmountedRef.current = true;
      if (reconnectTimerRef.current) clearTimeout(reconnectTimerRef.current);
      if (pingIntervalRef.current) clearInterval(pingIntervalRef.current);
      if (activeSignalTimerRef.current) clearTimeout(activeSignalTimerRef.current);
      if (socketRef.current) {
        socketRef.current.close();
      }
    };
  }, [sessionCode, role, name, enabled, triggerVibration]);

  const sendAnswer = useCallback((text: string, answer_type: 'text' | 'code' | 'approach' = 'text') => {
    if (socketRef.current?.readyState === WebSocket.OPEN) {
      socketRef.current.send(
        JSON.stringify({
          type: 'send_answer',
          text,
          answer_type,
          timestamp: Date.now(),
        })
      );
    }
  }, []);

  const sendStreamDraft = useCallback((streamId: string, text: string, isFinal: boolean = false, answer_type: 'text' | 'code' | 'approach' = 'text') => {
    if (socketRef.current?.readyState === WebSocket.OPEN) {
      socketRef.current.send(
        JSON.stringify({
          type: 'stream_draft',
          stream_id: streamId,
          text,
          is_final: isFinal,
          answer_type,
          timestamp: Date.now(),
        })
      );
    }
  }, []);

  const commitAnswer = useCallback((streamId: string, text: string, answer_type: 'text' | 'code' | 'approach' = 'text') => {
    if (socketRef.current?.readyState === WebSocket.OPEN) {
      socketRef.current.send(
        JSON.stringify({
          type: 'commit_answer',
          stream_id: streamId,
          text,
          answer_type,
          timestamp: Date.now(),
        })
      );
    }
  }, []);

  const sendSignal = useCallback((signal_type: SignalType, message?: string) => {
    if (socketRef.current?.readyState === WebSocket.OPEN) {
      socketRef.current.send(
        JSON.stringify({
          type: 'signal',
          signal_type,
          message: message || '',
        })
      );
    }
  }, []);

  const sendTranscription = useCallback((text: string, speaker: string = 'interviewer', is_final: boolean = true) => {
    if (socketRef.current?.readyState === WebSocket.OPEN) {
      socketRef.current.send(
        JSON.stringify({
          type: 'transcription',
          text,
          speaker,
          is_final,
        })
      );
    }
  }, []);

  const sendAudioChunk = useCallback((base64Data: string) => {
    if (socketRef.current?.readyState === WebSocket.OPEN) {
      socketRef.current.send(
        JSON.stringify({
          type: 'audio_chunk',
          data: base64Data,
        })
      );
    }
  }, []);

  const sendCode = useCallback((code: string, language: string = 'python', approach: string = '', complexity: string = '') => {
    if (socketRef.current?.readyState === WebSocket.OPEN) {
      socketRef.current.send(
        JSON.stringify({
          type: 'send_code',
          code,
          language,
          approach,
          complexity,
        })
      );
    }
  }, []);

  const toggleAudioListen = useCallback((enabled: boolean) => {
    if (socketRef.current?.readyState === WebSocket.OPEN) {
      socketRef.current.send(
        JSON.stringify({
          type: 'toggle_audio_listen',
          enabled,
        })
      );
    }
  }, []);

  const sendRunnerSignal = useCallback((signal_type: string, message?: string) => {
    if (socketRef.current?.readyState === WebSocket.OPEN) {
      socketRef.current.send(
        JSON.stringify({
          type: 'runner_signal',
          signal_type,
          message: message || '',
        })
      );
    }
  }, []);

  return {
    isConnected,
    latency,
    answers,
    activeSignal,
    runnerSignal,
    signalHistory,
    roster,
    liveTranscription,
    audioRelayChunk,
    streamingDraft,
    screenStatus,
    sendAnswer,
    sendStreamDraft,
    commitAnswer,
    sendSignal,
    sendRunnerSignal,
    sendTranscription,
    sendAudioChunk,
    sendCode,
    toggleAudioListen,
    clearActiveSignal,
    clearRunnerSignal,
  };
}
