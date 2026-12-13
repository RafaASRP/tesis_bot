"use client";

import { useState, useCallback, useEffect, useRef } from 'react';

export const useSpeechSynthesis = () => {
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [supported, setSupported] = useState(false);
  const timerRef = useRef<NodeJS.Timeout | null>(null);
  const utteranceRef = useRef<SpeechSynthesisUtterance | null>(null);
  const isMobileRef = useRef(false);

  useEffect(() => {
    // Verificación segura para evitar errores de SSR en Next.js
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      setSupported(true);
      isMobileRef.current =
        /Android|webOS|iPhone|iPad|iPod|BlackBerry|IEMobile|Opera Mini/i.test(navigator.userAgent) ||
        (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
      window.speechSynthesis.getVoices();
      const warmVoices = () => window.speechSynthesis.getVoices();
      window.speechSynthesis.addEventListener?.("voiceschanged", warmVoices);
      return () => {
        window.speechSynthesis.removeEventListener?.("voiceschanged", warmVoices);
        if (timerRef.current) clearTimeout(timerRef.current);
      };
    }
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, []);

  const unlockAudio = useCallback(() => {
    if (typeof window === "undefined") return;
    try {
      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (AudioCtx) {
        const ctx = new AudioCtx();
        if (ctx.state === "suspended") {
          ctx.resume().catch(() => {});
        }
        const buf = ctx.createBuffer(1, 1, 22050);
        const src = ctx.createBufferSource();
        src.buffer = buf;
        src.connect(ctx.destination);
        src.start(0);
        setTimeout(() => {
          ctx.close().catch(() => {});
        }, 250);
      }
    } catch {
      // Ignorar si AudioContext no está disponible
    }
    try {
      if ("speechSynthesis" in window && window.speechSynthesis.paused) {
        window.speechSynthesis.resume();
      }
    } catch {
      // Ignorar
    }
  }, []);

  const resolveMobileSpanishLang = (): string => {
    try {
      const voices = window.speechSynthesis.getVoices();
      if (!voices || voices.length === 0) return "es-MX";
      const normalized = voices.map((v) => v.lang.replace("_", "-"));
      const preferred = ["es-MX", "es-US", "es-419", "es-ES"];
      for (const p of preferred) {
        const match = normalized.find((l) => l.toLowerCase() === p.toLowerCase());
        if (match) return match;
      }
      const anyEs = normalized.find((l) => l.toLowerCase().startsWith("es"));
      if (anyEs) return anyEs;
    } catch {
      // Ignorar
    }
    return "es-MX";
  };

  const speak = useCallback((text: string, onEndCallback?: () => void) => {
    if (typeof window === "undefined" || !("speechSynthesis" in window) || !text?.trim()) return;

    if (timerRef.current) clearTimeout(timerRef.current);

    const runSpeak = () => {
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = isMobileRef.current ? resolveMobileSpanishLang() : "es-MX";
      // Modulación estricta a 0.85x para accesibilidad cognitiva de adultos mayores
      utterance.rate = 0.85;
      utterance.pitch = 1.0;
      utterance.volume = 1.0;

      let callbackFired = false;
      const fireEndOnce = () => {
        if (callbackFired) return;
        callbackFired = true;
        onEndCallback?.();
      };

      utterance.onstart = () => setIsSpeaking(true);
      utterance.onend = () => {
        setIsSpeaking(false);
        fireEndOnce();
      };
      utterance.onerror = (ev) => {
        setIsSpeaking(false);
        const errCode = (ev as unknown as { error?: string })?.error;
        if (errCode === "canceled" || errCode === "interrupted") return;
        fireEndOnce();
      };

      utteranceRef.current = utterance;
      if (window.speechSynthesis.paused) {
        window.speechSynthesis.resume();
      }
      window.speechSynthesis.speak(utterance);
    };

    if (isMobileRef.current) {
      if (window.speechSynthesis.speaking || window.speechSynthesis.pending) {
        window.speechSynthesis.cancel();
        timerRef.current = setTimeout(runSpeak, 60);
      } else {
        runSpeak();
      }
    } else {
      window.speechSynthesis.cancel();
      // En Chrome/macOS se requiere un breve retardo tras cancel() para que speak() no sea descartado
      timerRef.current = setTimeout(runSpeak, 80);
    }
  }, []);

  const stop = useCallback(() => {
    if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
    if (timerRef.current) clearTimeout(timerRef.current);
    window.speechSynthesis.cancel();
    setIsSpeaking(false);
  }, []);

  return { speak, stop, unlockAudio, isSpeaking, supported };
};
