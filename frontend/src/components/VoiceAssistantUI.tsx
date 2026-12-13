"use client";

import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useSpeechRecognition } from '../hooks/useSpeechRecognition';
import { useSpeechSynthesis } from '../hooks/useSpeechSynthesis';
import {
  sendChatMessage,
  getEphemeralSessionId,
  rotateEphemeralSessionId,
  resetChatSession,
  sendTelemetryMetrics,
  submitSUSSurvey,
} from '../lib/api';
import { ProcedureModal } from './ProcedureModal';
import FeedbackSUS from './FeedbackSUS';
import { ExperimentalCameraOCR } from './ExperimentalCameraOCR';

const SPANISH_SPELLING_TOKENS: Record<string, string> = {
  a: 'a', ah: 'a', be: 'b', b: 'b', 'be grande': 'b', ce: 'c', c: 'c', de: 'd', d: 'd',
  e: 'e', eh: 'e', efe: 'f', f: 'f', ge: 'g', g: 'g', hache: 'h', ache: 'h', h: 'h',
  i: 'i', 'i latina': 'i', jota: 'j', j: 'j', ka: 'k', k: 'k',
  ele: 'l', l: 'l', eme: 'm', m: 'm', ene: 'n', n: 'n', 'eñe': 'ñ', ñ: 'ñ',
  o: 'o', oh: 'o', pe: 'p', p: 'p', cu: 'q', q: 'q', erre: 'r', ere: 'r', r: 'r',
  ese: 's', s: 's', te: 't', t: 't', u: 'u', uh: 'u', uve: 'v', ve: 'v', v: 'v', 'be chica': 'v',
  'doble uve': 'w', 'doble u': 'w', w: 'w', equis: 'x', x: 'x',
  ye: 'y', 'i griega': 'y', y: 'y', zeta: 'z', ceta: 'z', z: 'z',
  cero: '0', uno: '1', dos: '2', tres: '3', cuatro: '4',
  cinco: '5', seis: '6', siete: '7', ocho: '8', nueve: '9',
  arroba: '@', punto: '.', guion: '-', 'guión': '-', 'guion bajo': '_',
};

function pickBestVoiceAlternative(
  alternatives: string[],
  fallbackTranscript: string,
  lastBotMessage: string,
  isSpellingMode: boolean
): string {
  const candidates = alternatives.length > 0 ? alternatives : [fallbackTranscript];
  if (candidates.length <= 1) return candidates[0] || fallbackTranscript;

  const botLow = lastBotMessage.toLowerCase();
  const expectsEmail = /correo|arroba|usuario de llave/i.test(botLow);
  const expectsConfirm = /sí o no|¿es correct[oa]|¿son correct[oa]s|¿confirmas|¿ya cuentas|¿te gustaría|¿deseas|¿necesitas|ind[ií]came si|inapam/i.test(botLow);
  const expectsProcedure = /cuál te gustaría|qué trámite|puedo ayudarte con/i.test(botLow);
  const expectsCurp = /curp\s+de\s+18|clave\s+curp|18\s+caracteres/i.test(botLow);

  let best = candidates[0];
  let bestScore = -1;

  candidates.forEach((cand, idx) => {
    const low = cand.toLowerCase();
    const plain = low.replace(/[.,!¡?¿\s]+/g, ' ').trim();
    const compactAlnum = cand.replace(/[^a-zA-Z0-9]/g, '').toUpperCase();
    let score = candidates.length - idx; // leve preferencia por el ranking original de Chrome

    if (expectsCurp) {
      if (/[A-Z]{4}\d{6}[HMX][A-Z]{5}[A-Z0-9]\d/.test(compactAlnum)) score += 60;
      else if (compactAlnum.length === 18) score += 25;
      else if (compactAlnum.length > 14) score += compactAlnum.length;
    }

    if (expectsEmail) {
      if (/@|\barroba\b/i.test(low)) score += 20;
      if (/\b(?:gmail|hotmail|outlook|yahoo|live|icloud|punto\s+com)\b/i.test(low)) score += 15;
    }

    if (expectsConfirm) {
      if (/^(?:s[ií]|no)$/.test(plain)) score += 35;
      else if (/^(?:s[ií]|no|correcto|incorrecto|es correcto|no es correcto|ya tengo|ya cuento)\b/i.test(plain)) score += 25;
      else if (/\b(?:s[ií]|no|correcto|incorrecto)\b/i.test(plain)) score += 15;
    }

    if (expectsProcedure) {
      if (/\b(?:curp|acta|nacimiento|imss|semanas|nss|pasaporte|llave)\b/i.test(low)) score += 20;
    }

    if (isSpellingMode) {
      const toks = low.split(/\s+/).filter(Boolean);
      const letterHits = toks.filter(
        (t) => t.length === 1 || SPANISH_SPELLING_TOKENS[t] !== undefined || t === 'espacio' || t === 'de'
      ).length;
      if (toks.length > 0) {
        score += Math.round((letterHits / toks.length) * 20);
      }
    }

    if (score > bestScore) {
      bestScore = score;
      best = cand;
    }
  });

  return best;
}

