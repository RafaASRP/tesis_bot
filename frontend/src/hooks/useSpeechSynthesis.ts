"use client";

import { useState, useCallback, useEffect, useRef } from 'react';

export const useSpeechSynthesis = () => {
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [supported, setSupported] = useState(false);
  const timerRef = useRef<NodeJS.Timeout | null>(null);
  const utteranceRef = useRef<SpeechSynthesisUtterance | null>(null);
  const isMobileRef = useRef(false);
  const unlockedRef = useRef(false);

  useEffect(() => {
    // Verificación segura para evitar errores de SSR en Next.js
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      setSupported(true);
      isMobileRef.current =
        /Android|webOS|iPhone|iPad|iPod|BlackBerry|IEMobile|Opera Mini/i.test(navigator.userAgent) ||
        (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

      // Cargar voces y desbloquear audio TTS en el primer toque en móviles/iOS
      window.speechSynthesis.getVoices();
      const unlockOnTouch = () => {
        if (unlockedRef.current || !isMobileRef.current) return;
        unlockedRef.current = true;
        try {
          const silent = new SpeechSynthesisUtterance(" ");
          silent.volume = 0;
          silent.lang = "es-MX";
          window.speechSynthesis.speak(silent);
        } catch {
          // Ignorar
        }
      };
      window.addEventListener("touchstart", unlockOnTouch, { passive: true, once: true });
      window.addEventListener("click", unlockOnTouch, { passive: true, once: true });
      return () => {
        window.removeEventListener("touchstart", unlockOnTouch);
        window.removeEventListener("click", unlockOnTouch);
        if (timerRef.current) clearTimeout(timerRef.current);
      };
    }
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, []);

  const speak = useCallback((text: string, onEndCallback?: () => void) => {
    if (typeof window === "undefined" || !("speechSynthesis" in window) || !text?.trim()) return;

    if (timerRef.current) clearTimeout(timerRef.current);

    const runSpeak = () => {
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = "es-MX";
      const voices = window.speechSynthesis.getVoices();
      const esVoice =
        voices.find((v) => /es[-_]MX/i.test(v.lang)) ||
        voices.find((v) => /^es/i.test(v.lang));
      if (esVoice) {
        utterance.voice = esVoice;
      }
      // Modulación estricta a 0.85x para accesibilidad cognitiva de adultos mayores
      utterance.rate = 0.85;
      utterance.pitch = 1.0;
      utterance.volume = 1.0;

      utterance.onstart = () => setIsSpeaking(true);
      utterance.onend = () => {
        setIsSpeaking(false);
        onEndCallback?.();
      };
      utterance.onerror = () => {
        setIsSpeaking(false);
        onEndCallback?.();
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
      }
      runSpeak();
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

  return { speak, stop, isSpeaking, supported };
};
