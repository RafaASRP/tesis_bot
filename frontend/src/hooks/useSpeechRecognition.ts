"use client";

import { useState, useEffect, useCallback, useRef } from 'react';

interface IWindow extends Window {
  SpeechRecognition?: new () => ISpeechRecognition;
  webkitSpeechRecognition?: new () => ISpeechRecognition;
}

interface ISpeechRecognition extends EventTarget {
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  lang: string;
  start: () => void;
  stop: () => void;
  onresult: (event: ISpeechRecognitionEvent) => void;
  onstart?: () => void;
  onerror: () => void;
  onend: () => void;
}

interface ISpeechRecognitionResult {
  length: number;
  [index: number]: {
    transcript: string;
  };
}

interface ISpeechRecognitionEvent {
  results: {
    length: number;
    [index: number]: ISpeechRecognitionResult;
  };
}

export function useSpeechRecognition() {
  const [isListening, setIsListening] = useState(false);
  const [transcript, setTranscript] = useState('');
  const [alternatives, setAlternatives] = useState<string[]>([]);
  const [supported, setSupported] = useState(false);
  const [recognitionInstance, setRecognitionInstance] = useState<ISpeechRecognition | null>(null);
  const recognitionRef = useRef<ISpeechRecognition | null>(null);
  const isIOSRef = useRef(false);
  const isActiveRef = useRef(false);
  const pendingStartRef = useRef(false);
  const retryTimerRef = useRef<NodeJS.Timeout | null>(null);

  const attachHandlers = useCallback((recognition: ISpeechRecognition) => {
    recognition.onstart = () => {
      isActiveRef.current = true;
      pendingStartRef.current = false;
      setIsListening(true);
    };

    recognition.onresult = (event: ISpeechRecognitionEvent) => {
      const resultCount = event.results.length ?? Object.keys(event.results).length;
      const primaryParts: string[] = [];
      const variantBuckets: string[][] = [[], [], [], [], []];

      for (let i = 0; i < resultCount; i++) {
        const res = event.results[i];
        const first = res?.[0]?.transcript?.trim() || '';
        if (first) primaryParts.push(first);
        for (let j = 0; j < 5; j++) {
          const alt = res?.[j]?.transcript?.trim() || first;
          if (alt) variantBuckets[j].push(alt);
        }
      }

      const primary = primaryParts.join(' ');
      const uniqueVariants = Array.from(
        new Set(variantBuckets.map((b) => b.join(' ').trim()).filter(Boolean))
      );
      setTranscript(primary);
      setAlternatives(uniqueVariants.length > 0 ? uniqueVariants : primary ? [primary] : []);
    };

    recognition.onerror = () => {
      isActiveRef.current = false;
      setIsListening(false);
    };

    recognition.onend = () => {
      isActiveRef.current = false;
      setIsListening(false);
      if (pendingStartRef.current && !isIOSRef.current) {
        pendingStartRef.current = false;
        try {
          setTranscript('');
          setAlternatives([]);
          recognition.start();
          isActiveRef.current = true;
          setIsListening(true);
        } catch {
          // Ignorar si ya fue cancelado
        }
      }
    };
  }, []);

  useEffect(() => {
    if (typeof window !== 'undefined') {
      const clientWindow = window as unknown as IWindow;
      const SpeechRecognitionAPI = clientWindow.SpeechRecognition || clientWindow.webkitSpeechRecognition;
      if (SpeechRecognitionAPI) {
        setSupported(true);
        const isIOS =
          /iPad|iPhone|iPod/.test(navigator.userAgent) ||
          (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
        isIOSRef.current = isIOS;
        const recognition = new SpeechRecognitionAPI();
        recognition.continuous = !isIOS;
        recognition.interimResults = true;
        recognition.maxAlternatives = isIOS ? 1 : 5;
        recognition.lang = 'es-MX';
        attachHandlers(recognition);
        recognitionRef.current = recognition;
        setRecognitionInstance(recognition);
      }
    }
    return () => {
      if (retryTimerRef.current) clearTimeout(retryTimerRef.current);
    };
  }, [attachHandlers]);

  const startListening = useCallback(() => {
    if (retryTimerRef.current) clearTimeout(retryTimerRef.current);

    if (isIOSRef.current && typeof window !== 'undefined') {
      const clientWindow = window as unknown as IWindow;
      const SpeechRecognitionAPI = clientWindow.SpeechRecognition || clientWindow.webkitSpeechRecognition;
      if (!SpeechRecognitionAPI) return;
      if (recognitionRef.current) {
        try {
          recognitionRef.current.onresult = () => {};
          recognitionRef.current.onend = () => {};
          recognitionRef.current.onerror = () => {};
          recognitionRef.current.stop();
        } catch {
          // Ignorar
        }
      }

      const startFreshIOS = (allowRetry: boolean) => {
        const fresh = new SpeechRecognitionAPI();
        fresh.continuous = false;
        fresh.interimResults = true;
        fresh.maxAlternatives = 1;
        fresh.lang = 'es-MX';
        attachHandlers(fresh);
        if (allowRetry) {
          const origErr = fresh.onerror;
          fresh.onerror = () => {
            origErr();
            retryTimerRef.current = setTimeout(() => {
              if (!isActiveRef.current) {
                startFreshIOS(false);
              }
            }, 350);
          };
        }
        recognitionRef.current = fresh;
        setRecognitionInstance(fresh);
        setTranscript('');
        setAlternatives([]);
        try {
          fresh.start();
          isActiveRef.current = true;
          pendingStartRef.current = false;
          setIsListening(true);
        } catch {
          isActiveRef.current = false;
          setIsListening(false);
          if (allowRetry) {
            retryTimerRef.current = setTimeout(() => {
              startFreshIOS(false);
            }, 350);
          }
        }
      };

      startFreshIOS(true);
      return;
    }

    const activeRec = recognitionRef.current || recognitionInstance;
    if (!activeRec) return;

    const attemptStart = () => {
      setTranscript('');
      setAlternatives([]);
      if (isActiveRef.current) {
        pendingStartRef.current = true;
        return;
      }
      try {
        activeRec.start();
        isActiveRef.current = true;
        pendingStartRef.current = false;
        setIsListening(true);
      } catch {
        // Si Chrome aún está cerrando la sesión previa, marcar inicio pendiente y reintentar
        pendingStartRef.current = true;
        retryTimerRef.current = setTimeout(() => {
          if (!pendingStartRef.current) return;
          try {
            activeRec.start();
            isActiveRef.current = true;
            pendingStartRef.current = false;
            setIsListening(true);
          } catch {
            // Se reanudará automáticamente en onend si pendingStartRef sigue activo
          }
        }, 180);
      }
    };

    attemptStart();
  }, [recognitionInstance, attachHandlers]);

  const stopListening = useCallback(() => {
    pendingStartRef.current = false;
    if (retryTimerRef.current) clearTimeout(retryTimerRef.current);
    const activeRec = recognitionRef.current || recognitionInstance;
    if (activeRec) {
      try {
        activeRec.stop();
      } catch {
        // Manejo defensivo
      }
    }
    isActiveRef.current = false;
    setIsListening(false);
  }, [recognitionInstance]);

  return {
    startListening,
    stopListening,
    isListening,
    transcript,
    alternatives,
    supported,
  };
}