function smartFormatVoiceTranscript(rawText: string, forceSpelling: boolean): string {
  let text = rawText.trim();
  if (!text) return '';

  // 1. Expandir nombres de letras antes de aplicar mayúscula/minúscula (ej. "ce mayúscula" -> "c mayúscula")
  const letterNameEntries = Object.entries(SPANISH_SPELLING_TOKENS).filter(([, v]) => /^[a-zñ]$/i.test(v));
  for (const [name, letter] of letterNameEntries) {
    if (name.length > 1) {
      text = text.replace(
        new RegExp(`\\b${name}\\s+(?:en\\s+)?may[uú]scula\\b`, 'gi'),
        letter.toUpperCase()
      );
      text = text.replace(
        new RegExp(`\\b(?:en\\s+)?may[uú]scula\\s+${name}\\b`, 'gi'),
        letter.toUpperCase()
      );
      text = text.replace(
        new RegExp(`\\b${name}\\s+(?:en\\s+)?min[uú]scula\\b`, 'gi'),
        letter.toLowerCase()
      );
      text = text.replace(
        new RegExp(`\\b(?:en\\s+)?min[uú]scula\\s+${name}\\b`, 'gi'),
        letter.toLowerCase()
      );
    }
  }

  // Manejar "X (en) mayúscula" / "(en) mayúscula X" y "X (en) minúscula"
  text = text.replace(/\b([a-záéíóúñ])\s+(?:en\s+)?may[uú]scula\b/gi, (_, ch) => ch.toUpperCase());
  text = text.replace(/\b(?:en\s+)?may[uú]scula\s+([a-záéíóúñ])\b/gi, (_, ch) => ch.toUpperCase());
  text = text.replace(/\b([a-záéíóúñ])\s+(?:en\s+)?min[uú]scula\b/gi, (_, ch) => ch.toLowerCase());
  text = text.replace(/\b(?:en\s+)?min[uú]scula\s+([a-záéíóúñ])\b/gi, (_, ch) => ch.toLowerCase());

  // 2. Normalizar símbolos dictados
  let norm = text;
  for (const [phrase, ch] of Object.entries(SPANISH_SPELLING_TOKENS)) {
    if (phrase.includes(' ')) {
      norm = norm.replace(new RegExp(`\\b${phrase}\\b`, 'gi'), ` ${ch} `);
    }
  }
  norm = norm
    .replace(/\barroba\b/gi, '@')
    .replace(/\bpunto\b/gi, '.')
    .replace(/\bguion\b|\bguión\b/gi, '-')
    .replace(/\basterisco\b/gi, '*')
    .replace(/\b(?:signo\s+de\s+)?pesos\b/gi, '$');

  // Si contiene analogías ("d de dedo") o frases introductorias ("te lo voy a deletrear"),
  // preservar espacios para que el backend extraiga las letras con precisión.
  if (/\b(?:de|como)\s+[a-záéíóúñü]+\b/i.test(norm) || /\bdeletre/i.test(norm)) {
    return norm;
  }

  const tokens = norm.replace(/[,;:!?¿¡]/g, ' ').split(/\s+/).filter(Boolean);
  const ignoredModifiers = new Set(['en', 'mayuscula', 'mayúscula', 'minuscula', 'minúscula', 'letra', 'numero', 'número']);
  const meaningfulTokens = tokens.filter((t) => !ignoredModifiers.has(t.toLowerCase()));
  const allAreSpellingTokens =
    meaningfulTokens.length >= 2 &&
    meaningfulTokens.every((t) => {
      const clean = t.replace(/\.$/, '');
      const low = clean.toLowerCase();
      return (
        clean.length === 1 ||
        /^\d+$/.test(clean) ||
        SPANISH_SPELLING_TOKENS[low] !== undefined ||
        low === 'espacio'
      );
    });
  const commonConnectorOnly = new Set(['a', 'e', 'o', 'u', 'y', 'te', 'de', 'se', 've', 'le', 'me', 'la', 'el']);
  const hasNonConnectorSpelling = meaningfulTokens.some(
    (t) => !commonConnectorOnly.has(t.replace(/\.$/, '').toLowerCase())
  );

  // 3. Concatenar únicamente cuando todos los tokens son letras/dígitos deletreados (nunca frases normales)
  if ((forceSpelling && allAreSpellingTokens) || (allAreSpellingTokens && meaningfulTokens.length >= 3 && hasNonConnectorSpelling)) {
    return meaningfulTokens
      .map((tok) => {
        const clean = tok.replace(/\.$/, '');
        if (clean.length === 1 && clean === clean.toUpperCase() && /[A-ZÁÉÍÓÚÑ]/.test(clean)) {
          return clean;
        }
        const low = clean.toLowerCase();
        if (SPANISH_SPELLING_TOKENS[low]) return SPANISH_SPELLING_TOKENS[low];
        if (low === 'espacio') return ' ';
        return clean;
      })
      .join('');
  }

  // 3b. Si STT fusionó un par de letras en una sílaba corta (ej. "Pa S T E N"), unir igual
  if (meaningfulTokens.length >= 3) {
    const blockedWords = new Set(['mi', 'tu', 'su', 'el', 'la', 'los', 'las', 'de', 'del', 'con', 'por', 'para', 'que', 'es', 'son', 'no', 'si', 'sí']);
    let letterHits = 0;
    const canJoinMixed = meaningfulTokens.every((t) => {
      const clean = t.replace(/\.$/, '');
      const low = clean.toLowerCase();
      if (clean.length === 1 || /^\d+$/.test(clean) || SPANISH_SPELLING_TOKENS[low] !== undefined || low === 'espacio') {
        if (low !== 'espacio') letterHits += 1;
        return true;
      }
      return /^[a-zñáéíóúü]{2,3}$/i.test(clean) && !blockedWords.has(low);
    });
    if (canJoinMixed && letterHits >= 3 && letterHits * 2 >= meaningfulTokens.length) {
      return meaningfulTokens
        .map((tok) => {
          const clean = tok.replace(/\.$/, '');
          const low = clean.toLowerCase();
          if (SPANISH_SPELLING_TOKENS[low]) return SPANISH_SPELLING_TOKENS[low];
          if (low === 'espacio') return ' ';
          return clean;
        })
        .join('');
    }
  }

  // 4. Si contiene '@' (correo), eliminar espacios indebidos en usuario y dominio sin afectar frases previas
  if (norm.includes('@')) {
    norm = norm.replace(/\s*@\s*/g, '@').replace(/\s*\.\s*/g, '.');
    const atIdx = norm.indexOf('@');
    const beforeAt = norm.slice(0, atIdx);
    const afterAt = norm.slice(atIdx).replace(/\s+/g, '');
    const fillerMatch = beforeAt.match(/^(.*?\b(?:es|usuario|correo)\b\s+)(.+)$/i);
    if (fillerMatch) {
      return `${fillerMatch[1]}${fillerMatch[2].replace(/\s+/g, '')}${afterAt}`;
    }
    return `${beforeAt.replace(/\s+/g, '')}${afterAt}`;
  }

  return norm;
}

// Bandera para habilitar/deshabilitar fácilmente la versión de prueba de captura por foto
const ENABLE_EXPERIMENTAL_OCR = true;

const QUICK_PROCEDURES = [
  { label: 'CURP', prompt: 'Quiero consultar mi CURP' },
  { label: 'Acta de Nacimiento', prompt: 'Necesito tramitar mi Acta de Nacimiento' },
  { label: 'Semanas IMSS', prompt: 'Quiero consultar mis semanas cotizadas del IMSS' },
  { label: 'Número de Seguro Social (NSS)', prompt: 'Quiero consultar o tramitar mi Número de Seguridad Social (NSS)' },
  { label: 'Pasaporte SRE', prompt: 'Quiero información y costos del Pasaporte' },
];

interface Message {
  id: string;
  text: string;
  sender: 'user' | 'bot';
}

