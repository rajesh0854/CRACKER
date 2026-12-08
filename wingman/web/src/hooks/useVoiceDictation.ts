import { useState, useRef, useCallback, useEffect } from 'react';

interface UseVoiceDictationOptions {
  onFinalTranscript?: (text: string) => void;
  onInterimTranscript?: (text: string) => void;
  lang?: string;
}

export interface UseVoiceDictationReturn {
  isListening: boolean;
  isInitializing: boolean;
  interimText: string;
  error: string | null;
  isSupported: boolean;
  isSecure: boolean;
  needsSecureContextSetup: boolean;
  startListening: () => Promise<void>;
  stopListening: () => void;
  clearError: () => void;
}

export function useVoiceDictation({
  onFinalTranscript,
  onInterimTranscript,
  lang = 'en-US',
}: UseVoiceDictationOptions): UseVoiceDictationReturn {
  const [isListening, setIsListening] = useState(false);
  const [isInitializing, setIsInitializing] = useState(false);
  const [interimText, setInterimText] = useState('');
  const [error, setError] = useState<string | null>(null);

  // Check browser support
  const isSupported =
    typeof window !== 'undefined' &&
    !!((window as any).SpeechRecognition || (window as any).webkitSpeechRecognition);

  // Check secure context (Chrome & Safari block mic/speech recognition on non-localhost HTTP)
  const isSecure =
    typeof window !== 'undefined'
      ? !!(
          window.isSecureContext ||
          window.location.hostname === 'localhost' ||
          window.location.hostname === '127.0.0.1'
        )
      : true;

  // Stable references for callbacks to eliminate stale closure bugs
  const onFinalRef = useRef(onFinalTranscript);
  const onInterimRef = useRef(onInterimTranscript);
  useEffect(() => {
    onFinalRef.current = onFinalTranscript;
  }, [onFinalTranscript]);
  useEffect(() => {
    onInterimRef.current = onInterimTranscript;
  }, [onInterimTranscript]);

  const recognitionRef = useRef<any>(null);
  const isListeningRef = useRef(false);
  const isStartingRef = useRef(false);
  const restartTimeoutRef = useRef<any>(null);
  const retryCountRef = useRef(0);

  const clearError = useCallback(() => {
    setError(null);
  }, []);

  const createAndStartRecognition = useCallback(() => {
    const SpeechRecognition =
      (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;

    if (!SpeechRecognition) return;

    // Clean up any existing instance listeners
    if (recognitionRef.current) {
      try {
        recognitionRef.current.onstart = null;
        recognitionRef.current.onerror = null;
        recognitionRef.current.onend = null;
        recognitionRef.current.onresult = null;
        recognitionRef.current.abort();
      } catch {}
      recognitionRef.current = null;
    }

    try {
      const recognition = new SpeechRecognition();
      recognitionRef.current = recognition;
      recognition.continuous = true;
      recognition.interimResults = true;
      recognition.lang = lang;
      recognition.maxAlternatives = 1;

      recognition.onstart = () => {
        isListeningRef.current = true;
        isStartingRef.current = false;
        setIsListening(true);
        setIsInitializing(false);
        setError(null);
        retryCountRef.current = 0;
      };

      recognition.onerror = (event: any) => {
        const errType = event.error;

        // "no-speech": Transient silence event from Chrome/Safari; ignore and let onend cycle
        if (errType === 'no-speech') {
          return;
        }

        // "aborted": Intentional or lifecycle abort; ignore
        if (errType === 'aborted') {
          return;
        }

        console.warn('[Voice Dictation Warning]', errType);

        if (errType === 'not-allowed' || errType === 'service-not-allowed') {
          isListeningRef.current = false;
          isStartingRef.current = false;
          setIsListening(false);
          setIsInitializing(false);
          setError(
            'Microphone access blocked. Click the lock/camera icon in your browser address bar to allow microphone access.'
          );
          return;
        }

        if (errType === 'network') {
          retryCountRef.current++;
          console.warn('[Voice Dictation] Speech network hiccup, auto-recovering...');
          return;
        }

        if (errType === 'audio-capture') {
          isListeningRef.current = false;
          isStartingRef.current = false;
          setIsListening(false);
          setIsInitializing(false);
          setError('Microphone hardware error. Please verify your microphone is connected and not in use by another app.');
          return;
        }

        // Generic fallback error
        setError(`Speech recognition note: ${errType}`);
      };

      recognition.onend = () => {
        // If the user hasn't explicitly stopped listening, safely auto-resume almost instantaneously
        if (isListeningRef.current) {
          if (restartTimeoutRef.current) {
            clearTimeout(restartTimeoutRef.current);
          }
          // 25ms ultra-fast resume prevents dropped words during pauses
          restartTimeoutRef.current = setTimeout(() => {
            if (isListeningRef.current) {
              try {
                createAndStartRecognition();
              } catch (e: any) {
                console.warn('[Voice Dictation] Fast auto-resume retry:', e);
                setTimeout(() => {
                  if (isListeningRef.current) {
                    try {
                      createAndStartRecognition();
                    } catch {}
                  }
                }, 75);
              }
            }
          }, 25);
        } else {
          setIsListening(false);
          setIsInitializing(false);
          setInterimText('');
        }
      };

      recognition.onresult = (event: any) => {
        let currentInterim = '';
        let finalizedChunk = '';

        for (let i = event.resultIndex; i < event.results.length; i++) {
          const item = event.results[i];
          const transcript = item[0]?.transcript || '';
          if (item.isFinal) {
            finalizedChunk += transcript + ' ';
          } else {
            currentInterim += transcript;
          }
        }

        if (finalizedChunk.trim()) {
          onFinalRef.current?.(finalizedChunk.trim());
        }

        if (currentInterim) {
          setInterimText(currentInterim);
          onInterimRef.current?.(currentInterim);
        } else if (finalizedChunk.trim()) {
          setInterimText('');
        }
      };

      recognition.start();
    } catch (e: any) {
      console.error('[Voice Dictation Start Error]', e);
      // Catch InvalidStateError if thrown during start
      if (e.name === 'InvalidStateError' && isListeningRef.current) {
        // Browser was busy; retry once after 250ms
        setTimeout(() => {
          if (isListeningRef.current) createAndStartRecognition();
        }, 250);
        return;
      }
      setError(e.message || 'Could not start speech recognition');
      isListeningRef.current = false;
      isStartingRef.current = false;
      setIsListening(false);
      setIsInitializing(false);
    }
  }, [lang]);

  const startListening = useCallback(async () => {
    // Prevent overlapping start requests
    if (isStartingRef.current || isListeningRef.current) return;
    isStartingRef.current = true;
    setIsInitializing(true);
    setError(null);
    setInterimText('');

    if (!isSupported) {
      setError(
        'Web Speech Recognition is not supported in this browser (e.g. Firefox). Please use Google Chrome, Microsoft Edge, or Safari.'
      );
      isStartingRef.current = false;
      setIsInitializing(false);
      return;
    }

    if (!isSecure) {
      setError(
        'Speech recognition requires a secure context over WiFi. Click "Fix in 30s" below for the instant Chrome/Edge flag or HTTPS.'
      );
      isStartingRef.current = false;
      setIsInitializing(false);
      return;
    }

    // Step 1: Pre-flight explicit microphone permission check
    try {
      if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        // Immediately release test tracks so hardware is ready for SpeechRecognition
        stream.getTracks().forEach((track) => track.stop());
      }
    } catch (err: any) {
      isStartingRef.current = false;
      setIsInitializing(false);
      if (err.name === 'NotAllowedError' || err.name === 'PermissionDeniedError') {
        setError(
          'Microphone permission was denied. Please allow microphone access in your browser settings (look for the icon in the address bar).'
        );
      } else if (err.name === 'NotFoundError' || err.name === 'DevicesNotFoundError') {
        setError('No microphone found on this device. Please connect a microphone.');
      } else {
        setError(`Microphone error: ${err.message || err.name}`);
      }
      return;
    }

    // Step 2: Launch SpeechRecognition engine
    isListeningRef.current = true;
    createAndStartRecognition();
  }, [isSupported, isSecure, createAndStartRecognition]);

  const stopListening = useCallback(() => {
    isListeningRef.current = false;
    isStartingRef.current = false;
    if (restartTimeoutRef.current) {
      clearTimeout(restartTimeoutRef.current);
      restartTimeoutRef.current = null;
    }

    if (recognitionRef.current) {
      try {
        recognitionRef.current.onstart = null;
        recognitionRef.current.onerror = null;
        recognitionRef.current.onend = null;
        recognitionRef.current.onresult = null;
        recognitionRef.current.stop();
      } catch {}
      recognitionRef.current = null;
    }

    setIsListening(false);
    setIsInitializing(false);
    setInterimText('');
  }, []);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      isListeningRef.current = false;
      if (restartTimeoutRef.current) clearTimeout(restartTimeoutRef.current);
      if (recognitionRef.current) {
        try {
          recognitionRef.current.abort();
        } catch {}
      }
    };
  }, []);

  return {
    isListening,
    isInitializing,
    interimText,
    error,
    isSupported,
    isSecure,
    needsSecureContextSetup: !isSecure,
    startListening,
    stopListening,
    clearError,
  };
}