export default function VoiceAssistantUI() {
  const [isInitialized, setIsInitialized] = useState(false);
  const [messages, setMessages] = useState<Message[]>([]);
  const [isProcessing, setIsProcessing] = useState(false);
  const [showHitlModal, setShowHitlModal] = useState(false);
  const [showSUSModal, setShowSUSModal] = useState(false);
  const [showCameraModal, setShowCameraModal] = useState(false);
  const [cameraMode, setCameraMode] = useState<'curp' | 'semanas_imss'>('curp');
  const [activeProcedure, setActiveProcedure] = useState("Trámite Federal gob.mx");
  const [pendingRpa, setPendingRpa] = useState<{
    endpoint: string;
    payload: Record<string, unknown>;
  } | null>(null);
  const [isDarkMode, setIsDarkMode] = useState(false);
  const [isTouchDevice, setIsTouchDevice] = useState(false);
  const [textInput, setTextInput] = useState("");
  const [isSpellingMode, setIsSpellingMode] = useState(false);
  const [isMicMuted, setIsMicMuted] = useState(false);
  const isMicMutedRef = useRef(false);
  const awaitingAnotherProcedureRef = useRef(false);
  const pendingChainCommandRef = useRef<string | null>(null);
  
  const sessionIdRef = useRef<string>("");
  const taskStartRef = useRef<number>(Date.now());
  const errorCountRef = useRef<number>(0);
  const lastProcessedRef = useRef("");
  const wasListeningRef = useRef(false);
  const hiddenAtRef = useRef<number | null>(null);
  const shouldResetOnReturnRef = useRef(false);
  const silenceTimerRef = useRef<NodeJS.Timeout | null>(null);
  const introTimersRef = useRef<NodeJS.Timeout[]>([]);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  
  const { startListening, stopListening, isListening, transcript, alternatives, supported: sttSupported } = useSpeechRecognition();
  const { speak, stop: stopSpeaking, unlockAudio, isSpeaking } = useSpeechSynthesis();

  useEffect(() => {
    const mobileOrTablet =
      /Android|webOS|iPhone|iPad|iPod|BlackBerry|IEMobile|Opera Mini/i.test(navigator.userAgent) ||
      (window.matchMedia && window.matchMedia('(pointer: coarse)').matches && navigator.maxTouchPoints > 0);
    setIsTouchDevice(mobileOrTablet);

    if (mobileOrTablet) {
      try {
        if ('caches' in window) {
          window.caches.keys().then((names) => {
            names.forEach((name) => {
              window.caches.delete(name).catch(() => {});
            });
          }).catch(() => {});
        }
        if ('serviceWorker' in navigator) {
          navigator.serviceWorker.getRegistrations().then((regs) => {
            regs.forEach((reg) => {
              reg.unregister().catch(() => {});
            });
          }).catch(() => {});
        }
        window.sessionStorage.clear();
        window.localStorage.clear();
      } catch {
        // Ignorar restricciones de almacenamiento en navegador móvil
      }
    }

    const mediaQuery = window.matchMedia('(prefers-color-scheme: dark)');
    const applyTheme = (dark: boolean) => {
      setIsDarkMode(dark);
      document.body.style.backgroundColor = dark ? '#0f172a' : '#f8fafc';
      document.body.style.color = dark ? '#f8fafc' : '#0f172a';
    };
    
    applyTheme(mediaQuery.matches);
    const handler = (e: MediaQueryListEvent) => applyTheme(e.matches);
    mediaQuery.addEventListener('change', handler);
    return () => mediaQuery.removeEventListener('change', handler);
  }, []);

  const toggleTheme = () => {
    setIsDarkMode((prev) => {
      const next = !prev;
      document.body.style.backgroundColor = next ? '#0f172a' : '#f8fafc';
      document.body.style.color = next ? '#f8fafc' : '#0f172a';
      return next;
    });
  };

  const clearIntroTimers = useCallback(() => {
    introTimersRef.current.forEach((t) => clearTimeout(t));
    introTimersRef.current = [];
  }, []);

  useEffect(() => {
    const handleUnloadPurge = () => {
      if (sessionIdRef.current) {
        resetChatSession(sessionIdRef.current);
      }
    };
    window.addEventListener('pagehide', handleUnloadPurge);
    window.addEventListener('beforeunload', handleUnloadPurge);
    return () => {
      window.removeEventListener('pagehide', handleUnloadPurge);
      window.removeEventListener('beforeunload', handleUnloadPurge);
      clearIntroTimers();
    };
  }, [clearIntroTimers]);

  const handleSystemStart = () => {
    clearIntroTimers();
    if (isTouchDevice) {
      unlockAudio();
    }
    setIsInitialized(true);

    const step1 =
      "¡Hola! Qué gusto saludarte. Soy GovAssist, tu asistente personal para hacer tus trámites de identidad y seguridad social de forma fácil y segura, paso a paso.";
    const step2 =
      "Antes de empezar, te aviso que cada vez que yo termine de hablar, tu micrófono se encenderá solo para escucharte. Si prefieres escribir, también puedes usar el teclado.";
    const step3 =
      "Hoy puedo ayudarte con cinco trámites: CURP, Acta de Nacimiento, Semanas Cotizadas del IMSS, Número de Seguridad Social (NSS) y Pasaporte. ¿Con cuál te gustaría empezar?";

    setMessages([{ id: 'intro-1', text: step1, sender: 'bot' }]);

    speak(step1, () => {
      const t1 = setTimeout(() => {
        setMessages((prev) => [...prev, { id: 'intro-2', text: step2, sender: 'bot' }]);
        speak(step2, () => {
          const t2 = setTimeout(() => {
            setMessages((prev) => [...prev, { id: 'intro-3', text: step3, sender: 'bot' }]);
            speak(step3, () => {
              if (sttSupported && !isMicMutedRef.current) {
                if (isTouchDevice) {
                  setTimeout(() => startListening(), 250);
                } else {
                  startListening();
                }
              }
            });
          }, 450);
          introTimersRef.current.push(t2);
        });
      }, 450);
      introTimersRef.current.push(t1);
    });
  };

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, transcript, isProcessing]);

  const returnToMainScreen = useCallback(() => {
    clearIntroTimers();
    stopSpeaking();
    stopListening();
    if (sessionIdRef.current) {
      resetChatSession(sessionIdRef.current);
    }
    sessionIdRef.current = rotateEphemeralSessionId();
    try {
      window.sessionStorage.clear();
      window.localStorage.clear();
    } catch {
      // Ignorar restricciones de almacenamiento
    }
    awaitingAnotherProcedureRef.current = false;
    pendingChainCommandRef.current = null;
    lastProcessedRef.current = '';
    setShowHitlModal(false);
    setShowCameraModal(false);
    setShowSUSModal(false);
    setPendingRpa(null);
    setTextInput('');
    setIsSpellingMode(false);
    setActiveProcedure('Trámite en Curso');
    setMessages([]);
    setIsInitialized(false);
  }, [clearIntroTimers, stopSpeaking, stopListening]);

  // En dispositivos móviles / PWA (especialmente iOS), purgar sesión y datos al salir o suspender la app
  useEffect(() => {
    if (!isTouchDevice) return;
    const handlePageHide = () => {
      shouldResetOnReturnRef.current = true;
      returnToMainScreen();
    };
    const handlePageShow = (e: PageTransitionEvent) => {
      if (e.persisted || shouldResetOnReturnRef.current) {
        shouldResetOnReturnRef.current = false;
        returnToMainScreen();
      }
    };
    const handleVisibilityChange = () => {
      if (document.visibilityState === 'hidden') {
        hiddenAtRef.current = Date.now();
        if (!showCameraModal && !showHitlModal) {
          shouldResetOnReturnRef.current = true;
          if (sessionIdRef.current) {
            resetChatSession(sessionIdRef.current);
          }
          try {
            window.sessionStorage.clear();
            window.localStorage.clear();
          } catch {
            // Ignorar
          }
          returnToMainScreen();
        }
      } else if (document.visibilityState === 'visible') {
        const elapsed = hiddenAtRef.current ? Date.now() - hiddenAtRef.current : 0;
        if (shouldResetOnReturnRef.current || elapsed > 30_000) {
          shouldResetOnReturnRef.current = false;
          returnToMainScreen();
        }
        hiddenAtRef.current = null;
      }
    };
    window.addEventListener('pagehide', handlePageHide);
    window.addEventListener('pageshow', handlePageShow);
    document.addEventListener('visibilitychange', handleVisibilityChange);
    return () => {
      window.removeEventListener('pagehide', handlePageHide);
      window.removeEventListener('pageshow', handlePageShow);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    };
  }, [isTouchDevice, showCameraModal, showHitlModal, returnToMainScreen]);

  const askForAnotherProcedure = useCallback((prefixText = '') => {
    awaitingAnotherProcedureRef.current = true;
    const question = `${prefixText}¿Necesitas realizar algún otro trámite? (CURP, Acta de Nacimiento, Semanas Cotizadas del IMSS, Número de Seguridad Social o Pasaporte). Indícame si deseas continuar con otro o no.`;
    setMessages((prev) => [...prev, { id: `another-${Date.now()}`, text: question, sender: 'bot' }]);
    speak(question, () => {
      lastProcessedRef.current = '';
      if (sttSupported && !isMicMutedRef.current) startListening();
    });
  }, [speak, sttSupported, startListening]);

  const procesarPeticionBackend = useCallback(async (texto: string) => {
    if (!texto.trim()) return;
    
    if (!sessionIdRef.current) {
      sessionIdRef.current = getEphemeralSessionId();
    }

    clearIntroTimers();
    stopSpeaking();

    if (awaitingAnotherProcedureRef.current) {
      const low = texto.toLowerCase().trim();
      const plain = low.replace(/[.,!¡?¿\s]+/g, ' ').trim();
      const isNo = /^(?:no|no gracias|por el momento no|es todo|ninguno|ninguna|ya no|nada mas|nada más|terminar|salir|ya es todo)$/.test(plain);
      const isJustYes = /^(?:si|sí|claro|por supuesto|adelante|si por favor|sí por favor|otro|quiero otro)$/.test(plain);

      if (isNo) {
        returnToMainScreen();
        speak('Con gusto, estoy aquí cuando lo necesites.');
        return;
      }

      awaitingAnotherProcedureRef.current = false;
      if (sessionIdRef.current) {
        resetChatSession(sessionIdRef.current);
      }
      sessionIdRef.current = getEphemeralSessionId();

      if (isJustYes) {
        setMessages((prev) => [...prev, { id: Date.now().toString(), text: texto, sender: 'user' }]);
        const promptNext = 'Con gusto. Hoy puedo ayudarte con: CURP, Acta de Nacimiento, Semanas Cotizadas del IMSS, Número de Seguridad Social (NSS) y Pasaporte. ¿Con cuál te gustaría continuar?';
        setMessages((prev) => [...prev, { id: `next-${Date.now()}`, text: promptNext, sender: 'bot' }]);
        speak(promptNext, () => {
          lastProcessedRef.current = '';
          if (sttSupported && !isMicMutedRef.current) startListening();
        });
        return;
      }
    }
    
    lastProcessedRef.current = texto;
    setIsProcessing(true);
    setMessages(prev => [...prev, { id: Date.now().toString(), text: texto, sender: 'user' }]);

    try {
      const response = await sendChatMessage({
        message: texto,
        session_id: sessionIdRef.current,
      });

      if (response.detected_intent) {
        setActiveProcedure(`Trámite: ${response.detected_intent.toUpperCase()}`);
      }
      if (response.post_rpa_command) {
        pendingChainCommandRef.current = response.post_rpa_command;
      }
      
      if (response.action === "open_camera" && ENABLE_EXPERIMENTAL_OCR) {
        setCameraMode(response.detected_intent === 'semanas_imss' ? 'semanas_imss' : 'curp');
        setMessages(prev => [...prev, { id: Date.now().toString(), text: response.reply, sender: 'bot' }]);
        setShowCameraModal(true);
        speak(response.reply);
      } else if (
        response.action === "execute_rpa" ||
        response.reply.includes("CAPTCHA") ||
        response.reply.includes("intervención") ||
        response.reply.includes("Estamos conectando con el portal oficial de gob.mx")
      ) {
        setMessages(prev => [...prev, { id: Date.now().toString(), text: response.reply, sender: 'bot' }]);
        if (response.rpa_endpoint && response.rpa_payload) {
          setPendingRpa({
            endpoint: response.rpa_endpoint,
            payload: response.rpa_payload,
          });
        }
        setShowHitlModal(true);
        const hasPreGuideFlow = Boolean(response.rpa_endpoint && /^\/rpa\/(?:curp|acta$|llave-mx\/iniciar$|nss$|imss$)/i.test(response.rpa_endpoint));
        if (!hasPreGuideFlow) {
          speak("Conectando con el portal oficial. Cuando se abra la ventana, primero haz clic en la casilla del captcha 'No soy un robot' y después presiona el botón Buscar.");
        }

        const elapsedSeconds = Math.max(0.1, (Date.now() - taskStartRef.current) / 1000);
        sendTelemetryMetrics({
          session_id: sessionIdRef.current,
          procedure_type: response.detected_intent || "curp",
          task_time_seconds: Math.round(elapsedSeconds * 100) / 100,
          error_count: errorCountRef.current,
          llm_latency_ms: Math.round((response.latency_seconds ?? 0.2) * 1000),
          success: 1,
        }).catch(() => {});
      } else {
        const followUp = response.follow_up_reply?.trim();
        const combinedForSpelling = `${response.reply} ${followUp || ''}`;
        const expectsSpelling = /\b(?:deletrea(?:r|rla|ndo)?|18\s+caracteres|clave\s+curp|car[aá]cter\s+por\s+car[aá]cter)\b/i.test(combinedForSpelling);
        setIsSpellingMode(expectsSpelling);
        setMessages(prev => [...prev, { id: Date.now().toString(), text: response.reply, sender: 'bot' }]);
        speak(response.reply, () => {
          if (followUp) {
            const tFollow = setTimeout(() => {
              setMessages(prev => [...prev, { id: `followup-${Date.now()}`, text: followUp, sender: 'bot' }]);
              speak(followUp, () => {
                lastProcessedRef.current = '';
                if (sttSupported && !isMicMutedRef.current) {
                  if (isTouchDevice) {
                    setTimeout(() => startListening(), 250);
                  } else {
                    startListening();
                  }
                }
              });
            }, 400);
            introTimersRef.current.push(tFollow);
          } else {
            lastProcessedRef.current = '';
            if (sttSupported && !isMicMutedRef.current) {
              if (isTouchDevice) {
                setTimeout(() => startListening(), 250);
              } else {
                startListening();
              }
            }
          }
        });
      }
    } catch {
      errorCountRef.current += 1;
      const errorMsg = "Tuve un problema de conexión con el servidor. Asegúrate de tener activo el backend con FastAPI.";
      setMessages(prev => [...prev, { id: Date.now().toString(), text: errorMsg, sender: 'bot' }]);
      speak(errorMsg, () => {
        if (sttSupported && !isMicMutedRef.current) startListening();
      });
    } finally {
      setIsProcessing(false);
    }
  }, [clearIntroTimers, returnToMainScreen, stopSpeaking, speak, sttSupported, startListening, isTouchDevice]);

  const handleSUSSubmit = async (scores: number[]) => {
    if (!sessionIdRef.current) {
      sessionIdRef.current = getEphemeralSessionId();
    }
    await submitSUSSurvey(sessionIdRef.current, scores);
    setShowSUSModal(false);
    if (pendingChainCommandRef.current) {
      const chainCmd = pendingChainCommandRef.current;
      pendingChainCommandRef.current = null;
      void procesarPeticionBackend(chainCmd);
      return;
    }
    askForAnotherProcedure('¡Gracias por tu evaluación! ');
  };

  useEffect(() => {
    if (isListening) {
      wasListeningRef.current = true;
    }
    const iosEndedWithTranscript =
      isTouchDevice && !isListening && wasListeningRef.current && transcript.trim().length > 0 && !isMicMutedRef.current;

    if ((isListening && transcript) || iosEndedWithTranscript) {
      if (silenceTimerRef.current) clearTimeout(silenceTimerRef.current);
      const lastBotMsg =
        messages.length > 0 && messages[messages.length - 1].sender === 'bot'
          ? messages[messages.length - 1].text
          : '';
      const rawText = pickBestVoiceAlternative(alternatives, transcript, lastBotMsg, isSpellingMode).trim();
      const hasSendTrigger = /\b(listo|enviar|terminé|termine)\s*$/i.test(rawText);
      const isShortConfirm =
        !isSpellingMode &&
        /^(?:s[ií]|no|correct[oa]|incorrect[oa]|es correct[oa]|no es correct[oa]|confirmar|continuar|adelante|est[aá] bien|est[aá] mal|corregir|ya tengo|ya cuento con una)[.,!¡?¿\s]*$/i.test(rawText);
      const expectsCurpNow = /18\s+caracteres|clave\s+curp/i.test(lastBotMsg);
      const compactCurpSoFar = rawText.replace(/[^a-zA-Z0-9]/g, '').toUpperCase();
      const hasFullCurpNow = expectsCurpNow && /[A-Z]{4}\d{6}[HMX][A-Z]{5}[A-Z0-9]\d/.test(compactCurpSoFar);
      const waitMs = iosEndedWithTranscript
        ? 120
        : hasSendTrigger
        ? 250
        : hasFullCurpNow
        ? 900
        : isShortConfirm
        ? 450
        : isSpellingMode
        ? 4800
        : 1400;

      silenceTimerRef.current = setTimeout(() => {
        wasListeningRef.current = false;
        const cleanedRaw = rawText.replace(/\b(listo|enviar|terminé|termine)\s*$/i, '').trim();
        const finalText = smartFormatVoiceTranscript(cleanedRaw, isSpellingMode);
        if (finalText.length > 0 && finalText !== lastProcessedRef.current && !isProcessing) {
          lastProcessedRef.current = finalText;
          stopListening();
          const base = textInput.trim();
          const combined = base ? (isSpellingMode ? `${base}${finalText}` : `${base} ${finalText}`) : finalText;
          if (base) setTextInput('');
          procesarPeticionBackend(combined);
        }
      }, waitMs);
    }
    return () => {
      if (silenceTimerRef.current) clearTimeout(silenceTimerRef.current);
    };
  }, [transcript, alternatives, messages, textInput, isListening, isProcessing, isSpellingMode, isTouchDevice, stopListening, procesarPeticionBackend]);

  const handleMicToggle = () => {
    if (isSpeaking) stopSpeaking();
    if (isListening) {
      stopListening(); 
    } else {
      if (isMicMutedRef.current) {
        isMicMutedRef.current = false;
        setIsMicMuted(false);
      }
      lastProcessedRef.current = ""; 
      startListening();
    }
  };

  const handleToggleMicMute = () => {
    if (isMicMutedRef.current) {
      isMicMutedRef.current = false;
      setIsMicMuted(false);
      if (sttSupported && !isProcessing && !isSpeaking) {
        lastProcessedRef.current = "";
        startListening();
      }
    } else {
      isMicMutedRef.current = true;
      setIsMicMuted(true);
      if (silenceTimerRef.current) clearTimeout(silenceTimerRef.current);
      stopListening();
    }
  };

  const handleTextSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (textInput.trim() && !isProcessing) {
      procesarPeticionBackend(textInput);
      setTextInput("");
    }
  };

  if (!isInitialized) {
    return (
      <button
        type="button"
        onClick={handleSystemStart}
        className="w-full flex flex-col items-center justify-center cursor-pointer py-6 px-4 bg-transparent border-0 appearance-none"
      >
        <div className={`p-8 md:p-12 rounded-[2.5rem] shadow-2xl flex flex-col items-center text-center max-w-xl border w-full
          ${isDarkMode ? 'bg-slate-800 border-slate-700' : 'bg-white border-slate-200'}`}>
          <div className="w-24 h-24 md:w-28 md:h-28 bg-gradient-to-br from-[#8A1538] to-[#5a0c24] rounded-[2rem] flex items-center justify-center shadow-lg shadow-[#8A1538]/40 mb-6 animate-[bounce_2s_infinite]">
            <svg className="w-14 h-14 text-white" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M19 11a7 7 0 01-7 7m0 0a7 7 0 01-7-7m7 7v4m0 0H8m4 0h4m-4-8a3 3 0 01-3-3V5a3 3 0 116 0v6a3 3 0 01-3 3z" />
            </svg>
          </div>
          <h2 className={`text-3xl md:text-4xl font-extrabold mb-3 tracking-tight ${isDarkMode ? 'text-white' : 'text-slate-900'}`}>GovAssist Core</h2>
          <p className={`text-lg md:text-xl font-medium mb-8 leading-relaxed ${isDarkMode ? 'text-slate-300' : 'text-slate-600'}`}>
            Asistente virtual de Trámites de Identidad y Seguridad Social.
          </p>
          <div className="w-full py-5 bg-[#003B5C] text-white rounded-2xl font-bold text-xl md:text-2xl shadow-xl shadow-[#003B5C]/30 hover:bg-[#002a42] transition-colors">
            {isTouchDevice ? 'Tocar la pantalla para Iniciar' : 'Hacer clic para Iniciar'}
          </div>
        </div>
      </button>
    );
  }

  return (
    <div className={`w-full flex flex-col gap-5 font-sans transition-colors duration-500 ${isDarkMode ? 'text-slate-100' : 'text-slate-900'} pb-4`}>
      
      <div className="w-full flex flex-wrap justify-between items-center gap-3 px-2 sm:px-0">
        <div className="flex flex-wrap gap-2 flex-1 min-w-0" role="group" aria-label="Accesos rápidos de trámites">
          {QUICK_PROCEDURES.map((proc) => (
            <button
              key={proc.label}
              type="button"
              disabled={isProcessing || isListening}
              onClick={() => procesarPeticionBackend(proc.prompt)}
              className={`px-3.5 py-2 rounded-xl font-bold text-sm md:text-base border transition-all focus:outline-none focus:ring-4 focus:ring-[#8A1538]/40 disabled:opacity-50
                ${isDarkMode
                  ? 'bg-slate-800 border-slate-700 text-slate-100 hover:bg-slate-700'
                  : 'bg-white border-slate-300 text-slate-800 hover:bg-slate-100 shadow-sm'}`}
            >
              {proc.label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-3 shrink-0">
          <button 
            onClick={toggleTheme}
            aria-label={isDarkMode ? "Cambiar a modo claro" : "Cambiar a modo oscuro"}
            className={`p-3 rounded-2xl shadow-md border hover:scale-105 transition-all focus:outline-none focus:ring-4 focus:ring-[#8A1538]/50 
              ${isDarkMode ? 'bg-[#171717] border-gray-700 text-yellow-400' : 'bg-white border-slate-200 text-slate-600'}`}
          >
            {isDarkMode ? (
              <svg className="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 3v1m0 16v1m9-9h-1M4 12H3m15.364 6.364l-.707-.707M6.343 6.343l-.707-.707m12.728 0l-.707.707M6.343 17.657l-.707.707M16 12a4 4 0 11-8 0 4 4 0 018 0z" /></svg>
            ) : (
              <svg className="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M20.354 15.354A9 9 0 018.646 3.646 9.003 9.003 0 0012 21a9.003 9.003 0 008.354-5.646z" /></svg>
            )}
          </button>
        </div>
      </div>

      <div className="w-full flex flex-col lg:grid lg:grid-cols-12 gap-6 px-2 sm:px-0 items-stretch">
        
        <div className={`order-last lg:order-first lg:col-span-8 rounded-[2rem] shadow-xl border flex flex-col overflow-hidden transition-colors duration-500 h-[55vh] min-h-[380px] lg:h-[calc(100vh-270px)] lg:max-h-[680px]
          ${isDarkMode ? 'bg-slate-800 border-slate-700' : 'bg-white border-slate-200'}`}>
          
          <div className={`p-5 border-b flex justify-between items-center ${isDarkMode ? 'bg-slate-900/50 border-slate-700' : 'bg-slate-50 border-slate-200'}`}>
            <h2 className={`font-bold text-lg md:text-xl flex items-center gap-4 tracking-wide ${isDarkMode ? 'text-white' : 'text-slate-800'}`}>
              <span className="flex h-4 w-4 relative">
                <span className={`animate-ping absolute inline-flex h-full w-full rounded-full opacity-75 ${isProcessing ? 'bg-[#003B5C]' : isListening ? 'bg-red-500' : 'bg-[#8A1538]'}`}></span>
                <span className={`relative inline-flex rounded-full h-4 w-4 ${isProcessing ? 'bg-[#003B5C]' : isListening ? 'bg-red-500' : 'bg-[#8A1538]'}`}></span>
              </span>
              Transcurso del Trámite
            </h2>
          </div>
          
          <div className="flex-1 overflow-y-auto p-4 md:p-8 space-y-6" role="log" aria-live="polite">
            {messages.map((msg) => (
              <div key={msg.id} className={`flex ${msg.sender === 'user' ? 'justify-end' : 'justify-start'}`}>
                <div className={`max-w-[95%] md:max-w-[85%] p-5 md:p-6 rounded-[2rem] text-lg md:text-xl font-medium leading-relaxed shadow-sm transition-colors duration-300
                  ${msg.sender === 'user' 
                    ? 'bg-gradient-to-br from-[#003B5C] to-[#001f30] text-white rounded-br-none border border-[#003B5C]/50' 
                    : isDarkMode 
                      ? 'bg-slate-700 text-slate-100 border border-slate-600 rounded-bl-none' 
                      : 'bg-slate-100 text-slate-900 border border-slate-200 rounded-bl-none'}`}>
                  {msg.text}
                </div>
              </div>
            ))}
            
            {isListening && transcript && (
              <div className="flex justify-end opacity-95">
                <div className="max-w-[95%] md:max-w-[85%] p-5 md:p-6 rounded-[2rem] text-lg md:text-xl font-medium leading-relaxed bg-[#8A1538] text-white rounded-br-none italic shadow-md border border-[#5a0c24]">
                  {smartFormatVoiceTranscript(transcript, isSpellingMode)}
                  <span className="inline-block w-2.5 h-5 ml-2 align-middle bg-amber-400 animate-pulse rounded-full"></span>
                </div>
              </div>
            )}
            
            {isProcessing && (
              <div className="flex justify-start">
                <div className={`p-5 md:p-6 rounded-[2rem] text-lg md:text-xl font-medium border rounded-bl-none flex items-center gap-4 
                  ${isDarkMode ? 'bg-slate-700 border-slate-600 text-slate-300' : 'bg-slate-50 border-slate-200 text-slate-600'}`}>
                  <svg className="w-8 h-8 animate-spin text-[#8A1538] flex-shrink-0" fill="none" viewBox="0 0 24 24"><circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle><path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path></svg>
                  Procesando en gob.mx...
                </div>
              </div>
            )}
            <div ref={messagesEndRef} className="h-6" />
          </div>
        </div>

        <div className="order-first lg:order-last lg:col-span-4 flex flex-col gap-5 w-full">
          
          <div className={`w-full py-6 px-4 rounded-[2rem] shadow-xl border flex flex-col items-center justify-center gap-4 transition-colors duration-500 
            ${isDarkMode ? 'bg-slate-800 border-slate-700' : 'bg-white border-slate-200'}`}>
            
            <div className={`px-5 py-1.5 rounded-full text-xs md:text-sm font-black uppercase tracking-widest
              ${isListening 
                ? isDarkMode ? 'bg-red-900/50 text-red-300 border border-red-800' : 'bg-red-100 text-red-700 border border-red-200' 
                : isProcessing 
                  ? isDarkMode ? 'bg-blue-900/50 text-blue-300 border border-blue-800' : 'bg-blue-100 text-[#003B5C] border border-blue-200' 
                  : isDarkMode ? 'bg-slate-900 text-slate-400 border border-slate-700' : 'bg-slate-100 text-slate-600 border border-slate-200'}`}>
              {isListening ? "Escuchando..." : isProcessing ? "Trabajando" : "Asistente Activo"}
            </div>
            
            <div className={`relative w-32 h-32 md:w-36 md:h-36 transition-transform duration-700 ${isSpeaking ? 'scale-105' : 'scale-100'}`}>
              <div className={`absolute inset-0 rounded-full border-[6px] transition-all duration-300 z-0
                ${isListening ? 'border-red-500 scale-110 animate-ping opacity-40' : 
                  isProcessing ? 'border-[#003B5C] scale-105 animate-spin opacity-50' : 'border-transparent'}`}></div>
              
              <svg viewBox="0 0 200 200" className="w-full h-full drop-shadow-xl z-10 relative overflow-visible" xmlns="http://www.w3.org/2000/svg">
                <defs>
                  <clipPath id="avatar-clip"><circle cx="100" cy="100" r="95" /></clipPath>
                  <linearGradient id="bg-grad" x1="0" y1="0" x2="1" y2="1">
                    <stop offset="0%" stopColor={isDarkMode ? "#334155" : "#ffffff"} />
                    <stop offset="100%" stopColor={isDarkMode ? "#0f172a" : "#f1f5f9"} />
                  </linearGradient>
                </defs>
                <circle cx="100" cy="100" r="95" fill="url(#bg-grad)" stroke={isDarkMode ? "#475569" : "#e2e8f0"} strokeWidth="6"/>
                <g clipPath="url(#avatar-clip)">
                  <path d="M 130 220 C 130 140 140 100 100 65" fill="none" stroke="#8A1538" strokeWidth="36" strokeLinecap="round"/>
                  <circle cx="100" cy="65" r="28" fill="#8A1538"/>
                  <path d="M 120 45 Q 150 40 145 75" fill="none" stroke="#8A1538" strokeWidth="8" strokeLinecap="round"/>
                  <path d="M 80 55 L 10 65 L 80 70 Z" fill="#D4AF37" style={{ transformOrigin: '80px 65px', transform: isSpeaking ? 'rotate(-6deg)' : 'rotate(0deg)' }}/>
                  <path d="M 80 70 L 20 78 L 80 82 Z" fill="#D4AF37" style={{ transformOrigin: '80px 70px', transform: isSpeaking ? 'rotate(12deg)' : 'rotate(0deg)' }}/>
                  <circle cx="90" cy="58" r="7" fill="#FFFFFF"/>
                  <circle cx="88" cy="58" r="3.5" fill={isProcessing ? "#D4AF37" : "#000000"} className={isProcessing ? "animate-pulse" : ""}/>
                </g>
              </svg>
            </div>
          </div>

          <div className={`w-full rounded-[2rem] shadow-xl border p-6 flex flex-col items-center justify-center transition-all duration-500 
            ${isDarkMode ? 'bg-slate-800 border-slate-700' : 'bg-white border-slate-200'}`}>
            
            {sttSupported ? (
              <div className="flex flex-col items-center gap-4 mb-5 w-full">
                <div className="flex items-end justify-center gap-4 md:gap-5">
                  {/* Botón circular: Silenciar / Reactivar micrófono */}
                  <div className="flex flex-col items-center gap-1.5">
                    <button
                      type="button"
                      onClick={handleToggleMicMute}
                      aria-pressed={isMicMuted}
                      aria-label={isMicMuted ? 'Reactivar micrófono' : 'Silenciar micrófono'}
                      title={isMicMuted ? 'Reactivar micrófono' : 'Silenciar micrófono'}
                      className={`h-16 w-16 md:h-20 md:w-20 rounded-full flex items-center justify-center transition-all duration-300 shadow-xl focus:outline-none focus:ring-4
                        ${isMicMuted
                          ? 'bg-emerald-600 text-white hover:bg-emerald-700 hover:scale-105 focus:ring-emerald-400/50 border-4 border-emerald-200'
                          : 'bg-rose-600 text-white hover:bg-rose-700 hover:scale-105 focus:ring-rose-400/50 border-4 border-rose-200'}`}
                    >
                      {isMicMuted ? (
                        <svg className="w-8 h-8 md:w-9 md:h-9" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M19 11a7 7 0 01-7 7m0 0a7 7 0 01-7-7m7 7v4m0 0H8m4 0h4m-4-8a3 3 0 01-3-3V5a3 3 0 116 0v6a3 3 0 01-3 3z" />
                        </svg>
                      ) : (
                        <svg className="w-8 h-8 md:w-9 md:h-9" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M19 11a7 7 0 01-7 7m0 0a7 7 0 01-7-7m7 7v4m0 0H8m4 0h4M9 5a3 3 0 016 0v6a3 3 0 01-.53 1.71M9 9v2a3 3 0 004.76 2.43M3 3l18 18" />
                        </svg>
                      )}
                    </button>
                    <span className={`text-xs font-extrabold ${isDarkMode ? 'text-slate-200' : 'text-slate-700'}`}>
                      {isMicMuted ? 'Activar' : 'Silenciar'}
                    </span>
                  </div>

                  {/* Botón circular principal: Hablar / Escuchando */}
                  <div className="flex flex-col items-center gap-1.5">
                    <button
                      onClick={handleMicToggle}
                      disabled={isProcessing}
                      aria-label={isListening ? "Detener grabación" : "Hablar con el asistente"}
                      title={isListening ? "Detener grabación" : "Hablar con el asistente"}
                      className={`group relative h-24 w-24 md:h-28 md:w-28 rounded-full flex items-center justify-center transition-all duration-300 focus:outline-none focus:ring-8 shadow-2xl flex-shrink-0
                        ${isListening 
                          ? 'bg-red-600 text-white scale-110 shadow-red-600/50 focus:ring-red-500/50 animate-pulse border-4 border-red-300' 
                          : isProcessing 
                            ? isDarkMode ? 'bg-slate-700 text-slate-500 cursor-not-allowed border border-slate-600' : 'bg-slate-200 text-slate-400 cursor-not-allowed border border-slate-300'
                            : isMicMuted
                              ? 'bg-slate-500 text-white hover:bg-[#003B5C] hover:scale-105 focus:ring-[#003B5C]/50'
                              : 'bg-[#003B5C] text-white hover:bg-[#002a42] hover:scale-105 hover:shadow-[#003B5C]/50 focus:ring-[#003B5C]/50'}`}
                    >
                      <svg className="w-10 h-10 md:w-12 md:h-12 relative z-10" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M19 11a7 7 0 01-7 7m0 0a7 7 0 01-7-7m7 7v4m0 0H8m4 0h4m-4-8a3 3 0 01-3-3V5a3 3 0 116 0v6a3 3 0 01-3 3z" />
                      </svg>
                    </button>
                    <span className={`text-xs font-extrabold ${isDarkMode ? 'text-slate-200' : 'text-slate-700'}`}>
                      {isListening ? 'Escuchando' : isMicMuted ? 'Silenciado' : 'Hablar'}
                    </span>
                  </div>

                  {/* Botón circular: Modo Deletreo */}
                  <div className="flex flex-col items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => setIsSpellingMode((prev) => !prev)}
                      aria-pressed={isSpellingMode}
                      aria-label={isSpellingMode ? 'Desactivar modo deletreo' : 'Activar modo deletreo'}
                      title={isSpellingMode ? 'Modo deletreo activo' : 'Activar modo deletreo letra por letra'}
                      className={`h-16 w-16 md:h-20 md:w-20 rounded-full flex flex-col items-center justify-center transition-all duration-300 shadow-xl focus:outline-none focus:ring-4
                        ${isSpellingMode
                          ? 'bg-[#8A1538] text-white hover:bg-[#6d102c] hover:scale-105 focus:ring-[#8A1538]/50 border-4 border-[#f3c6d3]'
                          : isDarkMode
                            ? 'bg-slate-700 text-slate-100 hover:bg-slate-600 hover:scale-105 focus:ring-slate-500/50 border-4 border-slate-600'
                            : 'bg-[#003B5C]/90 text-white hover:bg-[#002a42] hover:scale-105 focus:ring-[#003B5C]/40 border-4 border-slate-200'}`}
                    >
                      <span className="text-base md:text-lg font-black tracking-tight leading-none">ABC</span>
                      <span className="text-[10px] font-bold opacity-90 mt-0.5">123</span>
                    </button>
                    <span className={`text-xs font-extrabold ${isDarkMode ? 'text-slate-200' : 'text-slate-700'}`}>
                      {isSpellingMode ? 'Deletreo ON' : 'Deletrear'}
                    </span>
                  </div>
                </div>
                {isListening && transcript.trim().length > 0 && (
                  <button
                    type="button"
                    onClick={() => {
                      if (silenceTimerRef.current) clearTimeout(silenceTimerRef.current);
                      const lastBotMsg =
                        messages.length > 0 && messages[messages.length - 1].sender === 'bot'
                          ? messages[messages.length - 1].text
                          : '';
                      const bestRaw = pickBestVoiceAlternative(alternatives, transcript, lastBotMsg, isSpellingMode).trim();
                      const cleanedRaw = bestRaw.replace(/\b(listo|enviar|terminé|termine)\s*$/i, '').trim();
                      const formatted = smartFormatVoiceTranscript(cleanedRaw, isSpellingMode);
                      if (formatted && !isProcessing) {
                        stopListening();
                        const base = textInput.trim();
                        const combined = base ? (isSpellingMode ? `${base}${formatted}` : `${base} ${formatted}`) : formatted;
                        if (base) setTextInput('');
                        procesarPeticionBackend(combined);
                      }
                    }}
                    className="px-5 py-2.5 rounded-xl text-sm font-bold bg-emerald-700 text-white hover:bg-emerald-800 shadow-md transition-all focus:outline-none focus:ring-4 focus:ring-emerald-500/40"
                  >
                    Enviar lo dictado ahora
                  </button>
                )}
                {isSpellingMode && (
                  <p className={`text-xs text-center max-w-xs ${isDarkMode ? 'text-slate-300' : 'text-slate-600'}`}>
                    Habla despacio. Para mayúsculas di primero la letra y luego <strong>&ldquo;mayúscula&rdquo;</strong> (ej. &ldquo;c mayúscula&rdquo;). Al terminar di <strong>&ldquo;listo&rdquo;</strong> o presiona <strong>Enviar lo dictado ahora</strong>.
                  </p>
                )}
                {messages.length > 0 &&
                  messages[messages.length - 1].sender === 'bot' &&
                  /(?:sí o no|¿es correct[oa]|¿son correct[oa]s|¿confirmas|¿ya cuentas|¿te gustaría|¿deseas|¿necesitas|ind[ií]came si)/i.test(messages[messages.length - 1].text) && (
                    <div className="flex gap-3 mt-1">
                      <button
                        type="button"
                        disabled={isProcessing}
                        onClick={() => {
                          if (isListening) stopListening();
                          procesarPeticionBackend('Sí, es correcto');
                        }}
                        className="px-5 py-2.5 rounded-xl text-sm font-bold bg-emerald-700 text-white hover:bg-emerald-800 shadow-md transition-all disabled:opacity-50"
                      >
                        Sí, es correcto
                      </button>
                      <button
                        type="button"
                        disabled={isProcessing}
                        onClick={() => {
                          if (isListening) stopListening();
                          procesarPeticionBackend('No, corregir');
                        }}
                        className="px-5 py-2.5 rounded-xl text-sm font-bold bg-rose-700 text-white hover:bg-rose-800 shadow-md transition-all disabled:opacity-50"
                      >
                        No, corregir
                      </button>
                    </div>
                  )}
              </div>
            ) : (
              <p className={`font-bold text-center text-sm p-4 mb-6 rounded-xl ${isDarkMode ? 'bg-red-900/40 text-red-300 border border-red-800' : 'bg-red-50 text-red-600 border border-red-200'}`}>Micrófono no compatible.</p>
            )}

            <form onSubmit={handleTextSubmit} className="w-full flex flex-col sm:flex-row gap-3">
              <input 
                type="text" 
                value={textInput}
                onChange={(e) => setTextInput(e.target.value)}
                placeholder="O escribe tu trámite..." 
                disabled={isProcessing || isListening}
                className={`flex-1 p-4 rounded-2xl text-base md:text-lg font-medium border focus:outline-none focus:ring-2 transition-all w-full
                  ${isDarkMode 
                    ? 'bg-slate-900 border-slate-700 text-white placeholder-slate-500 focus:ring-[#8A1538]/50 focus:border-[#8A1538]' 
                    : 'bg-slate-50 border-slate-300 text-slate-900 placeholder-slate-500 focus:ring-[#8A1538]/50 focus:border-[#8A1538]'}`}
              />
              <button 
                type="submit" 
                disabled={!textInput.trim() || isProcessing || isListening}
                className={`px-6 py-4 rounded-2xl font-bold text-base md:text-lg transition-all focus:outline-none focus:ring-4 w-full sm:w-auto
                  ${!textInput.trim() || isProcessing || isListening
                    ? isDarkMode ? 'bg-slate-900 text-slate-600 border border-slate-700' : 'bg-slate-100 text-slate-400 border border-slate-200'
                    : 'bg-[#8A1538] text-white hover:bg-[#5a0c24] hover:scale-105 shadow-lg focus:ring-[#8A1538]/50'}`}
              >
                Enviar
              </button>
            </form>
          </div>
        </div>
      </div>

      <ProcedureModal
        isOpen={showHitlModal}
        onClose={() => {
          setShowHitlModal(false);
          setPendingRpa(null);
        }}
        onProcedureCompleted={() => {
          setShowSUSModal(true);
          speak("Tu trámite ha finalizado. Por favor, responde esta breve evaluación de usabilidad.");
        }}
        onProcedureError={(errorMessage) => {
          errorCountRef.current += 1;
          setMessages((prev) => [
            ...prev,
            {
              id: `rpa-err-${Date.now()}`,
              text: `No se pudo completar el trámite: ${errorMessage}`,
              sender: 'bot',
            },
          ]);
        }}
        onLlaveCreated={() => {
          setShowHitlModal(false);
          setPendingRpa(null);
          procesarPeticionBackend('Necesito tramitar mi Acta de Nacimiento');
        }}
        procedureTitle={activeProcedure}
        rpaEndpoint={pendingRpa?.endpoint ?? null}
        rpaPayload={pendingRpa?.payload ?? null}
      />

      {showSUSModal && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Cuestionario de Usabilidad SUS"
          className="fixed inset-0 z-[100] flex items-start sm:items-center justify-center bg-black/80 backdrop-blur-md p-4 overflow-y-auto overscroll-contain"
        >
          <FeedbackSUS
            onSubmit={handleSUSSubmit}
            onCancel={() => {
              setShowSUSModal(false);
              if (pendingChainCommandRef.current) {
                const chainCmd = pendingChainCommandRef.current;
                pendingChainCommandRef.current = null;
                void procesarPeticionBackend(chainCmd);
                return;
              }
              askForAnotherProcedure();
            }}
          />
        </div>
      )}

      {ENABLE_EXPERIMENTAL_OCR && (
        <ExperimentalCameraOCR
          isOpen={showCameraModal}
          mode={cameraMode}
          onClose={() => setShowCameraModal(false)}
          onDataExtracted={(summaryText) => {
            procesarPeticionBackend(summaryText);
          }}
        />
      )}
    </div>
  );
}
