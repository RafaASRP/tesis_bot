'use client';

import React, { useState, useEffect, useRef } from 'react';
import { executeRPAProcedure, getApiBaseUrl, getDownloadUrl, RPAResponse } from '../lib/api';
import { useSpeechSynthesis } from '../hooks/useSpeechSynthesis';
import { useSpeechRecognition } from '../hooks/useSpeechRecognition';

export type ModalState = 'pre_guide' | 'connecting' | 'error' | 'success' | 'mobile_browser';

const isNegativeReply = (low: string): boolean =>
  /\b(no|mal|incorrecto|incorrecta|incorrectos|incorrectas|error|equivocado|equivocada|corregir|cambiar|modificar|negativo|no\s+est[aá]n?\s+bien|no\s+(?:es|son)\s+correct[oa]s?|est[aá]n?\s+mal|tiene(?:n)?\s+(?:un\s+)?error|hay\s+(?:un\s+)?error)\b/i.test(
    low
  );

const isPositiveReply = (low: string): boolean =>
  !isNegativeReply(low) &&
  /\b(s[ií]|sip|claro|correcto|correcta|correctos|correctas|es\s+correct[oa]|son\s+correct[oa]s|confirmar|confirmo|continuar|adelante|est[aá]n?\s+bien|todo\s+(?:est[aá]\s+)?bien|as[ií]\s+est[aá]\s+bien|todo\s+correcto|de\s+acuerdo|perfecto|acepto|aceptar|pagar|generar|comprobante|exacto|proceder|ok|listo|reintentar|intentar|iniciar|entendido|abrir|as[ií]\s+es|afirmativo|por\s+supuesto)\b/i.test(
    low
  );

interface ProcedureModalProps {
  isOpen: boolean;
  onClose: () => void;
  onProcedureCompleted?: () => void;
  onProcedureError?: (errorMessage: string) => void;
  onLlaveCreated?: () => void;
  procedureTitle?: string;
  rpaEndpoint?: string | null;
  rpaPayload?: Record<string, unknown> | null;
}

export const ProcedureModal: React.FC<ProcedureModalProps> = ({
  isOpen,
  onClose,
  onProcedureCompleted,
  onProcedureError,
  onLlaveCreated,
  procedureTitle = 'Consulta Oficial de CURP',
  rpaEndpoint = null,
  rpaPayload = null,
}) => {
  const [currentState, setCurrentState] = useState<ModalState>('connecting');
  const [rpaResult, setRpaResult] = useState<RPAResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState<string>('');
  const [runTrigger, setRunTrigger] = useState(0);
  const [guideConfirmed, setGuideConfirmed] = useState(false);
  const [privacyGuideShown, setPrivacyGuideShown] = useState(false);
  const [rfcCaptchaGuideShown, setRfcCaptchaGuideShown] = useState(false);
  const [llaveCurpGuideShown, setLlaveCurpGuideShown] = useState(false);
  const [llaveFinalGuideShown, setLlaveFinalGuideShown] = useState(false);
  const [guideMode, setGuideMode] = useState<'curp' | 'acta_login' | 'acta_privacy' | 'acta_rfc_captcha' | 'acta_payment_captcha' | 'llave_curp_captcha' | 'llave_final_captcha' | 'nss_captcha' | 'imss_captcha' | 'imss_constancia_captcha' | null>(null);
  const [guideCountdown, setGuideCountdown] = useState<number | null>(null);
  const [nssGuideStep, setNssGuideStep] = useState<1 | 2 | 3>(1);
  const [needsImssToken, setNeedsImssToken] = useState(false);
  const [imssTokenInput, setImssTokenInput] = useState('');
  const [imssCodeConfirmStep, setImssCodeConfirmStep] = useState(false);
  const [isSubmittingImssToken, setIsSubmittingImssToken] = useState(false);
  const [needsImssReportType, setNeedsImssReportType] = useState(false);
  const [selectedImssReportType, setSelectedImssReportType] = useState<'simple' | 'detallado'>('simple');
  const [remoteViewImage, setRemoteViewImage] = useState<string | null>(null);
  const [remoteViewDims, setRemoteViewDims] = useState<{ width: number; height: number }>({ width: 1280, height: 800 });
  const [remoteTextInput, setRemoteTextInput] = useState('');
  const remoteTouchStartRef = useRef<{ x: number; y: number } | null>(null);
  const remoteWheelTimerRef = useRef<number>(0);
  const remoteWheelAccumRef = useRef<number>(0);
  const remoteContainerRef = useRef<HTMLDivElement | null>(null);
  const [copiedField, setCopiedField] = useState<string | null>(null);
  const [llaveCurpInput, setLlaveCurpInput] = useState('');
  const [llaveCurpConfirmStep, setLlaveCurpConfirmStep] = useState(false);
  const [llaveDomStep, setLlaveDomStep] = useState<'pais' | 'cp' | 'calle' | 'ext' | 'int' | 'confirm'>('pais');
  const [editingDomField, setEditingDomField] = useState<'pais' | 'cp' | 'calle' | 'ext' | 'int' | null>(null);
  const [llavePais, setLlavePais] = useState('México');
  const [llaveCp, setLlaveCp] = useState('');
  const [llaveCalle, setLlaveCalle] = useState('');
  const [llaveNumExt, setLlaveNumExt] = useState('');
  const [llaveNumInt, setLlaveNumInt] = useState('');
  const [llaveContactoStep, setLlaveContactoStep] = useState<'telefono' | 'correo' | 'confirm'>('telefono');
  const [editingContactoField, setEditingContactoField] = useState<'telefono' | 'correo' | null>(null);
  const [llaveTel, setLlaveTel] = useState('');
  const [llaveCorreo, setLlaveCorreo] = useState('');
  const [llavePassInput, setLlavePassInput] = useState('');
  const [llavePassConfirmStep, setLlavePassConfirmStep] = useState(false);
  const [actaMetodoPago, setActaMetodoPago] = useState<'ventanilla' | 'en_linea'>('ventanilla');
  const [actaPoblacion, setActaPoblacion] = useState('');
  const [actaRfc, setActaRfc] = useState('');
  const [cardNumber, setCardNumber] = useState('');
  const [cardMonth, setCardMonth] = useState('');
  const [cardYear, setCardYear] = useState('');
  const [cardCvv, setCardCvv] = useState('');
  const [cardHolder, setCardHolder] = useState('');
  const [actaDatosConfirmados, setActaDatosConfirmados] = useState(false);
  const [actaPayStep, setActaPayStep] = useState<'metodo' | 'poblacion' | 'rfc' | 'ready'>('metodo');
  const [editingPayField, setEditingPayField] = useState<'metodo' | 'poblacion' | 'rfc' | null>(null);
  const [activeActaField, setActiveActaField] = useState<string | null>(null);
  const [showCorreccionInfo, setShowCorreccionInfo] = useState(false);
  const [voiceTargetField, setVoiceTargetField] = useState<'confirm' | 'poblacion' | 'rfc' | null>(null);
  const [isMicMuted, setIsMicMuted] = useState(false);
  const isMicMutedRef = useRef(false);

  const { speak, stop: stopSpeaking, supported: ttsSupported } = useSpeechSynthesis();
  const { startListening, stopListening, isListening, transcript, alternatives, supported: sttSupported } = useSpeechRecognition();
  const lastSpokenKeyRef = useRef<string>('');
  const actaRowRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const actaSpeechSeqRef = useRef<number>(0);
  const voiceStepTimerRef = useRef<NodeJS.Timeout | null>(null);
  const ignoredTranscriptRef = useRef<string>('');
  const voiceBaseTextRef = useRef<string>('');

  const isCurpGuide = Boolean(rpaEndpoint && /^\/rpa\/curp(?:\/datos|\/clave)?$/i.test(rpaEndpoint));
  const isActaGuide = Boolean(rpaEndpoint && /^\/rpa\/(?:acta|llave-mx\/iniciar)$/i.test(rpaEndpoint));
  const isNssGuide = Boolean(rpaEndpoint && /^\/rpa\/nss$/i.test(rpaEndpoint));
  const isImssGuide = Boolean(rpaEndpoint && /^\/rpa\/imss$/i.test(rpaEndpoint));
  const hasPreGuide = isCurpGuide || isActaGuide || isNssGuide || isImssGuide;

  const getRepeatGuideText = (mode: typeof guideMode): string => {
    switch (mode) {
      case 'llave_final_captcha':
        return 'Sin prisa. Observa la imagen de No soy un robot: tu contraseña ya fue ingresada; haz clic dentro del cuadrito blanco, si salen imágenes lee la indicación de arriba y presiona Verificar, y GovAssist presionará Crear cuenta en automático. Cuando estés listo, di continuar o presiona Entendido, abrir página ahora.';
      case 'llave_curp_captcha':
        return 'Sin prisa. Observa la imagen de No soy un robot: tu CURP ya está llena y aceptamos los términos; haz clic dentro del cuadrito blanco, resuelve las imágenes si aparecen y GovAssist presionará Validar CURP en automático. Cuando estés listo, di continuar o presiona Entendido, abrir página ahora.';
      case 'acta_rfc_captcha':
        return 'Sin prisa. Observa la imagen de No soy un robot: haz clic dentro del cuadrito blanco, si aparecen imágenes lee la indicación de arriba, selecciona únicamente las que te pida y presiona Verificar; al detectarlo, GovAssist descargará tu documento automáticamente. Cuando estés listo, di continuar o presiona Entendido, abrir página ahora.';
      case 'acta_payment_captcha':
        return 'Sin prisa. Observa la imagen de Soy humano: haz clic dentro del cuadrito blanco a la izquierda, si aparecen imágenes lee la indicación de arriba, selecciona las que te pida y presiona Verificar; al finalizar, GovAssist descargará tu comprobante en automático. Cuando estés listo, di continuar o presiona Entendido, abrir página ahora.';
      case 'acta_privacy':
        return 'Sin prisa. Observa las dos imágenes en pantalla: primero haz clic en el cuadrito blanco de No soy un robot, resuelve las imágenes si aparecen y presiona Verificar; después presiona el botón guinda que dice Siguiente para ver tus datos. Cuando estés listo, di continuar o presiona Entendido, abrir página ahora.';
      case 'imss_constancia_captcha':
        return 'Sin prisa. Observa las dos imágenes en pantalla: escribe el código de verificación de la imagen amarilla en la casilla blanca y presiona el botón Enviar constancia. Cuando estés listo, di continuar o presiona Entendido, abrir página ahora.';
      case 'imss_captcha':
        return 'Sin prisa. Observa las dos imágenes en pantalla: primero escribe en el espacio en blanco exactamente el texto que se muestra en la imagen del captcha, y después haz clic en el botón Continuar. Cuando estés listo, di continuar o presiona Entendido, abrir página ahora.';
      case 'nss_captcha':
        return 'Sin prisa. Observa las dos imágenes en pantalla: primero haz clic en la casilla blanca que dice Captura, escribe las letras y números de la imagen que ves a la izquierda, y después presiona el botón Continuar. Cuando estés listo, di continuar o presiona Entendido, abrir página ahora.';
      case 'acta_login':
        return 'Sin prisa. Observa la imagen de Soy humano: haz clic dentro del cuadrito blanco a la izquierda; si aparecen imágenes, lee la indicación de arriba, selecciona únicamente las que te pida y presiona Verificar. Cuando estés listo, di continuar o presiona Entendido, abrir página ahora.';
      default:
        return 'Sin prisa. Observa los tres pasos en pantalla: primero el ícono de las flechas azules de verificación, después el botón guinda con la lupa que dice Buscar, y si aparece el recuadro rojo de Captcha inválido, vuelve a presionar Buscar una vez más. Cuando estés listo, di continuar o presiona Entendido, abrir página ahora.';
    }
  };

  const handleStartProcedureNow = () => {
    setGuideCountdown(null);
    stopSpeaking();
    stopListening();
    if (guideMode === 'acta_privacy') {
      setGuideMode(null);
      executeActaPrivacy();
      return;
    }
    if (guideMode === 'acta_rfc_captcha') {
      setGuideMode(null);
      executeConfirmActaAndPay();
      return;
    }
    if (guideMode === 'acta_payment_captcha') {
      setGuideMode(null);
      executeFinalConfirmPago();
      return;
    }
    if (guideMode === 'llave_curp_captcha') {
      setGuideMode(null);
      executeLlaveCurpSubmit();
      return;
    }
    if (guideMode === 'llave_final_captcha') {
      setGuideMode(null);
      executeLlavePasswordSubmit();
      return;
    }
    if (guideMode === 'imss_constancia_captcha') {
      setGuideMode(null);
      void executeImssReporte(selectedImssReportType);
      return;
    }
    setGuideMode(null);
    setGuideConfirmed(true);
  };

  // Al abrir el modal, muestra la guía visual para CURP/Acta antes de lanzar el navegador o ejecuta el endpoint RPA
  useEffect(() => {
    if (!isOpen) {
      setCurrentState('connecting');
      setRpaResult(null);
      setErrorMsg('');
      setGuideConfirmed(false);
      setPrivacyGuideShown(false);
      setRfcCaptchaGuideShown(false);
      setLlaveCurpGuideShown(false);
      setLlaveFinalGuideShown(false);
      setGuideMode(null);
      setGuideCountdown(null);
      setNssGuideStep(1);
      setLlaveCurpInput('');
      setLlaveCurpConfirmStep(false);
      setLlaveDomStep('pais');
      setEditingDomField(null);
      setLlavePais('México');
      setLlaveCp('');
      setLlaveCalle('');
      setLlaveNumExt('');
      setLlaveNumInt('');
      setLlaveContactoStep('telefono');
      setEditingContactoField(null);
      setLlaveTel('');
      setLlaveCorreo('');
      setLlavePassInput('');
      setLlavePassConfirmStep(false);
      setActaPoblacion('');
      setActaRfc('');
      setCardNumber('');
      setCardMonth('');
      setCardYear('');
      setCardCvv('');
      setCardHolder('');
      setActaDatosConfirmados(false);
      setActaPayStep('metodo');
      setEditingPayField(null);
      setActiveActaField(null);
      ignoredTranscriptRef.current = '';
      actaSpeechSeqRef.current += 1;
      if (voiceStepTimerRef.current) clearTimeout(voiceStepTimerRef.current);
      setShowCorreccionInfo(false);
      setNeedsImssToken(false);
      setImssTokenInput('');
      setImssCodeConfirmStep(false);
      setIsSubmittingImssToken(false);
      setNeedsImssReportType(false);
      setSelectedImssReportType('simple');
      setCopiedField(null);
      setRemoteViewImage(null);
      setRemoteTextInput('');
      return;
    }

    if (hasPreGuide && !guideConfirmed) {
      setGuideMode(isImssGuide ? 'imss_captcha' : isNssGuide ? 'nss_captcha' : isActaGuide ? 'acta_login' : 'curp');
      setCurrentState('pre_guide');
      return;
    }

    let cancelled = false;
    setCurrentState('connecting');

    if (rpaEndpoint && rpaPayload) {
      executeRPAProcedure(rpaEndpoint, rpaPayload)
        .then((res) => {
          if (cancelled) return;
          setRpaResult(res);
          if (!res.success) {
            const msg = res.message || 'No fue posible completar el trámite.';
            setErrorMsg(msg);
            setCurrentState('error');
            onProcedureError?.(msg);
          } else {
            setNeedsImssToken(Boolean(res.data?.requires_token));
            setCurrentState('success');
          }
        })
        .catch((err) => {
          if (cancelled) return;
          const msg = err instanceof Error ? err.message : 'Error de conexión con el servidor RPA.';
          setErrorMsg(msg);
          setCurrentState('error');
          onProcedureError?.(msg);
        });
    } else {
      const timer = setTimeout(() => {
        if (!cancelled) setCurrentState('success');
      }, 1000);
      return () => {
        cancelled = true;
        clearTimeout(timer);
      };
    }

    return () => {
      cancelled = true;
    };
  }, [isOpen, rpaEndpoint, rpaPayload, runTrigger, hasPreGuide, guideConfirmed]);

  // Cuenta regresiva después de explicar la guía visual previa para dar tiempo suficiente
  useEffect(() => {
    if (!isOpen || currentState !== 'pre_guide' || guideCountdown === null) return;
    if (guideCountdown <= 0) {
      handleStartProcedureNow();
      return;
    }
    const timer = setTimeout(() => {
      setGuideCountdown((prev) => (prev !== null ? prev - 1 : null));
    }, 1000);
    return () => clearTimeout(timer);
  }, [isOpen, currentState, guideCountdown]);

  const isProductionWeb = (): boolean => {
    if (typeof window === 'undefined') return false;
    const host = window.location.hostname;
    return host !== 'localhost' && host !== '127.0.0.1' && host !== '::1';
  };

  useEffect(() => {
    if (!isOpen || currentState !== 'connecting' || !isProductionWeb()) {
      setRemoteViewImage(null);
      return;
    }
    let stopped = false;
    const sid = (rpaPayload?.session_id as string) || 'default_session';
    const mobileFlag = isMobileDevice() ? 1 : 0;
    const pollView = async () => {
      if (stopped) return;
      try {
        const res = await fetch(`${getApiBaseUrl()}/rpa/remote/view?session_id=${encodeURIComponent(sid)}&mobile=${mobileFlag}`);
        if (!res.ok) return;
        const data = await res.json();
        if (!stopped) {
          if (data?.active && data?.image) {
            setRemoteViewImage(String(data.image));
            if (data.width && data.height) {
              setRemoteViewDims({ width: Number(data.width), height: Number(data.height) });
            }
          } else {
            setRemoteViewImage(null);
          }
        }
      } catch {
        // Ignorar errores transitorios de polling
      }
    };
    void pollView();
    const interval = setInterval(() => {
      void pollView();
    }, 800);
    return () => {
      stopped = true;
      clearInterval(interval);
    };
  }, [isOpen, currentState, rpaPayload]);

  const fetchRemoteViewOnce = async () => {
    const sid = (rpaPayload?.session_id as string) || 'default_session';
    const mobileFlag = isMobileDevice() ? 1 : 0;
    try {
      const res = await fetch(`${getApiBaseUrl()}/rpa/remote/view?session_id=${encodeURIComponent(sid)}&mobile=${mobileFlag}`);
      if (!res.ok) return;
      const data = await res.json();
      if (data?.active && data?.image) {
        setRemoteViewImage(String(data.image));
        if (data.width && data.height) {
          setRemoteViewDims({ width: Number(data.width), height: Number(data.height) });
        }
      } else {
        setRemoteViewImage(null);
      }
    } catch {
      // Ignorar errores transitorios de polling
    }
  };

  const sendRemoteClickAt = async (clientX: number, clientY: number, rect: DOMRect) => {
    if (!rect.width || !rect.height) return;
    const x = ((clientX - rect.left) / rect.width) * remoteViewDims.width;
    const y = ((clientY - rect.top) / rect.height) * remoteViewDims.height;
    const sid = (rpaPayload?.session_id as string) || 'default_session';
    try {
      await fetch(`${getApiBaseUrl()}/rpa/remote/click`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: sid, x, y }),
      });
      await fetchRemoteViewOnce();
    } catch {
      // Ignorar
    }
  };

  const handleRemoteImageClick = async (e: React.MouseEvent<HTMLImageElement>) => {
    await sendRemoteClickAt(e.clientX, e.clientY, e.currentTarget.getBoundingClientRect());
  };

  const handleRemoteTouchStart = (e: React.TouchEvent<HTMLImageElement>) => {
    if (e.touches.length === 1) {
      remoteTouchStartRef.current = { x: e.touches[0].clientX, y: e.touches[0].clientY };
    }
  };

  const handleRemoteTouchEnd = (e: React.TouchEvent<HTMLImageElement>) => {
    const start = remoteTouchStartRef.current;
    remoteTouchStartRef.current = null;
    if (!start || e.changedTouches.length === 0) return;
    const touch = e.changedTouches[0];
    const dx = touch.clientX - start.x;
    const dy = touch.clientY - start.y;
    if (Math.abs(dy) > 18 && Math.abs(dy) >= Math.abs(dx)) {
      e.preventDefault();
      void handleRemoteScroll(-dy * 1.6);
    }
  };

  const handleRemoteSendText = async () => {
    if (!remoteTextInput) return;
    const sid = (rpaPayload?.session_id as string) || 'default_session';
    const textToSend = remoteTextInput;
    setRemoteTextInput('');
    try {
      await fetch(`${getApiBaseUrl()}/rpa/remote/type`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: sid, text: textToSend, press_enter: false }),
      });
      await fetchRemoteViewOnce();
    } catch {
      // Ignorar
    }
  };

  const handleRemoteKey = async (key: string) => {
    const sid = (rpaPayload?.session_id as string) || 'default_session';
    try {
      await fetch(`${getApiBaseUrl()}/rpa/remote/key`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: sid, key }),
      });
      await fetchRemoteViewOnce();
    } catch {
      // Ignorar
    }
  };

  const handleRemoteScroll = async (deltaY: number) => {
    const sid = (rpaPayload?.session_id as string) || 'default_session';
    try {
      await fetch(`${getApiBaseUrl()}/rpa/remote/scroll`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: sid, delta_y: deltaY }),
      });
      await fetchRemoteViewOnce();
    } catch {
      // Ignorar
    }
  };

  useEffect(() => {
    const el = remoteContainerRef.current;
    if (!el || !remoteViewImage || currentState !== 'connecting') return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      e.stopPropagation();
      remoteWheelAccumRef.current += e.deltaY;
      const now = Date.now();
      if (now - remoteWheelTimerRef.current < 130) return;
      remoteWheelTimerRef.current = now;
      const raw = remoteWheelAccumRef.current;
      remoteWheelAccumRef.current = 0;
      if (Math.abs(raw) < 4) return;
      const scaled = raw > 0 ? Math.max(180, raw) : Math.min(-180, raw);
      void handleRemoteScroll(scaled);
    };
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => {
      el.removeEventListener('wheel', onWheel);
    };
  }, [remoteViewImage, currentState]);

  const handleRetry = () => {
    setErrorMsg('');
    setCurrentState('connecting');
    setRunTrigger((n) => n + 1);
  };

  const handleFinishProcedure = () => {
    onClose();
    onProcedureCompleted?.();
  };

  const handleDownloadUrl = (downloadPath: string) => {
    const url = getDownloadUrl(downloadPath);
    const link = document.createElement('a');
    link.href = url;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.download = downloadPath.split('/').pop() || 'comprobante_gobmx.pdf';
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  const handleDownloadPDF = () => {
    const allUrls = rpaResult?.download_urls?.length
      ? rpaResult.download_urls
      : rpaResult?.download_url
        ? [rpaResult.download_url]
        : [];
    if (allUrls.length === 0) {
      handleFinishProcedure();
      return;
    }
    allUrls.forEach((u) => handleDownloadUrl(u));
    handleFinishProcedure();
  };

  const executeImssReporte = async (reporteTipo: 'simple' | 'detallado') => {
    setCurrentState('connecting');
    setErrorMsg('');
    try {
      const res = await executeRPAProcedure('/rpa/imss/reporte', {
        reporte_tipo: reporteTipo,
        session_id: (rpaPayload?.session_id as string) || 'default_session',
      });
      setRpaResult(res);
      if (!res.success) {
        const msg = res.message || 'No se pudo completar la descarga en el portal del IMSS.';
        setErrorMsg(msg);
        setCurrentState('error');
        onProcedureError?.(msg);
      } else {
        setCurrentState('success');
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Error de conexión con el servidor RPA.';
      setErrorMsg(msg);
      setCurrentState('error');
      onProcedureError?.(msg);
    }
  };

  const handleChooseImssReportType = (tipo: 'simple' | 'detallado') => {
    stopSpeaking();
    stopListening();
    setSelectedImssReportType(tipo);
    setNeedsImssReportType(false);
    setGuideMode('imss_constancia_captcha');
    setCurrentState('pre_guide');
  };

  const handleSubmitImssToken = async () => {
    const cleaned = imssTokenInput.trim();
    if (!cleaned || isSubmittingImssToken) return;
    setIsSubmittingImssToken(true);
    setErrorMsg('');
    try {
      const res = await executeRPAProcedure('/rpa/imss/token', {
        token: cleaned,
        session_id: (rpaPayload?.session_id as string) || 'default_session',
      });
      setRpaResult(res);
      if (!res.success) {
        setNeedsImssToken(false);
        setImssCodeConfirmStep(false);
        setErrorMsg(res.message);
        setCurrentState('error');
      } else if (res.data?.requires_token) {
        setNeedsImssToken(true);
        setImssCodeConfirmStep(false);
        setImssTokenInput('');
      } else if (res.data?.requires_report_type) {
        setNeedsImssToken(false);
        setImssCodeConfirmStep(false);
        setNeedsImssReportType(true);
        setCurrentState('success');
      } else {
        setNeedsImssToken(false);
        setImssCodeConfirmStep(false);
        setCurrentState('success');
      }
    } catch (err) {
      setNeedsImssToken(false);
      setImssCodeConfirmStep(false);
      setErrorMsg(err instanceof Error ? err.message : 'Error enviando el número al portal del IMSS.');
      setCurrentState('error');
    } finally {
      setIsSubmittingImssToken(false);
    }
  };

  const getWebmailUrl = (email?: unknown): string | null => {
    if (typeof email !== 'string') return null;
    const low = email.toLowerCase();
    if (low.includes('@gmail.')) return 'https://mail.google.com';
    if (low.includes('@outlook.') || low.includes('@hotmail.') || low.includes('@live.')) return 'https://outlook.live.com';
    if (low.includes('@yahoo.')) return 'https://mail.yahoo.com';
    if (low.includes('@icloud.') || low.includes('@me.')) return 'https://www.icloud.com/mail';
    return null;
  };

  const getMobilePortalInfo = (endpoint?: string | null): { url: string; portalName: string } => {
    if (!endpoint) return { url: 'https://www.gob.mx/', portalName: 'gob.mx' };
    if (/^\/rpa\/curp/i.test(endpoint)) return { url: 'https://www.gob.mx/curp/', portalName: 'gob.mx/curp' };
    if (/^\/rpa\/acta/i.test(endpoint)) return { url: 'https://www.miregistrocivil.gob.mx/index.xhtml', portalName: 'miregistrocivil.gob.mx' };
    if (/^\/rpa\/llave-mx/i.test(endpoint)) return { url: 'https://www.llave.gob.mx/Registro.xhtml', portalName: 'llave.gob.mx' };
    if (/^\/rpa\/imss/i.test(endpoint)) {
      return {
        url: 'https://serviciosdigitales.imss.gob.mx/semanascotizadas-web/usuarios/IngresoAsegurado',
        portalName: 'serviciosdigitales.imss.gob.mx',
      };
    }
    if (/^\/rpa\/nss/i.test(endpoint)) {
      return {
        url: 'https://serviciosdigitales.imss.gob.mx/gestionAsegurados-web-externo/asignacionNSS',
        portalName: 'serviciosdigitales.imss.gob.mx',
      };
    }
    if (/^\/rpa\/pasaporte/i.test(endpoint)) return { url: 'https://citas.sre.gob.mx/', portalName: 'citas.sre.gob.mx' };
    if (/^\/rpa\/cedula/i.test(endpoint)) {
      return {
        url: 'https://www.cedulaprofesional.sep.gob.mx/cedula/presidencia/indexAvanzada.action',
        portalName: 'cedulaprofesional.sep.gob.mx',
      };
    }
    return { url: 'https://www.gob.mx/', portalName: 'gob.mx' };
  };

  const handleCopyMobileField = async (label: string, val: string) => {
    try {
      await navigator.clipboard.writeText(val);
      setCopiedField(label);
      setTimeout(() => setCopiedField((prev) => (prev === label ? null : prev)), 2000);
    } catch {
      // Ignorar si el navegador bloquea el portapapeles
    }
  };

  const isMobileDevice = (): boolean => {
    if (typeof navigator === 'undefined') return false;
    return (
      /Android|webOS|iPhone|iPad|iPod|BlackBerry|IEMobile|Opera Mini/i.test(navigator.userAgent) ||
      (window.matchMedia && window.matchMedia('(pointer: coarse)').matches && navigator.maxTouchPoints > 0)
    );
  };

  const getMobileMailAppUrl = (email?: unknown): string => {
    const low = typeof email === 'string' ? email.toLowerCase() : '';
    if (low.includes('@gmail.')) return 'googlegmail://';
    if (low.includes('@outlook.') || low.includes('@hotmail.') || low.includes('@live.')) return 'ms-outlook://';
    if (low.includes('@yahoo.')) return 'ymail://';
    return 'mailto:';
  };

  const openEmailForNss = () => {
    const emailDestino = rpaResult?.data?.correo_destino;
    if (isMobileDevice()) {
      const appUrl = getMobileMailAppUrl(emailDestino);
      window.location.href = appUrl;
      if (appUrl !== 'mailto:') {
        setTimeout(() => {
          window.location.href = 'mailto:';
        }, 700);
      }
      return;
    }
    const targetWebmail = getWebmailUrl(emailDestino) || 'https://mail.google.com';
    window.open(targetWebmail, '_blank', 'noopener,noreferrer');
  };

  const needsEmailVerification = Boolean(rpaResult?.data?.email_verification_required);
  const nextActaStep = rpaResult?.data?.next_step as string | undefined;
  const actaDatos = (rpaResult?.data?.acta_datos as Record<string, string> | undefined) || null;
  const pagoDatos = (rpaResult?.data?.pago_datos as Record<string, string> | undefined) || null;
  const llaveContactError = (rpaResult?.data?.contact_error as string | undefined) || '';

  const MX_EMAIL_DOMAINS = [
    'gmail.com',
    'hotmail.com',
    'outlook.com',
    'yahoo.com',
    'yahoo.com.mx',
    'icloud.com',
    'live.com.mx',
    'live.com',
    'prodigy.net.mx',
    'telmex.com',
    'unam.mx',
    'ipn.mx',
    'edu.mx',
    'gob.mx',
    'msn.com',
    'me.com',
    'proton.me',
  ];

  const extractHouseNumber = (rawText: string): string => {
    const wordToNum: Record<string, number> = {
      cero: 0, uno: 1, un: 1, una: 1, dos: 2, tres: 3, cuatro: 4, cinco: 5,
      seis: 6, siete: 7, ocho: 8, nueve: 9, diez: 10, once: 11, doce: 12,
      trece: 13, catorce: 14, quince: 15, dieciseis: 16, diecisiete: 17,
      dieciocho: 18, diecinueve: 19, veinte: 20, treinta: 30, cuarenta: 40,
      cincuenta: 50, sesenta: 60, setenta: 70, ochenta: 80, noventa: 90, cien: 100,
    };
    const cleaned = rawText
      .toLowerCase()
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .replace(/^(?:el\s+numero\s+(?:exterior|interior)\s+es|numero\s+(?:exterior|interior)|(?:el\s+)?(?:numero|num\.?|no\.?)|exterior|interior|es)\s+/gi, '')
      .replace(/\b(?:numero|num\.?|no\.?)\b/gi, '')
      .trim();

    // Si ya contiene dígitos (ej. "5", "5A", "12-B"), extrae solo el número y letra opcional
    const digitMatch = cleaned.match(/\b(\d+(?:\s*[-/]?\s*[a-z])?)\b/i);
    if (digitMatch) {
      return digitMatch[1].replace(/\s+/g, '').toUpperCase();
    }

    // Convierte palabras numéricas habladas (ej. "cinco", "veintiuno", "treinta y dos")
    const tokens = cleaned.split(/\s+/).filter((t) => t && t !== 'y');
    let total = 0;
    let matched = false;
    let suffix = '';
    for (const tok of tokens) {
      if (tok in wordToNum) {
        total += wordToNum[tok];
        matched = true;
      } else if (/^veinti[a-z]+$/.test(tok)) {
        const unit = tok.replace(/^veinti/, '');
        if (unit in wordToNum) {
          total += 20 + wordToNum[unit];
          matched = true;
        }
      } else if (matched && /^[a-z]$/.test(tok)) {
        suffix = tok.toUpperCase();
        break;
      }
    }
    return matched ? `${total}${suffix}` : '';
  };

  const normalizeEmailCandidate = (rawText: string): string | null => {
    let text = rawText
      .toLowerCase()
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .replace(/^(?:mi\s+correo(?:\s+electronico)?\s+es|el\s+correo\s+es|correo\s+electronico|correo)\s+/i, '')
      .replace(/\s+(?:arroba|a\s+roba)\s+/g, '@')
      .replace(/\s+punto\s+/g, '.')
      .replace(/\s+guion\s+bajo\s+/g, '_')
      .replace(/\s+guion\s+/g, '-')
      .replace(/\b(?:yimeil|gimeil|gimail|g\s*mail|jimail)\b/g, 'gmail')
      .replace(/\b(?:jotmeil|hotmeil|hot\s*mail|jot\s*mail|otmail)\b/g, 'hotmail')
      .replace(/\b(?:autluk|outluk|out\s*look|aut\s*look)\b/g, 'outlook')
      .replace(/\b(?:yaju|yajoo|yahu)\b/g, 'yahoo')
      .replace(/\b(?:aicloud|iclud|i\s*cloud)\b/g, 'icloud')
      .replace(/\s+/g, '')
      .replace(/arroba/g, '@')
      .replace(/punto/g, '.');

    text = text
      .replace(/@gmail\.?com$/i, '@gmail.com')
      .replace(/@hotmail\.?com$/i, '@hotmail.com')
      .replace(/@outlook\.?com$/i, '@outlook.com')
      .replace(/@yahoo\.?com\.?mx$/i, '@yahoo.com.mx')
      .replace(/@yahoo\.?com$/i, '@yahoo.com')
      .replace(/@icloud\.?com$/i, '@icloud.com')
      .replace(/@live\.?com\.?mx$/i, '@live.com.mx')
      .replace(/@live\.?com$/i, '@live.com')
      .replace(/@prodigy\.?net\.?mx$/i, '@prodigy.net.mx')
      .replace(/@edu\.?mx$/i, '@edu.mx')
      .replace(/@gob\.?mx$/i, '@gob.mx');

    const match = text.match(/[a-z0-9_.+-]+@[a-z0-9-]+\.[a-z0-9-.]+/);
    if (!match) return null;
    return match[0].replace(/\.+$/, '');
  };

  const extractBestEmailFromAlternatives = (candidates: string[]): string | null => {
    let bestEmail: string | null = null;
    let bestScore = -1;
    for (const candidate of candidates) {
      const normalized = normalizeEmailCandidate(candidate);
      if (!normalized) continue;
      const parts = normalized.split('@');
      if (parts.length !== 2) continue;
      const [localPart, domain] = parts;
      const knownDomainBonus = MX_EMAIL_DOMAINS.includes(domain) ? 50 : 0;
      const score = knownDomainBonus + localPart.length;
      if (score > bestScore) {
        bestScore = score;
        bestEmail = normalized;
      }
    }
    return bestEmail;
  };

  const parseDictatedPassword = (rawText: string): string => {
    const letterNames: Record<string, string> = {
      a: 'a', ah: 'a', be: 'b', b: 'b', ce: 'c', c: 'c', de: 'd', d: 'd',
      e: 'e', eh: 'e', efe: 'f', f: 'f', ge: 'g', je: 'g', g: 'g',
      hache: 'h', ache: 'h', h: 'h', i: 'i', jota: 'j', j: 'j',
      ka: 'k', ca: 'k', k: 'k', ele: 'l', l: 'l', eme: 'm', m: 'm',
      ene: 'n', n: 'n', ene_tilde: 'ñ', eñe: 'ñ', ñ: 'ñ',
      o: 'o', oh: 'o', pe: 'p', p: 'p', cu: 'q', ku: 'q', q: 'q',
      erre: 'r', ere: 'r', r: 'r', ese: 's', s: 's', te: 't', t: 't',
      u: 'u', uh: 'u', uve: 'v', ve: 'v', v: 'v', w: 'w',
      equis: 'x', x: 'x', ye: 'y', y: 'y', zeta: 'z', ceta: 'z', z: 'z',
    };

    const numberWords: Record<string, string> = {
      cero: '0', uno: '1', dos: '2', tres: '3', cuatro: '4',
      cinco: '5', seis: '6', siete: '7', ocho: '8', nueve: '9',
      diez: '10', once: '11', doce: '12', trece: '13', catorce: '14',
      quince: '15', dieciseis: '16', diecisiete: '17', dieciocho: '18',
      diecinueve: '19', veinte: '20',
    };

    const singleSymbols: Record<string, string> = {
      arroba: '@', punto: '.', coma: ',', guion: '-', menos: '-',
      mas: '+', asterisco: '*', diagonal: '/', barra: '/', slash: '/',
      numeral: '#', gato: '#', almohadilla: '#', hashtag: '#',
      pesos: '$', dolar: '$', porcentaje: '%', ampersand: '&',
      admiracion: '!', exclamacion: '!', interrogacion: '?', pregunta: '?',
      igual: '=', comillas: '"', apostrofe: "'",
    };

    const stripAccents = (s: string) =>
      s.toLowerCase().replace(/ñ/g, 'ene_tilde').normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/ene_tilde/g, 'ñ');

    let prepared = rawText
      .replace(/\b(listo|enviar|termin[eé])\s*$/i, '')
      .replace(/^(?:mi\s+contrase[nñ]a\s+es|la\s+contrase[nñ]a\s+es|contrase[nñ]a)\s+/i, '')
      .trim();

    // Frases de símbolos especiales (más largas primero)
    const phraseReplacements: Array<[RegExp, string]> = [
      [/\bgu[ií]on\s+bajo\b/gi, ' __SYM_UNDER__ '],
      [/\bsigno\s+de\s+pesos\b/gi, ' __SYM_DOLLAR__ '],
      [/\bsigno\s+de\s+m[aá]s\b/gi, ' __SYM_PLUS__ '],
      [/\bsigno\s+de\s+(?:admiraci[oó]n|exclamaci[oó]n)\b/gi, ' __SYM_EXCL__ '],
      [/\bsigno\s+de\s+(?:interrogaci[oó]n|pregunta)\b/gi, ' __SYM_QMARK__ '],
      [/\bpor\s+ciento\b/gi, ' __SYM_PCT__ '],
      [/\by\s+comercial\b/gi, ' __SYM_AMP__ '],
      [/\bdos\s+puntos\b/gi, ' __SYM_COLON__ '],
      [/\bpunto\s+y\s+coma\b/gi, ' __SYM_SEMI__ '],
      [/\b(?:abrir\s+par[eé]ntesis|par[eé]ntesis\s+que\s+abre)\b/gi, ' __SYM_LPAREN__ '],
      [/\b(?:cerrar\s+par[eé]ntesis|par[eé]ntesis\s+que\s+cierra)\b/gi, ' __SYM_RPAREN__ '],
      [/\bcomilla\s+simple\b/gi, ' __SYM_SQUOTE__ '],
      [/\b(?:be\s+grande|be\s+alta|be\s+larga)\b/gi, ' __LET_b__ '],
      [/\bi\s+latina\b/gi, ' __LET_i__ '],
      [/\b(?:be\s+chica|ve\s+chica|ve\s+corta)\b/gi, ' __LET_v__ '],
      [/\b(?:doble\s+uve|doble\s+u|doble\s+ve)\b/gi, ' __LET_w__ '],
      [/\bi\s+griega\b/gi, ' __LET_y__ '],
      [/\ben\s+(may[uú]sculas?|min[uú]sculas?)\b/gi, ' $1 '],
    ];

    for (const [pattern, repl] of phraseReplacements) {
      prepared = prepared.replace(pattern, repl);
    }

    // "a de árbol", "eme de mamá", etc. -> conserva solo la letra
    prepared = prepared.replace(
      /\b(ah|be|ce|de|eh|efe|ge|je|hache|ache|jota|ka|ca|ele|eme|ene|eñe|oh|pe|cu|ku|erre|ere|ese|te|uh|uve|ve|equis|ye|zeta|ceta|[a-zñ])\s+de\s+[a-záéíóúñ]+\b/gi,
      '$1'
    );

    const symMarkers: Record<string, string> = {
      __SYM_UNDER__: '_', __SYM_DOLLAR__: '$', __SYM_PLUS__: '+',
      __SYM_EXCL__: '!', __SYM_QMARK__: '?', __SYM_PCT__: '%',
      __SYM_AMP__: '&', __SYM_COLON__: ':', __SYM_SEMI__: ';',
      __SYM_LPAREN__: '(', __SYM_RPAREN__: ')', __SYM_SQUOTE__: "'",
    };

    const rawTokens = prepared.split(/\s+/).filter(Boolean);
    const out: string[] = [];
    let pendingCase: 'upper' | 'lower' | null = null;
    let lastWasLetter = false;

    for (const tok of rawTokens) {
      if (tok in symMarkers) {
        out.push(symMarkers[tok]);
        pendingCase = null;
        lastWasLetter = false;
        continue;
      }

      const letMatch = tok.match(/^__LET_([a-z])__$/);
      if (letMatch) {
        const ch = pendingCase === 'upper' ? letMatch[1].toUpperCase() : letMatch[1];
        out.push(ch);
        pendingCase = null;
        lastWasLetter = true;
        continue;
      }

      const norm = stripAccents(tok);

      if (/^mayusculas?$/.test(norm)) {
        if (lastWasLetter && out.length > 0) {
          out[out.length - 1] = out[out.length - 1].toUpperCase();
        } else {
          pendingCase = 'upper';
        }
        lastWasLetter = false;
        continue;
      }

      if (/^minusculas?$/.test(norm)) {
        if (lastWasLetter && out.length > 0) {
          out[out.length - 1] = out[out.length - 1].toLowerCase();
        } else {
          pendingCase = 'lower';
        }
        lastWasLetter = false;
        continue;
      }

      if (norm === 'espacio') {
        out.push(' ');
        pendingCase = null;
        lastWasLetter = false;
        continue;
      }

      if (norm in singleSymbols) {
        out.push(singleSymbols[norm]);
        pendingCase = null;
        lastWasLetter = false;
        continue;
      }

      if (norm in numberWords) {
        out.push(numberWords[norm]);
        pendingCase = null;
        lastWasLetter = false;
        continue;
      }

      if (norm in letterNames) {
        const base = letterNames[norm];
        const ch = pendingCase === 'upper' ? base.toUpperCase() : base;
        out.push(ch);
        pendingCase = null;
        lastWasLetter = true;
        continue;
      }

      // Token literal (palabra completa, números o combinación ya transcrita)
      let val = tok;
      if (pendingCase === 'upper') val = val.toUpperCase();
      else if (pendingCase === 'lower') val = val.toLowerCase();
      out.push(val);
      pendingCase = null;
      lastWasLetter = /[a-zA-ZÁÉÍÓÚÑáéíóúñ]/.test(val);
    }

    return out.join('');
  };

  const MX_LOCALIDADES = [
    'Acapulco', 'Actopan', 'Aguascalientes', 'Álvaro Obregón', 'Apizaco', 'Atizapán de Zaragoza',
    'Atlixco', 'Azcapotzalco', 'Benito Juárez', 'Calpulalpan', 'Campeche', 'Cancún', 'Celaya',
    'Chetumal', 'Chiautempan', 'Chihuahua', 'Chilpancingo', 'Cholula', 'Ciudad de México',
    'Ciudad Juárez', 'Ciudad Victoria', 'Coacalco', 'Coatzacoalcos', 'Colima', 'Córdoba',
    'Coyoacán', 'Cuajimalpa', 'Cuauhtémoc', 'Cuautitlán Izcalli', 'Cuautla', 'Cuernavaca',
    'Culiacán', 'Durango', 'Ecatepec', 'Ensenada', 'Fresnillo', 'Guadalajara', 'Guanajuato',
    'Gustavo A. Madero', 'Hermosillo', 'Huamantla', 'Huejutla', 'Huixquilucan', 'Iguala',
    'Irapuato', 'Ixmiquilpan', 'Ixtapaluca', 'Iztacalco', 'Iztapalapa', 'La Paz', 'León',
    'Los Mochis', 'Magdalena Contreras', 'Matamoros', 'Mazatlán', 'Mérida', 'Metepec',
    'Mexicali', 'Miguel Hidalgo', 'Milpa Alta', 'Mineral de la Reforma', 'Minatitlán',
    'Monterrey', 'Morelia', 'Nanacamilpa', 'Naucalpan', 'Nezahualcóyotl', 'Nogales',
    'Nuevo Laredo', 'Oaxaca', 'Orizaba', 'Pachuca', 'Playa del Carmen', 'Poza Rica',
    'Puebla', 'Puerto Vallarta', 'Querétaro', 'Reynosa', 'Salamanca', 'Saltillo',
    'San Cristóbal de las Casas', 'San Juan del Río', 'San Luis Potosí', 'San Nicolás de los Garza',
    'San Pablo del Monte', 'Santa Ana Chiautempan', 'Soledad de Graciano Sánchez', 'Tampico',
    'Tapachula', 'Tehuacán', 'Tepic', 'Texcoco', 'Tijuana', 'Tizayuca', 'Tláhuac',
    'Tlalnepantla', 'Tlalpan', 'Tlaquepaque', 'Tlaxcala', 'Toluca', 'Tonalá', 'Torreón',
    'Tula de Allende', 'Tulancingo', 'Tuxtla Gutiérrez', 'Uruapan', 'Venustiano Carranza',
    'Veracruz', 'Villahermosa', 'Xalapa', 'Xochimilco', 'Zacatecas', 'Zacatelco', 'Zapopan',
  ];

  const bigramSimilarity = (a: string, b: string): number => {
    const norm = (s: string) =>
      s.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9]/g, '');
    const sa = norm(a);
    const sb = norm(b);
    if (!sa || !sb) return 0;
    if (sa === sb) return 1;
    if (sa.length < 2 || sb.length < 2) return 0;
    const bigramsA = new Map<string, number>();
    for (let i = 0; i < sa.length - 1; i++) {
      const bg = sa.slice(i, i + 2);
      bigramsA.set(bg, (bigramsA.get(bg) || 0) + 1);
    }
    let overlap = 0;
    for (let i = 0; i < sb.length - 1; i++) {
      const bg = sb.slice(i, i + 2);
      const count = bigramsA.get(bg) || 0;
      if (count > 0) {
        overlap += 1;
        bigramsA.set(bg, count - 1);
      }
    }
    return (2 * overlap) / (sa.length - 1 + (sb.length - 1));
  };

  const findBestLocalidadFromAlternatives = (
    candidates: string[],
    datosActa: Record<string, string> | null
  ): string => {
    const extraCatalog: string[] = [];
    if (datosActa?.['Municipio de Registro']) extraCatalog.push(datosActa['Municipio de Registro']);
    if (datosActa?.['Entidad de Registro']) extraCatalog.push(datosActa['Entidad de Registro']);
    const catalog = [...extraCatalog, ...MX_LOCALIDADES];

    const cleanedCandidates = candidates
      .map((c) =>
        c
          .replace(/\b(listo|enviar|terminé|termine)\s*$/i, '')
          .replace(/^(?:mi\s+(?:poblaci[oó]n|localidad|municipio|ciudad)\s+es|vivo\s+en|soy\s+de|estoy\s+en|en|es)\s+/i, '')
          .trim()
      )
      .filter((c) => c.length >= 2);

    if (cleanedCandidates.length === 0) return '';

    let bestMatch = '';
    let bestScore = 0;
    for (const cand of cleanedCandidates) {
      for (const known of catalog) {
        const sim = bigramSimilarity(cand, known);
        if (sim > bestScore) {
          bestScore = sim;
          bestMatch = known;
        }
      }
    }
    // Si coincide con suficiente similitud en el catálogo de localidades (ej. "pucallpan" -> "Calpulalpan"), devolver el nombre oficial
    if (bestScore >= 0.62 && bestMatch) {
      return bestMatch;
    }
    return cleanedCandidates[0];
  };

  const normalizeSpelledRfc = (rawText: string, maxLen = 13): string => {
    const tokenMap: Record<string, string> = {
      a: 'A', ah: 'A', be: 'B', b: 'B', 'be grande': 'B', 'be alta': 'B', 'be larga': 'B',
      ce: 'C', c: 'C', de: 'D', d: 'D',
      e: 'E', eh: 'E', efe: 'F', f: 'F', ge: 'G', je: 'G', g: 'G', hache: 'H', ache: 'H', h: 'H',
      i: 'I', 'i latina': 'I', jota: 'J', j: 'J', ka: 'K', ca: 'K', k: 'K',
      ele: 'L', l: 'L', eme: 'M', m: 'M', ene: 'N', n: 'N', 'eñe': 'Ñ', ñ: 'Ñ',
      o: 'O', oh: 'O', pe: 'P', p: 'P', cu: 'Q', ku: 'Q', q: 'Q',
      erre: 'R', ere: 'R', r: 'R', ese: 'S', s: 'S', te: 'T', t: 'T',
      u: 'U', uh: 'U', uve: 'V', ve: 'V', v: 'V', 'be chica': 'V', 've chica': 'V', 've corta': 'V',
      'doble uve': 'W', 'doble u': 'W', 'doble ve': 'W', w: 'W', equis: 'X', x: 'X',
      ye: 'Y', 'i griega': 'Y', y: 'Y', zeta: 'Z', ceta: 'Z', z: 'Z',
      cero: '0', uno: '1', dos: '2', tres: '3', cuatro: '4',
      cinco: '5', seis: '6', siete: '7', ocho: '8', nueve: '9',
    };
    const directPattern =
      maxLen >= 18
        ? /[A-Z]{4}\d{6}[HMX][A-Z]{5}[A-Z0-9]\d/
        : /[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{2,3}/;
    const directMatch = rawText.replace(/[\s\-]/g, '').toUpperCase().match(directPattern);
    if (directMatch) {
      return directMatch[0].slice(0, maxLen);
    }

    let clean = rawText
      .replace(/^(?:bueno|pues|ok|te\s+lo\s+voy\s+a\s+deletrear|voy\s+a\s+deletrear|se\s+escribe|aqu[ií]\s+va|mi\s+(?:rfc|curp)\s+es|rfc|curp|es)[:,\s]*/gi, ' ')
      .replace(/\b(?:listo|termin[eé]|enviar|letra|n[uú]mero|numero|may[uú]scula|en\s+may[uú]scula)\b/gi, ' ')
      .replace(/\b(doble|triple)\s+([a-zñ0-9]+)\b/gi, (_, mult: string, tok: string) => {
        const low = tok.toLowerCase();
        if (low === 'u' || low === 'uve' || low === 've') return 'W';
        const ch = tokenMap[low] || tok[0]?.toUpperCase() || '';
        return ch.repeat(mult.toLowerCase() === 'triple' ? 3 : 2);
      })
      .replace(/\b([a-zñ])\s+(?:de|como)\s+[a-záéíóúñü]+\b/gi, '$1')
      .trim();
    for (const [phrase, val] of Object.entries(tokenMap)) {
      if (phrase.includes(' ')) {
        clean = clean.replace(new RegExp(`\\b${phrase}\\b`, 'gi'), ` ${val} `);
      }
    }
    const tokens = clean.replace(/[,;:\-\s]+/g, ' ').trim().split(/\s+/).filter(Boolean);
    const result: string[] = [];
    for (const tok of tokens) {
      const low = tok.toLowerCase();
      if (tokenMap[low]) {
        result.push(tokenMap[low]);
      } else if (/^[0-9]+$/.test(tok)) {
        result.push(tok);
      } else if (/^[a-zA-ZñÑ]$/.test(tok)) {
        result.push(tok.toUpperCase());
      } else if (/^[A-Z0-9Ñ]{2,6}$/i.test(tok) && /\d/.test(tok)) {
        // Bloques cortos alfanuméricos con dígitos (ej. homoclave o fecha junta)
        result.push(tok.toUpperCase());
      }
    }
    return result.join('').slice(0, maxLen);
  };

  const speakActaDataSequentially = (datos: Record<string, string> | null, onDone?: () => void) => {
    const seqId = ++actaSpeechSeqRef.current;
    if (!datos || Object.keys(datos).length === 0) {
      setActiveActaField(null);
      speak('Datos del acta localizados. Confirma si son correctos o solicita una corrección.', onDone);
      return;
    }
    const entries = Object.entries(datos);
    const speakNext = (idx: number) => {
      if (actaSpeechSeqRef.current !== seqId) return;
      if (idx >= entries.length) {
        setActiveActaField(null);
        speak('Confirma en pantalla o con tu voz si son correctos, o si tienen algún error.', onDone);
        return;
      }
      const [key, val] = entries[idx];
      setActiveActaField(key);
      actaRowRefs.current[key]?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      speak(`${key}: ${val}.`, () => {
        if (actaSpeechSeqRef.current === seqId) {
          speakNext(idx + 1);
        }
      });
    };
    speak('Encontramos los siguientes datos de tu acta.', () => {
      if (actaSpeechSeqRef.current === seqId) {
        speakNext(0);
      }
    });
  };

  // Lectura por voz automática en cada ventana/estado del modal y activación automática del micrófono
  useEffect(() => {
    if (!isOpen) {
      if (lastSpokenKeyRef.current) {
        lastSpokenKeyRef.current = '';
        stopSpeaking();
        stopListening();
      }
      return;
    }
    if (!ttsSupported) return;

    const stateKey = `${currentState}|${guideMode || ''}|${nextActaStep || ''}|${llaveCurpConfirmStep}|${llaveDomStep}|${editingDomField || ''}|${llaveContactoStep}|${editingContactoField || ''}|${llavePassConfirmStep}|${actaDatosConfirmados}|${actaPayStep}|${editingPayField || ''}|${showCorreccionInfo}|${needsEmailVerification}|${nssGuideStep}|${needsImssToken}|${imssCodeConfirmStep}|${needsImssReportType}|${rpaResult?.message || ''}`;
    if (lastSpokenKeyRef.current === stateKey) return;
    lastSpokenKeyRef.current = stateKey;

    const autoListen = () => {
      if (sttSupported && !isMicMutedRef.current) startListening();
    };

    if (currentState === 'pre_guide') {
      const guideText =
        guideMode === 'llave_final_captcha'
          ? 'Último paso para crear tu Cuenta Llave MX. GovAssist ya llenó tu contraseña. Cuando se abra la ventana, haz clic dentro del cuadrito blanco de No soy un robot; si aparecen imágenes, lee la indicación de arriba y selecciona únicamente las que te pida. En cuanto lo completes, GovAssist presionará Crear cuenta en automático. Di continuar cuando estés listo.'
          : guideMode === 'llave_curp_captcha'
          ? 'Antes de abrir la ventana de Llave MX, observa esta imagen. GovAssist ya llenó tu CURP y aceptó el aviso de privacidad. Cuando se abra la ventana, haz clic dentro del cuadrito blanco de No soy un robot; si aparecen imágenes, lee la indicación de arriba y selecciona únicamente las que te pida. En cuanto lo completes, GovAssist presionará Validar CURP en automático. Di continuar cuando estés listo.'
          : guideMode === 'acta_rfc_captcha'
          ? 'Antes de continuar al portal de gobierno, observa esta imagen. Cuando se abra la ventana, haz clic dentro del cuadrito blanco de No soy un robot. Si aparecen imágenes, lee la indicación de arriba, selecciona únicamente las que te pida y presiona Verificar. Al detectarlo, GovAssist hará clic en descargar documento automáticamente. Di continuar cuando estés listo.'
          : guideMode === 'acta_payment_captcha'
          ? 'Último paso para descargar tu comprobante. Cuando se abra la ventana del gobierno, busca el recuadro que dice Soy humano y haz clic dentro del cuadrito blanco de la izquierda. Si aparecen imágenes, lee la indicación de arriba, selecciona únicamente las que te pida y presiona Verificar. Al terminar, GovAssist hará clic en descargar comprobante automáticamente. Di continuar cuando estés listo.'
          : guideMode === 'acta_privacy'
            ? 'Antes de continuar con el trámite de tu Acta, observa estas dos imágenes. Primero, haz clic dentro del cuadrito blanco de No soy un robot; si aparecen imágenes, lee la indicación de arriba, selecciona únicamente las que te pida y presiona Verificar. Después, presiona el botón guinda que dice Siguiente. Te daré unos segundos para verlas, o di continuar cuando estés listo.'
            : guideMode === 'imss_constancia_captcha'
              ? `Antes de abrir la pantalla final del IMSS, observa estas imágenes. GovAssist ya seleccionará tu reporte ${selectedImssReportType}. Cuando se abra la ventana, escribe en la casilla blanca el código de verificación que ves en la imagen amarilla y presiona Enviar constancia. Te daré unos segundos para verlo, o di continuar cuando estés listo.`
              : guideMode === 'imss_captcha'
                ? 'Antes de abrir el portal del IMSS para tus Semanas Cotizadas, observa estas imágenes. GovAssist ya llenará tu CURP, NSS, correo y celular en los campos correspondientes. Cuando se abra la ventana, primero escribe en el espacio en blanco el texto que se muestra en la imagen del captcha, y después haz clic en el botón Continuar. Te daré unos segundos para verlo, o di continuar cuando estés listo.'
              : guideMode === 'nss_captcha'
              ? 'Antes de abrir el portal del IMSS para tu Número de Seguridad Social, observa estas dos imágenes. GovAssist ya llenará tu CURP y tu correo. Cuando se abra la ventana, primero haz clic en la casilla blanca que dice Captura, escribe exactamente las letras y números de la imagen que ves en pantalla, y después presiona el botón Continuar. Te daré unos segundos para verlo, o di continuar cuando estés listo.'
              : guideMode === 'acta_login'
              ? 'Antes de abrir Llave MX y tu Acta de Nacimiento, observa esta imagen. Cuando se abra la ventana del gobierno, busca el recuadro que dice Soy humano y haz clic dentro del cuadrito blanco de la izquierda. Si aparecen imágenes, lee con calma la indicación de arriba, selecciona únicamente las que te pida y presiona Verificar. Te daré unos segundos para verlo, o di continuar cuando estés listo.'
              : 'Antes de abrir la página de la CURP, observa estos tres pasos en pantalla. Primero, presiona el ícono de las flechas azules o la casilla de verificación para confirmar que eres una persona. Después, presiona el botón guinda con la lupa que dice Buscar. Y si te aparece el recuadro rojo de Captcha inválido, no te preocupes: solo vuelve a presionar el botón Buscar una vez más. Te daré unos segundos para verlos, o di continuar cuando estés listo.';
      speak(
        guideText,
        () => {
          setGuideCountdown(8);
          autoListen();
        }
      );
    } else if (currentState === 'connecting') {
      speak('Conectando con el portal oficial. Por favor, mantén esta ventana abierta.');
    } else if (currentState === 'mobile_browser') {
      speak(
        'Toca Abrir portal oficial en mi navegador para continuar tu trámite paso a paso con tus datos listos para copiar. Cuando termines, regresa a esta ventana y toca Ya terminé.',
        autoListen
      );
    } else if (currentState === 'error') {
      speak(
        `${errorMsg || 'Hubo una intermitencia en el portal oficial.'} Di reintentar o cancelar.`,
        autoListen
      );
    } else if (currentState === 'success') {
      if (nextActaStep === 'aviso_privacidad') {
        speak(
          'Inicio de sesión completado. Di continuar para aceptar el Aviso de Privacidad Integral, o cancelar para salir.',
          autoListen
        );
      } else if (nextActaStep === 'confirmar_datos') {
        if (showCorreccionInfo) {
          speak(
            'Resumen para corrección de acta: necesitas Cuenta Llave MX, identificación oficial vigente y el acta a corregir. El tiempo de respuesta es de cinco días hábiles. Di continuar o cerrar para finalizar.',
            autoListen
          );
        } else if (actaDatosConfirmados) {
          if (actaPayStep === 'metodo') {
            speak(
              editingPayField === 'metodo'
                ? 'De acuerdo, ¿prefieres pago en línea con tarjeta o en ventanilla bancaria?'
                : 'Primero, ¿cómo deseas realizar el pago: en ventanilla bancaria o en línea con tarjeta?',
              autoListen
            );
          } else if (actaPayStep === 'poblacion') {
            const metodoLabel = actaMetodoPago === 'en_linea' ? 'pago en línea con tarjeta' : 'pago en ventanilla';
            speak(
              editingPayField === 'poblacion'
                ? 'De acuerdo, dime únicamente la población o localidad correcta.'
                : `Anotado, ${metodoLabel}. Ahora dime únicamente tu población o localidad de residencia, por ejemplo Calpulalpan.`,
              autoListen
            );
          } else if (actaPayStep === 'rfc') {
            speak(
              editingPayField === 'rfc'
                ? 'De acuerdo, por favor deletrea únicamente tu RFC correcto. Si indicas mayúsculas, di primero la letra y luego mayúscula.'
                : `Anotado, población: ${actaPoblacion}. Por último, por favor deletrea letra por letra y número por número tu RFC (si indicas mayúsculas, di primero la letra y luego mayúscula).`,
              autoListen
            );
          } else {
            const metodoLabel = actaMetodoPago === 'en_linea' ? 'pago en línea' : 'pago en ventanilla';
            speak(
              `Verifica tus datos: ${metodoLabel}, población ${actaPoblacion}, RFC ${actaRfc}. Di confirmar para continuar al pago, o di cambiar pago, cambiar población o cambiar RFC.`,
              autoListen
            );
          }
        } else {
          speakActaDataSequentially(actaDatos, autoListen);
        }
      } else if (nextActaStep === 'confirmar_pago') {
        const folio = pagoDatos?.['Folio de seguimiento'] || pagoDatos?.['Folio'] || '';
        const monto = pagoDatos?.['Monto total a pagar (MXN)'] || '';
        const metodo = pagoDatos?.['Método de pago'] || '';
        const folioPart = folio ? ` Folio de seguimiento: ${folio}. Es indispensable conservar este folio.` : '';
        speak(
          `Confirmación de pago lista. Método: ${metodo}.${folioPart} Monto total: ${monto}. Di confirmar o continuar para generar y descargar tu formato de pago, o cancelar para salir.`,
          autoListen
        );
      } else if (nextActaStep === 'llave_pedir_curp') {
        if (llaveCurpConfirmStep) {
          speak(
            `Capturé tu CURP como: ${llaveCurpInput.split('').join(' ')}. Indícame si es correcta o si deseas corregirla.`,
            autoListen
          );
        } else {
          speak(
            'Para crear tu Cuenta Llave MX, por favor deletrea letra por letra y número por número tu CURP de 18 caracteres, o escríbela en el teclado.',
            autoListen
          );
        }
      } else if (nextActaStep === 'llave_domicilio') {
        if (llaveDomStep === 'pais') {
          speak('CURP validada. Ahora dime tu país de residencia, por ejemplo México.', autoListen);
        } else if (llaveDomStep === 'cp') {
          speak('Anotado. Dime tu código postal de 5 dígitos.', autoListen);
        } else if (llaveDomStep === 'calle') {
          speak('Anotado. Dime el nombre de tu calle.', autoListen);
        } else if (llaveDomStep === 'ext') {
          speak('Anotado. Dime el número exterior de tu domicilio.', autoListen);
        } else if (llaveDomStep === 'int') {
          speak('Dime tu número interior, o di no tengo si no cuentas con él.', autoListen);
        } else {
          const intPart = llaveNumInt.trim() ? `Número interior ${llaveNumInt}.` : 'Sin número interior.';
          speak(
            `Verifica tu domicilio: País ${llavePais}, Código Postal ${llaveCp}, Calle ${llaveCalle}, Número exterior ${llaveNumExt}. ${intPart} Di confirmar para continuar, o di qué dato deseas cambiar.`,
            autoListen
          );
        }
      } else if (nextActaStep === 'llave_contacto') {
        if (llaveContactError && llaveContactoStep !== 'confirm') {
          speak(
            `${llaveContactError} Por favor indica un dato distinto o corrige tu teléfono o correo para reintentar.`,
            autoListen
          );
        } else if (llaveContactoStep === 'telefono') {
          speak('Domicilio guardado. Ahora dime o escribe tu número de celular a 10 dígitos.', autoListen);
        } else if (llaveContactoStep === 'correo') {
          speak('Anotado. Ahora dime o escribe tu correo electrónico obligatorio.', autoListen);
        } else {
          speak(
            `Verifica tus datos de contacto: celular ${llaveTel} y correo ${llaveCorreo}. ¿Son correctos? Di confirmar para continuar, o di cambiar teléfono o cambiar correo.`,
            autoListen
          );
        }
      } else if (nextActaStep === 'llave_password') {
        if (llavePassConfirmStep) {
          speak(
            `Capturé tu contraseña como: ${llavePassInput}. Tiene ${llavePassInput.length} caracteres. Indícame si es correcta o si deseas corregirla.`,
            autoListen
          );
        } else {
          speak(
            'Ahora dicta o escribe tu contraseña de Llave MX. Debe tener al menos 8 caracteres, una mayúscula, una minúscula y un número. Para dictarla, di cada carácter: por ejemplo la letra y luego mayúscula, la palabra espacio, números o símbolos como arroba, punto, guion o gato.',
            autoListen
          );
        }
      } else if (nextActaStep === 'llave_creada') {
        speak(
          '¡Tu Cuenta Llave MX ha sido creada! Ahora regresaremos al inicio del trámite para que inicies sesión con tu nueva cuenta. Di continuar cuando estés listo.',
          autoListen
        );
      } else if (nextActaStep === 'datos_tarjeta') {
        speak(
          'Portal de pago listo. Por favor ingresa los datos de tu tarjeta VISA o Mastercard aquí en pantalla. Recuerda que ninguno de estos datos se guardará de ninguna manera.',
          autoListen
        );
      } else if (needsEmailVerification) {
        if (nssGuideStep === 1) {
          speak(
            'Validación completada en el IMSS. Te llegó un correo de serviciosdigitales. Abre ese mensaje y presiona la liga azul que dice Solicitud de Asignación o Localización de NSS. Di siguiente para ver cómo descargar tus documentos.',
            autoListen
          );
        } else if (nssGuideStep === 2) {
          speak(
            'Una vez que abras la liga como se te explicó en el paso anterior, verás tus dos documentos. Presiona este ícono de flecha hacia abajo en cada fila para descargar tu Número de Seguridad Social y tu Tarjeta de NSS. Di siguiente para ir a abrir tu correo.',
            autoListen
          );
        } else {
          const devPrompt = isMobileDevice()
            ? 'Ahora sí, ¿confirmas que deseas abrir tu aplicación de correo para buscar el mensaje del IMSS? Indícame si deseas abrirlo o si ya terminaste.'
            : 'Ahora sí, ¿confirmas que deseas abrir tu correo en el navegador para buscar el mensaje del IMSS? Indícame si deseas abrirlo o si ya terminaste.';
          speak(devPrompt, autoListen);
        }
      } else if (needsImssToken) {
        if (imssCodeConfirmStep) {
          speak(
            `Capturé el número ${imssTokenInput.split('').join(' ')}. ¿Es correcto? Indícame si es correcto para enviarlo o si deseas corregirlo.`,
            autoListen
          );
        } else {
          const numPrompt = rpaResult?.data?.token_error
            ? 'El número ingresado no fue aceptado por el IMSS. Por favor verifica tu mensaje de texto y dime o escribe los 6 dígitos nuevamente.'
            : 'Se envió un número de verificación de 6 dígitos por mensaje de texto a tu celular. Por favor dime o escribe los 6 dígitos que recibiste.';
          speak(numPrompt, autoListen);
        }
      } else if (needsImssReportType) {
        speak(
          'Ya entramos a tu Constancia de Semanas Cotizadas. ¿Prefieres el reporte simple o el reporte detallado?',
          autoListen
        );
      } else {
        speak(
          `${rpaResult?.message || 'Trámite completado.'} Di descargar para guardar tu documento, o finalizar para continuar.`,
          autoListen
        );
      }
    }
  }, [
    isOpen, ttsSupported, sttSupported, currentState, guideMode, nextActaStep,
    llaveCurpConfirmStep, llaveCurpInput, llaveDomStep, editingDomField,
    llavePais, llaveCp, llaveCalle, llaveNumExt, llaveNumInt,
    llaveContactoStep, editingContactoField, llaveTel, llaveCorreo,
    llavePassConfirmStep, llavePassInput,
    actaDatosConfirmados, actaPayStep, editingPayField, showCorreccionInfo,
    needsEmailVerification, nssGuideStep, needsImssToken, imssCodeConfirmStep, needsImssReportType, selectedImssReportType, rpaResult, errorMsg, actaDatos, pagoDatos, actaRfc,
    speak, stopSpeaking, startListening, stopListening,
  ]);

  // Control completo por voz dentro de la ventana modal (continuar, cancelar, confirmar, descargar, datos)
  useEffect(() => {
    if (!isOpen || !isListening || !transcript.trim()) return;
    const raw = transcript.trim();
    if (ignoredTranscriptRef.current && raw === ignoredTranscriptRef.current) return;
    ignoredTranscriptRef.current = '';
    const low = raw.toLowerCase();

    // Comandos globales en cualquier ventana del modal
    if (/\b(cancelar|cerrar ventana|salir)\b/.test(low) && currentState !== 'connecting') {
      stopListening();
      if (nextActaStep) {
        handleCloseForCorrection();
      } else {
        onClose();
      }
      return;
    }

    if (currentState === 'pre_guide') {
      if (/\b(continuar|listo|abrir|entendido|adelante|sí|si)\b/.test(low)) {
        handleStartProcedureNow();
      } else if (/\b(repetir|otra vez|espera|tiempo)\b/.test(low)) {
        stopListening();
        setGuideCountdown(null);
        lastSpokenKeyRef.current = '';
        const repeatText = getRepeatGuideText(guideMode);
        speak(
          repeatText,
          () => {
            if (sttSupported) startListening();
          }
        );
      }
      return;
    }

    if (currentState === 'error') {
      if (isPositiveReply(low)) {
        stopListening();
        handleRetry();
      } else if (isNegativeReply(low)) {
        stopListening();
        onClose();
      }
      return;
    }

    if (currentState !== 'success') return;

    if (nextActaStep === 'llave_pedir_curp') {
      if (voiceStepTimerRef.current) clearTimeout(voiceStepTimerRef.current);
      if (llaveCurpConfirmStep) {
        if (isNegativeReply(low)) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          setLlaveCurpInput('');
          setLlaveCurpConfirmStep(false);
        } else if (isPositiveReply(low)) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          handleConfirmLlaveCurp();
        } else if (raw.length >= 2) {
          voiceStepTimerRef.current = setTimeout(() => {
            ignoredTranscriptRef.current = raw;
            stopListening();
            speak('Eso no corresponde a lo que te pregunté. Indícame si tu CURP es correcta o si deseas corregirla.', () => {
              if (sttSupported) startListening();
            });
          }, 2600);
        }
        return;
      }
      const curpNorm = normalizeSpelledRfc(raw, 18);
      const directCurp = raw.replace(/[\s\-]/g, '').toUpperCase().match(/[A-Z]{4}\d{6}[HMX][A-Z]{5}[A-Z0-9]\d/);
      const finalCand = directCurp
        ? directCurp[0]
        : (curpNorm.length >= 4 ? curpNorm : raw.replace(/[^A-Za-z0-9Ññ]/g, '').toUpperCase().slice(0, 18));
      if (finalCand.length > 0) {
        setLlaveCurpInput(finalCand);
        // Al dejar de percibir voz (silencio), pasa automáticamente a confirmar sin exigir la palabra "listo"
        const silenceWait = finalCand.length === 18 ? 900 : 4500;
        voiceStepTimerRef.current = setTimeout(() => {
          ignoredTranscriptRef.current = raw;
          stopListening();
          setLlaveCurpConfirmStep(true);
        }, silenceWait);
      }
      return;
    }

    if (nextActaStep === 'llave_domicilio') {
      if (voiceStepTimerRef.current) clearTimeout(voiceStepTimerRef.current);
      const hasEnd = /\b(listo|enviar|terminé|termine)\s*$/i.test(raw);
      const cleanVal = raw.replace(/\b(listo|enviar|terminé|termine)\s*$/i, '').trim();

      if (llaveDomStep === 'pais') {
        const paisVal = /^(?:s[ií]|m[eé]xico|mexico)$/i.test(cleanVal) ? 'México' : cleanVal.replace(/^(?:mi\s+pa[ií]s\s+es|vivo\s+en|es)\s+/i, '').trim();
        if (paisVal.length >= 2) {
          setLlavePais(paisVal);
          voiceStepTimerRef.current = setTimeout(() => {
            ignoredTranscriptRef.current = raw;
            stopListening();
            const next = editingDomField === 'pais' || (llaveCp && llaveCalle && llaveNumExt) ? 'confirm' : 'cp';
            setEditingDomField(null);
            setLlaveDomStep(next);
          }, hasEnd ? 250 : 900);
        }
        return;
      }

      if (llaveDomStep === 'cp') {
        const digits = cleanVal.replace(/\D/g, '');
        if (digits.length === 5) {
          setLlaveCp(digits);
          voiceStepTimerRef.current = setTimeout(() => {
            ignoredTranscriptRef.current = raw;
            stopListening();
            const next = editingDomField === 'cp' || (llaveCalle && llaveNumExt) ? 'confirm' : 'calle';
            setEditingDomField(null);
            setLlaveDomStep(next);
          }, hasEnd ? 250 : 700);
        } else if (cleanVal.length >= 2) {
          voiceStepTimerRef.current = setTimeout(() => {
            ignoredTranscriptRef.current = raw;
            stopListening();
            speak('Eso no corresponde a un código postal. Por favor dime tu código postal de 5 dígitos.', () => {
              if (sttSupported) startListening();
            });
          }, 1600);
        }
        return;
      }

      if (llaveDomStep === 'calle') {
        const calleVal = cleanVal.replace(/^(?:mi\s+calle\s+es|la\s+calle\s+es|calle|es)\s+/i, '').trim();
        if (calleVal.length >= 2) {
          setLlaveCalle(calleVal);
          voiceStepTimerRef.current = setTimeout(() => {
            ignoredTranscriptRef.current = raw;
            stopListening();
            const next = editingDomField === 'calle' || llaveNumExt ? 'confirm' : 'ext';
            setEditingDomField(null);
            setLlaveDomStep(next);
          }, hasEnd ? 250 : 1100);
        }
        return;
      }

      if (llaveDomStep === 'ext') {
        const candidateList = alternatives.length > 0 ? alternatives : [cleanVal];
        const extVal = candidateList.map(extractHouseNumber).find((v) => v.length >= 1) || '';
        if (extVal.length >= 1) {
          setLlaveNumExt(extVal);
          voiceStepTimerRef.current = setTimeout(() => {
            ignoredTranscriptRef.current = raw;
            stopListening();
            const next = editingDomField === 'ext' ? 'confirm' : 'int';
            setEditingDomField(null);
            setLlaveDomStep(next);
          }, hasEnd ? 250 : 800);
        } else if (cleanVal.length >= 2) {
          voiceStepTimerRef.current = setTimeout(() => {
            ignoredTranscriptRef.current = raw;
            stopListening();
            speak('Eso no corresponde a un número exterior. Por favor dime únicamente el número exterior de tu domicilio.', () => {
              if (sttSupported) startListening();
            });
          }, 2600);
        }
        return;
      }

      if (llaveDomStep === 'int') {
        const isEmptyInt = /\b(no tengo|ninguno|ninguna|sin\s+n[uú]mero|omitir|no\s+hay|^no$)\b/i.test(cleanVal);
        const candidateList = alternatives.length > 0 ? alternatives : [cleanVal];
        const intVal = isEmptyInt ? '' : (candidateList.map(extractHouseNumber).find((v) => v.length >= 1) || '');
        if (isEmptyInt || intVal.length >= 1) {
          setLlaveNumInt(intVal);
          voiceStepTimerRef.current = setTimeout(() => {
            ignoredTranscriptRef.current = raw;
            stopListening();
            setEditingDomField(null);
            setLlaveDomStep('confirm');
          }, hasEnd ? 250 : 800);
        } else if (cleanVal.length >= 2) {
          voiceStepTimerRef.current = setTimeout(() => {
            ignoredTranscriptRef.current = raw;
            stopListening();
            speak('Eso no corresponde a un número interior. Dime únicamente el número o di no tengo.', () => {
              if (sttSupported) startListening();
            });
          }, 2600);
        }
        return;
      }

      if (llaveDomStep === 'confirm') {
        if (/\b(pa[ií]s)\b/.test(low)) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          setEditingDomField('pais');
          setLlaveDomStep('pais');
        } else if (/\b(c[oó]digo\s+postal|cp)\b/.test(low)) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          setLlaveCp('');
          setEditingDomField('cp');
          setLlaveDomStep('cp');
        } else if (/\b(calle)\b/.test(low)) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          setLlaveCalle('');
          setEditingDomField('calle');
          setLlaveDomStep('calle');
        } else if (/\b(exterior)\b/.test(low)) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          setLlaveNumExt('');
          setEditingDomField('ext');
          setLlaveDomStep('ext');
        } else if (/\b(interior)\b/.test(low)) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          setLlaveNumInt('');
          setEditingDomField('int');
          setLlaveDomStep('int');
        } else if (isPositiveReply(low) && llaveCp.length === 5 && llaveCalle.trim() && llaveNumExt.trim()) {
          stopListening();
          handleSubmitLlaveDomicilio();
        }
        return;
      }
      return;
    }

    if (nextActaStep === 'llave_contacto') {
      if (voiceStepTimerRef.current) clearTimeout(voiceStepTimerRef.current);
      const hasEnd = /\b(listo|enviar|terminé|termine)\s*$/i.test(raw);
      const cleanVal = raw.replace(/\b(listo|enviar|terminé|termine)\s*$/i, '').trim();

      if (llaveContactoStep === 'telefono') {
        const digits = cleanVal.replace(/\D/g, '');
        if (digits.length === 10) {
          setLlaveTel(digits);
          voiceStepTimerRef.current = setTimeout(() => {
            ignoredTranscriptRef.current = raw;
            stopListening();
            const next = editingContactoField === 'telefono' || llaveCorreo ? 'confirm' : 'correo';
            setEditingContactoField(null);
            setLlaveContactoStep(next);
          }, hasEnd ? 250 : 700);
        } else if (cleanVal.length >= 2) {
          voiceStepTimerRef.current = setTimeout(() => {
            ignoredTranscriptRef.current = raw;
            stopListening();
            speak('Eso no corresponde a un número de celular válido. Por favor dime tu celular a 10 dígitos.', () => {
              if (sttSupported) startListening();
            });
          }, 1600);
        }
        return;
      }

      if (llaveContactoStep === 'correo') {
        const candidateList = alternatives.length > 0 ? alternatives : [cleanVal];
        const bestEmail = extractBestEmailFromAlternatives(candidateList);
        if (bestEmail) {
          setLlaveCorreo(bestEmail);
          voiceStepTimerRef.current = setTimeout(() => {
            ignoredTranscriptRef.current = raw;
            stopListening();
            setEditingContactoField(null);
            setLlaveContactoStep('confirm');
          }, hasEnd ? 250 : 900);
        } else if (cleanVal.length >= 3) {
          voiceStepTimerRef.current = setTimeout(() => {
            ignoredTranscriptRef.current = raw;
            stopListening();
            speak('Eso no corresponde a un correo electrónico válido. Por favor dime o escribe tu correo obligatorio.', () => {
              if (sttSupported) startListening();
            });
          }, 1600);
        }
        return;
      }

      if (llaveContactoStep === 'confirm') {
        if (/\b(tel[eé]fono|celular|n[uú]mero)\b/.test(low)) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          setLlaveTel('');
          setEditingContactoField('telefono');
          setLlaveContactoStep('telefono');
        } else if (/\b(correo|mail)\b/.test(low)) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          setLlaveCorreo('');
          setEditingContactoField('correo');
          setLlaveContactoStep('correo');
        } else if (isPositiveReply(low) && llaveTel.length === 10 && llaveCorreo.includes('@')) {
          stopListening();
          handleSubmitLlaveContacto();
        }
        return;
      }
      return;
    }

    if (nextActaStep === 'llave_password') {
      if (voiceStepTimerRef.current) clearTimeout(voiceStepTimerRef.current);
      if (llavePassConfirmStep) {
        if (isNegativeReply(low)) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          setLlavePassInput('');
          setLlavePassConfirmStep(false);
        } else if (isPositiveReply(low)) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          handleConfirmLlavePassword();
        }
        return;
      }
      const hasEnd = /\b(listo|enviar|terminé|termine)\s*$/i.test(raw);
      const cleanPass = parseDictatedPassword(raw);
      setLlavePassInput(cleanPass);
      const validPass =
        cleanPass.length >= 8 &&
        /[A-ZÁÉÍÓÚÑ]/.test(cleanPass) &&
        /[a-záéíóúñ]/.test(cleanPass) &&
        /\d/.test(cleanPass);
      if (validPass) {
        voiceStepTimerRef.current = setTimeout(() => {
          ignoredTranscriptRef.current = raw;
          stopListening();
          setLlavePassConfirmStep(true);
        }, hasEnd ? 250 : 1500);
      }
      return;
    }

    if (nextActaStep === 'llave_creada') {
      if (isPositiveReply(low)) {
        stopListening();
        onLlaveCreated?.();
      }
      return;
    }

    if (nextActaStep === 'aviso_privacidad') {
      if (isNegativeReply(low)) {
        stopListening();
        handleCloseForCorrection();
      } else if (isPositiveReply(low)) {
        stopListening();
        handleContinueActaPrivacy();
      }
      return;
    }

    if (nextActaStep === 'confirmar_datos') {
      if (showCorreccionInfo) {
        if (isPositiveReply(low) || /\b(cerrar|finalizar)\b/.test(low)) {
          stopListening();
          handleCloseForCorrection();
        }
        return;
      }

      if (!actaDatosConfirmados) {
        if (isNegativeReply(low)) {
          actaSpeechSeqRef.current += 1;
          setActiveActaField(null);
          stopListening();
          setShowCorreccionInfo(true);
        } else if (isPositiveReply(low)) {
          actaSpeechSeqRef.current += 1;
          setActiveActaField(null);
          stopListening();
          setActaPayStep('metodo');
          setActaDatosConfirmados(true);
        } else if (/\b(error|mal|corregir|corrección|no)\b/.test(low)) {
          actaSpeechSeqRef.current += 1;
          setActiveActaField(null);
          stopListening();
          setShowCorreccionInfo(true);
        } else if (/\b(escuchar|repetir|leer)\b/.test(low)) {
          stopListening();
          speakActaDataSequentially(actaDatos, () => {
            if (sttSupported) startListening();
          });
        }
        return;
      }

      // En el formulario de pago dentro de confirmar_datos: paso a paso automático
      if (voiceStepTimerRef.current) clearTimeout(voiceStepTimerRef.current);

      if (voiceTargetField === 'poblacion') {
        const cleanLoc = raw.replace(/^(?:mi\s+(?:poblaci[oó]n|localidad)\s+es|vivo\s+en|es)\s+/i, '').trim();
        const combined = voiceBaseTextRef.current ? `${voiceBaseTextRef.current} ${cleanLoc}`.trim() : cleanLoc;
        setActaPoblacion(combined);
        return;
      }
      if (voiceTargetField === 'rfc') {
        const rfcPart = normalizeSpelledRfc(raw);
        const combined = voiceBaseTextRef.current ? `${voiceBaseTextRef.current}${rfcPart}`.slice(0, 13) : rfcPart;
        setActaRfc(combined);
        return;
      }

      if (actaPayStep === 'metodo') {
        const nextAfterMetodo =
          editingPayField === 'metodo' || (actaPoblacion.trim() && actaRfc.trim().length >= 12)
            ? 'ready'
            : 'poblacion';
        const altTexts = (alternatives.length > 0 ? alternatives : [raw]).map((a) => a.toLowerCase());
        const wantsOnline = altTexts.some((t) =>
          /\b(l[ií]nea|internet|tarjeta|d[eé]bito|cr[eé]dito|visa|mastercard|digital)\b/.test(t)
        );
        const wantsVentanilla = altTexts.some((t) =>
          /\b(ventanilla|banco|tienda|oxxo|estado|efectivo|presencial|sucursal|formato|f[ií]sico|referencia)\b/.test(t)
        );
        if (wantsOnline) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          setActaMetodoPago('en_linea');
          setEditingPayField(null);
          setActaPayStep(nextAfterMetodo);
        } else if (wantsVentanilla) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          setActaMetodoPago('ventanilla');
          setEditingPayField(null);
          setActaPayStep(nextAfterMetodo);
        } else if (raw.length >= 2) {
          voiceStepTimerRef.current = setTimeout(() => {
            ignoredTranscriptRef.current = raw;
            stopListening();
            speak('Eso no corresponde a una forma de pago. Di en línea con tarjeta, o en ventanilla o banco.', () => {
              if (sttSupported && !isMicMutedRef.current) startListening();
            });
          }, 2600);
        }
        return;
      }

      if (actaPayStep === 'poblacion') {
        const hasEnd = /\b(listo|enviar|terminé|termine)\s*$/i.test(raw);
        const candidateList = alternatives.length > 0 ? alternatives : [raw];
        const cleanLoc = findBestLocalidadFromAlternatives(candidateList, actaDatos);
        const isOffTopicLoc =
          /^(?:facebook|youtube|tiktok|instagram|whatsapp|google|s[ií]|no|ok|hola|gracias|ayuda)$/i.test(cleanLoc) ||
          /\d/.test(cleanLoc);
        if (cleanLoc.length >= 2 && !isOffTopicLoc) {
          setActaPoblacion(cleanLoc);
          const nextAfterPoblacion =
            editingPayField === 'poblacion' || actaRfc.trim().length >= 12 ? 'ready' : 'rfc';
          voiceStepTimerRef.current = setTimeout(() => {
            ignoredTranscriptRef.current = raw;
            stopListening();
            setEditingPayField(null);
            setActaPayStep(nextAfterPoblacion);
          }, hasEnd ? 250 : 1100);
        } else if (raw.length >= 2) {
          voiceStepTimerRef.current = setTimeout(() => {
            ignoredTranscriptRef.current = raw;
            stopListening();
            speak('Eso no corresponde a una población o localidad. Dime el nombre de tu ciudad o municipio.', () => {
              if (sttSupported && !isMicMutedRef.current) startListening();
            });
          }, 1600);
        }
        return;
      }

      if (actaPayStep === 'rfc') {
        const hasEnd = /\b(listo|enviar|terminé|termine)\s*$/i.test(raw);
        const candidateList = alternatives.length > 0 ? alternatives : [raw];
        const curpPrefix = (actaDatos?.['CURP'] || '').slice(0, 10).toUpperCase();
        const rfcCandidates = candidateList
          .map((c) => normalizeSpelledRfc(c))
          .filter(Boolean);
        let rfcNorm = rfcCandidates[0] || '';
        let bestRfcScore = -1;
        for (const cand of rfcCandidates) {
          let score = cand.length;
          if (/^[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{2,3}$/.test(cand)) score += 30;
          if (curpPrefix.length === 10 && cand.startsWith(curpPrefix)) score += 40;
          if (score > bestRfcScore) {
            bestRfcScore = score;
            rfcNorm = cand;
          }
        }
        if (rfcNorm) {
          setActaRfc(rfcNorm);
        }
        if (rfcNorm.length >= 12 || hasEnd) {
          voiceStepTimerRef.current = setTimeout(() => {
            if (rfcNorm.length >= 12) {
              ignoredTranscriptRef.current = raw;
              stopListening();
              setEditingPayField(null);
              setActaPayStep('ready');
            }
          }, hasEnd ? 250 : rfcNorm.length >= 12 ? 1200 : 4500);
        }
        return;
      }

      if (actaPayStep === 'ready') {
        const altLows = (alternatives.length > 0 ? alternatives : [raw]).map((a) => a.toLowerCase());
        const wantsMetodo = altLows.some((t) =>
          /\b(pago|m[eé]todo|forma\s+de\s+pago|tarjeta|l[ií]nea|ventanilla|banco|tienda)\b/.test(t)
        );
        const wantsPoblacion = altLows.some((t) =>
          /\b(poblaci[oó]n|localidad|ciudad|municipio|lugar|pueblo|colonia)\b/.test(t)
        );
        const wantsRfc = altLows.some((t) => /\b(rfc|clave|homoclave)\b/.test(t));

        if (wantsMetodo && !wantsPoblacion && !wantsRfc) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          if (altLows.some((t) => /\b(l[ií]nea|tarjeta|internet)\b/.test(t))) {
            setActaMetodoPago('en_linea');
            lastSpokenKeyRef.current = '';
          } else if (altLows.some((t) => /\b(ventanilla|banco|tienda)\b/.test(t))) {
            setActaMetodoPago('ventanilla');
            lastSpokenKeyRef.current = '';
          } else {
            setEditingPayField('metodo');
            setActaPayStep('metodo');
          }
          return;
        }
        if (wantsPoblacion) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          setActaPoblacion('');
          setEditingPayField('poblacion');
          setActaPayStep('poblacion');
          return;
        }
        if (wantsRfc) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          setActaRfc('');
          setEditingPayField('rfc');
          setActaPayStep('rfc');
          return;
        }
        if (isNegativeReply(low) || /\b(cambiar|corregir|modificar|mal|error)\b/.test(low)) {
          voiceStepTimerRef.current = setTimeout(() => {
            ignoredTranscriptRef.current = raw;
            stopListening();
            speak('De acuerdo, ¿qué dato deseas cambiar: el método de pago, la población o el RFC?', () => {
              if (sttSupported && !isMicMutedRef.current) startListening();
            });
          }, 1200);
          return;
        }
        if (isPositiveReply(low) && actaPoblacion.trim() && actaRfc.trim().length >= 12) {
          stopListening();
          handleConfirmActaAndPay();
        }
        return;
      }
      return;
    }

    if (nextActaStep === 'confirmar_pago') {
      if (isNegativeReply(low)) {
        stopListening();
        handleCloseForCorrection();
      } else if (isPositiveReply(low)) {
        stopListening();
        handleFinalConfirmPago();
      }
      return;
    }

    if (needsEmailVerification) {
      if (nssGuideStep === 1) {
        if (/\b(siguiente|continuar|listo|ya|paso)\b/.test(low) || isPositiveReply(low)) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          setNssGuideStep(2);
        }
        return;
      }
      if (nssGuideStep === 2) {
        if (/\b(atras|atr[aá]s|regresar|anterior)\b/.test(low)) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          setNssGuideStep(1);
        } else if (/\b(siguiente|continuar|listo|ya|abrir|correo|paso)\b/.test(low) || isPositiveReply(low)) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          setNssGuideStep(3);
        }
        return;
      }
      if (nssGuideStep === 3) {
        if (/\b(atras|atr[aá]s|regresar|anterior)\b/.test(low)) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          setNssGuideStep(2);
        } else if (/\b(finalizar|terminar|cerrar|cancelar|descarg|listo)\b/.test(low) || isNegativeReply(low)) {
          stopListening();
          handleFinishProcedure();
        } else if (/\b(abrir|abre|correo|mail|buz[oó]n|gmail|outlook|hotmail|yahoo|aplicaci[oó]n|navegador|p[aá]gina)\b/.test(low) || isPositiveReply(low)) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          openEmailForNss();
          speak('Abriendo tu correo. Cuando termines de descargar tus documentos, presiona o di finalizar.', () => {
            if (sttSupported && !isMicMutedRef.current) startListening();
          });
        }
        return;
      }
      return;
    }

    if (needsImssToken) {
      if (imssCodeConfirmStep) {
        if (isPositiveReply(low) || /\b(enviar|confirmar|continuar|listo|adelante)\b/.test(low)) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          void handleSubmitImssToken();
        } else if (isNegativeReply(low) || /\b(corregir|cambiar|mal|error|otra)\b/.test(low)) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          setImssTokenInput('');
          setImssCodeConfirmStep(false);
        }
      } else {
        const digitWords: Record<string, string> = {
          cero: '0', uno: '1', una: '1', dos: '2', tres: '3', cuatro: '4',
          cinco: '5', seis: '6', siete: '7', ocho: '8', nueve: '9',
        };
        const normalizedWords = raw
          .toLowerCase()
          .split(/\s+/)
          .map((w) => digitWords[w] ?? w)
          .join('');
        const digitsOnly = normalizedWords.replace(/\D/g, '');
        if (digitsOnly.length === 6) {
          ignoredTranscriptRef.current = raw;
          stopListening();
          setImssTokenInput(digitsOnly);
          setImssCodeConfirmStep(true);
        } else if (digitsOnly.length > 0 && digitsOnly.length < 6) {
          setImssTokenInput(digitsOnly);
        }
      }
      return;
    }

    if (needsImssReportType) {
      if (/\b(detallad[oa]|completo)\b/.test(low)) {
        ignoredTranscriptRef.current = raw;
        handleChooseImssReportType('detallado');
      } else if (/\b(simple|sencill[oa]|b[aá]sic[oa])\b/.test(low)) {
        ignoredTranscriptRef.current = raw;
        handleChooseImssReportType('simple');
      }
      return;
    }

    // Pantalla final de descarga / finalizar
    if (/\b(descargar|comprobante|documento|pdf)\b/.test(low) || isPositiveReply(low)) {
      stopListening();
      handleDownloadPDF();
    } else if (/\b(finalizar|terminar)\b/.test(low) || isNegativeReply(low)) {
      stopListening();
      handleFinishProcedure();
    }
  }, [
    transcript, alternatives, isListening, isOpen, currentState, guideMode, nextActaStep,
    llaveCurpConfirmStep, llaveCurpInput, llaveDomStep, editingDomField,
    llavePais, llaveCp, llaveCalle, llaveNumExt, llaveNumInt,
    llaveContactoStep, editingContactoField, llaveTel, llaveCorreo,
    llavePassConfirmStep, llavePassInput,
    actaDatosConfirmados, actaPayStep, editingPayField, showCorreccionInfo,
    voiceTargetField, actaPoblacion, actaRfc, nssGuideStep, sttSupported,
  ]);

  useEffect(() => {
    if (!isOpen) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = prevOverflow;
    };
  }, [isOpen]);

  if (!isOpen) return null;

  const toggleVoiceForField = (field: 'confirm' | 'poblacion' | 'rfc') => {
    stopSpeaking();
    if (isListening && voiceTargetField === field) {
      stopListening();
      setVoiceTargetField(null);
      voiceBaseTextRef.current = '';
    } else {
      voiceBaseTextRef.current =
        field === 'poblacion' ? actaPoblacion.trim() : field === 'rfc' ? actaRfc.trim() : '';
      setVoiceTargetField(field);
      startListening();
    }
  };

  const executeLlaveCurpSubmit = async () => {
    const cleanCurp = llaveCurpInput.trim().toUpperCase();
    if (cleanCurp.length !== 18) return;
    const sessId = (rpaResult?.data?.session_id as string) || (rpaPayload?.session_id as string) || 'default_session';
    setCurrentState('connecting');
    try {
      const res = await executeRPAProcedure('/rpa/llave-mx/curp', {
        session_id: sessId,
        curp: cleanCurp,
      });
      setRpaResult(res);
      if (!res.success) {
        setErrorMsg(res.message || 'No se pudo validar tu CURP en Llave MX.');
        setCurrentState('error');
      } else {
        setCurrentState('success');
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Error al enviar CURP a Llave MX.');
      setCurrentState('error');
    }
  };

  const handleConfirmLlaveCurp = () => {
    if (llaveCurpInput.trim().length !== 18) return;
    if (!llaveCurpGuideShown) {
      stopSpeaking();
      stopListening();
      setLlaveCurpGuideShown(true);
      setGuideMode('llave_curp_captcha');
      setGuideCountdown(null);
      lastSpokenKeyRef.current = '';
      setCurrentState('pre_guide');
      return;
    }
    executeLlaveCurpSubmit();
  };

  const handleSubmitLlaveDomicilio = async () => {
    if (llaveCp.trim().length !== 5 || !llaveCalle.trim() || !llaveNumExt.trim()) return;
    const sessId = (rpaResult?.data?.session_id as string) || (rpaPayload?.session_id as string) || 'default_session';
    setCurrentState('connecting');
    try {
      const res = await executeRPAProcedure('/rpa/llave-mx/domicilio', {
        session_id: sessId,
        pais: llavePais.trim() || 'México',
        codigo_postal: llaveCp.trim(),
        calle: llaveCalle.trim(),
        num_exterior: llaveNumExt.trim(),
        num_interior: llaveNumInt.trim(),
      });
      setRpaResult(res);
      if (!res.success) {
        setErrorMsg(res.message || 'No se pudo completar el domicilio en Llave MX.');
        setCurrentState('error');
      } else {
        setCurrentState('success');
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Error al enviar domicilio a Llave MX.');
      setCurrentState('error');
    }
  };

  const handleSubmitLlaveContacto = async () => {
    if (llaveTel.trim().length !== 10 || !llaveCorreo.trim().includes('@')) return;
    const sessId = (rpaResult?.data?.session_id as string) || (rpaPayload?.session_id as string) || 'default_session';
    setCurrentState('connecting');
    try {
      const res = await executeRPAProcedure('/rpa/llave-mx/contacto', {
        session_id: sessId,
        telefono: llaveTel.trim(),
        correo: llaveCorreo.trim(),
      });
      setRpaResult(res);
      if (!res.success) {
        setErrorMsg(res.message || 'No se pudieron registrar los datos de contacto.');
        setCurrentState('error');
      } else {
        const contactErr = res.data?.contact_error as string | undefined;
        if (contactErr) {
          lastSpokenKeyRef.current = '';
          if (/correo|mail/i.test(contactErr)) {
            setLlaveCorreo('');
            setEditingContactoField('correo');
            setLlaveContactoStep('correo');
          } else {
            setLlaveTel('');
            setEditingContactoField('telefono');
            setLlaveContactoStep('telefono');
          }
        }
        setCurrentState('success');
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Error al enviar contacto a Llave MX.');
      setCurrentState('error');
    }
  };

  const executeLlavePasswordSubmit = async () => {
    const pwd = llavePassInput.trim();
    if (pwd.length < 8) return;
    const sessId = (rpaResult?.data?.session_id as string) || (rpaPayload?.session_id as string) || 'default_session';
    setLlavePassInput('');
    setCurrentState('connecting');
    try {
      const res = await executeRPAProcedure('/rpa/llave-mx/password', {
        session_id: sessId,
        password: pwd,
      });
      setRpaResult(res);
      if (!res.success) {
        setErrorMsg(res.message || 'No se pudo completar la creación de la cuenta Llave MX.');
        setCurrentState('error');
      } else {
        setCurrentState('success');
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Error al crear contraseña en Llave MX.');
      setCurrentState('error');
    }
  };

  const handleConfirmLlavePassword = () => {
    if (llavePassInput.trim().length < 8) return;
    if (!llaveFinalGuideShown) {
      stopSpeaking();
      stopListening();
      setLlaveFinalGuideShown(true);
      setGuideMode('llave_final_captcha');
      setGuideCountdown(null);
      lastSpokenKeyRef.current = '';
      setCurrentState('pre_guide');
      return;
    }
    executeLlavePasswordSubmit();
  };

  const handleSubmitCardPayment = async () => {
    const cleanNum = cardNumber.replace(/\D/g, '');
    if (cleanNum.length < 13 || !cardMonth || !cardYear || cardCvv.trim().length < 3 || !cardHolder.trim()) return;
    const sessId = (rpaResult?.data?.session_id as string) || (rpaPayload?.session_id as string) || 'default_session';

    const payload = {
      session_id: sessId,
      numero_tarjeta: cleanNum,
      mes_exp: cardMonth,
      anio_exp: cardYear,
      cvv: cardCvv.trim(),
      titular: cardHolder.trim(),
    };

    // Limpiar de inmediato los datos sensibles de la memoria del componente
    setCardNumber('');
    setCardMonth('');
    setCardYear('');
    setCardCvv('');
    setCardHolder('');

    setCurrentState('connecting');
    speak(
      'Ingresando los datos en el portal oficial. Cuando se abra la ventana, escribe las letras y números del captcha, presiona Enviar respuesta y después haz clic en el botón Pagar.'
    );
    try {
      const res = await executeRPAProcedure('/rpa/acta/pago/tarjeta', payload);
      setRpaResult(res);
      if (!res.success) {
        setErrorMsg(res.message || 'No se pudo completar el pago con tarjeta.');
        setCurrentState('error');
      } else {
        setCurrentState('success');
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Error al procesar el pago con tarjeta.');
      setCurrentState('error');
    }
  };

  const executeFinalConfirmPago = async () => {
    const sessId = (rpaResult?.data?.session_id as string) || (rpaPayload?.session_id as string) || 'default_session';
    setCurrentState('connecting');
    try {
      const res = await executeRPAProcedure('/rpa/acta/pago/confirmar', { session_id: sessId });
      setRpaResult(res);
      if (!res.success) {
        setErrorMsg(res.message || 'No se pudo confirmar el pago.');
        setCurrentState('error');
      } else {
        setCurrentState('success');
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Error al confirmar el pago.');
      setCurrentState('error');
    }
  };

  const handleFinalConfirmPago = () => {
    executeFinalConfirmPago();
  };

  const handleCloseForCorrection = async () => {
    const sessId = (rpaResult?.data?.session_id as string) || (rpaPayload?.session_id as string) || 'default_session';
    try {
      await executeRPAProcedure('/rpa/acta/cerrar', { session_id: sessId });
    } catch {
      // Cierre defensivo
    }
    handleFinishProcedure();
  };

  const executeActaPrivacy = async () => {
    const sessId = (rpaResult?.data?.session_id as string) || (rpaPayload?.session_id as string) || 'default_session';
    setCurrentState('connecting');
    try {
      const res = await executeRPAProcedure('/rpa/acta/privacidad', { session_id: sessId });
      setRpaResult(res);
      if (!res.success) {
        setErrorMsg(res.message || 'No se pudo completar el Aviso de Privacidad.');
        setCurrentState('error');
      } else {
        setCurrentState('success');
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Error en la etapa de Aviso de Privacidad.');
      setCurrentState('error');
    }
  };

  const handleContinueActaPrivacy = () => {
    if (!privacyGuideShown) {
      stopSpeaking();
      stopListening();
      setPrivacyGuideShown(true);
      setGuideMode('acta_privacy');
      setGuideCountdown(null);
      lastSpokenKeyRef.current = '';
      setCurrentState('pre_guide');
      return;
    }
    executeActaPrivacy();
  };

  const executeConfirmActaAndPay = async () => {
    if (!actaPoblacion.trim() || actaRfc.trim().length < 12) return;
    const sessId = (rpaResult?.data?.session_id as string) || (rpaPayload?.session_id as string) || 'default_session';
    setCurrentState('connecting');
    try {
      const res = await executeRPAProcedure('/rpa/acta/pago', {
        session_id: sessId,
        metodo_pago: actaMetodoPago,
        poblacion: actaPoblacion.trim(),
        rfc: actaRfc.trim().toUpperCase(),
      });
      setRpaResult(res);
      if (!res.success) {
        setErrorMsg(res.message || 'No se pudo completar el pago del Acta.');
        setCurrentState('error');
      } else {
        setCurrentState('success');
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Error al preparar el pago.');
      setCurrentState('error');
    }
  };

  const handleConfirmActaAndPay = () => {
    if (!actaPoblacion.trim() || actaRfc.trim().length < 12) return;
    if (!rfcCaptchaGuideShown) {
      stopSpeaking();
      stopListening();
      setRfcCaptchaGuideShown(true);
      setGuideMode('acta_rfc_captcha');
      setGuideCountdown(null);
      lastSpokenKeyRef.current = '';
      setCurrentState('pre_guide');
      return;
    }
    executeConfirmActaAndPay();
  };

  const handleToggleModalMicMute = () => {
    if (isMicMutedRef.current) {
      isMicMutedRef.current = false;
      setIsMicMuted(false);
      if (sttSupported) startListening();
    } else {
      isMicMutedRef.current = true;
      setIsMicMuted(true);
      if (voiceStepTimerRef.current) clearTimeout(voiceStepTimerRef.current);
      stopListening();
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="modal-status-title"
      className="fixed inset-0 z-50 flex items-start sm:items-center justify-center bg-black/75 p-4 backdrop-blur-md overflow-y-auto overscroll-contain animate-fadeIn"
    >
      <div className={`my-auto w-full ${currentState === 'connecting' && remoteViewImage ? 'max-w-3xl' : currentState === 'pre_guide' && guideMode === 'curp' ? 'max-w-2xl' : 'max-w-lg'} max-h-[90dvh] overflow-y-auto overscroll-contain rounded-3xl bg-white p-6 md:p-8 shadow-2xl border border-slate-200`}>
        {/* Cabecera Institucional */}
        <div className="border-b border-slate-200 pb-4 text-center">
          <span className="inline-block rounded-full bg-[#8A1538]/10 px-4 py-1 text-xs font-bold text-[#8A1538] uppercase tracking-wider">
            Ventanilla Digital gob.mx
          </span>
          <h2 id="modal-status-title" className="mt-2 text-2xl font-black text-slate-900">
            {procedureTitle}
          </h2>
          {sttSupported && (
            <div className="mt-3 flex flex-col items-center gap-1">
              <button
                type="button"
                onClick={handleToggleModalMicMute}
                aria-pressed={isMicMuted}
                aria-label={isMicMuted ? 'Reactivar micrófono' : 'Silenciar micrófono'}
                title={isMicMuted ? 'Reactivar micrófono' : 'Silenciar micrófono'}
                className={`h-14 w-14 rounded-full flex items-center justify-center transition-all duration-300 shadow-lg focus:outline-none focus:ring-4
                  ${isMicMuted
                    ? 'bg-emerald-600 text-white hover:bg-emerald-700 hover:scale-105 focus:ring-emerald-400/50 border-4 border-emerald-200'
                    : 'bg-rose-600 text-white hover:bg-rose-700 hover:scale-105 focus:ring-rose-400/50 border-4 border-rose-200'}`}
              >
                {isMicMuted ? (
                  <svg className="w-7 h-7" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M19 11a7 7 0 01-7 7m0 0a7 7 0 01-7-7m7 7v4m0 0H8m4 0h4m-4-8a3 3 0 01-3-3V5a3 3 0 116 0v6a3 3 0 01-3 3z" />
                  </svg>
                ) : (
                  <svg className="w-7 h-7" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M19 11a7 7 0 01-7 7m0 0a7 7 0 01-7-7m7 7v4m0 0H8m4 0h4M9 5a3 3 0 016 0v6a3 3 0 01-.53 1.71M9 9v2a3 3 0 004.76 2.43M3 3l18 18" />
                  </svg>
                )}
              </button>
              <span className="text-[11px] font-extrabold text-slate-700">
                {isMicMuted ? 'Activar' : 'Silenciar'}
              </span>
            </div>
          )}
        </div>

        {/* 0. Estado: Guía visual previa (CURP, Llave MX o Privacidad de Acta) */}
        {currentState === 'pre_guide' && (
          <div className="my-5 flex flex-col gap-4">
            <div className="text-center">
              <h3 className="mt-2 text-xl font-extrabold text-slate-900">
                {guideMode === 'llave_final_captcha'
                  ? 'Último paso: Crear tu Cuenta Llave MX'
                  : guideMode === 'llave_curp_captcha'
                    ? 'Validar CURP en Llave MX'
                    : guideMode === 'acta_rfc_captcha'
                      ? 'Verificación antes de descargar tu documento'
                      : guideMode === 'acta_payment_captcha'
                        ? 'Último paso: Verificación para tu comprobante'
                        : guideMode === 'acta_privacy'
                          ? 'Antes de continuar con tu Acta'
                          : guideMode === 'imss_constancia_captcha'
                            ? 'Antes de enviar tu constancia'
                            : guideMode === 'imss_captcha'
                              ? 'Antes de abrir el portal del IMSS'
                            : guideMode === 'nss_captcha'
                              ? 'Antes de abrir el portal del IMSS'
                            : guideMode === 'acta_login'
                            ? 'Antes de abrir Llave MX y tu Acta'
                            : 'Antes de abrir la página de la CURP'}
              </h3>
              <p className="mt-1 text-base text-slate-600">
                {guideMode === 'llave_final_captcha' || guideMode === 'llave_curp_captcha' || guideMode === 'acta_rfc_captcha' || guideMode === 'acta_payment_captcha' || guideMode === 'acta_login'
                  ? 'Cuando se abra la ventana del gobierno, realiza este paso para verificar que eres una persona:'
                  : guideMode === 'curp'
                    ? 'Cuando se abra la ventana del gobierno, sigue estos tres pasos en orden:'
                    : 'Cuando se abra la ventana del gobierno, presiona estos dos botones en orden:'}
              </p>
            </div>

            {guideMode === 'llave_final_captcha' ? (
              <div className="flex flex-col items-center rounded-2xl border-2 border-blue-200 bg-blue-50/70 p-5 text-center">
                <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-blue-700 text-sm font-bold text-white mb-3">
                  1
                </span>
                <div className="flex items-center justify-center rounded-xl bg-white p-3 shadow-sm border border-slate-200">
                  <img
                    src="/guides/acta-recaptcha.png"
                    alt="Casilla de verificación No soy un robot"
                    className="h-20 w-auto object-contain"
                  />
                </div>
                <p className="mt-3 text-base font-bold text-slate-900">
                  Haz clic dentro del cuadrito blanco de &ldquo;No soy un robot&rdquo;
                </p>
                <p className="mt-1 text-sm text-slate-700 leading-relaxed">
                  Tu contraseña ya fue ingresada. Al resolver el captcha (si salen imágenes, lee la indicación de arriba), GovAssist presionará <strong>Crear cuenta</strong> automáticamente.
                </p>
              </div>
            ) : guideMode === 'llave_curp_captcha' ? (
              <div className="flex flex-col items-center rounded-2xl border-2 border-blue-200 bg-blue-50/70 p-5 text-center">
                <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-blue-700 text-sm font-bold text-white mb-3">
                  1
                </span>
                <div className="flex items-center justify-center rounded-xl bg-white p-3 shadow-sm border border-slate-200">
                  <img
                    src="/guides/acta-recaptcha.png"
                    alt="Casilla de verificación No soy un robot"
                    className="h-20 w-auto object-contain"
                  />
                </div>
                <p className="mt-3 text-base font-bold text-slate-900">
                  Haz clic dentro del cuadrito blanco de &ldquo;No soy un robot&rdquo;
                </p>
                <p className="mt-1 text-sm text-slate-700 leading-relaxed">
                  Tu CURP ya está llena y aceptamos los términos. Resuelve el captcha (si salen imágenes, lee la indicación de arriba) y GovAssist presionará <strong>Validar CURP</strong> en automático.
                </p>
              </div>
            ) : guideMode === 'acta_rfc_captcha' ? (
              <div className="flex flex-col items-center rounded-2xl border-2 border-blue-200 bg-blue-50/70 p-5 text-center">
                <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-blue-700 text-sm font-bold text-white mb-3">
                  1
                </span>
                <div className="flex items-center justify-center rounded-xl bg-white p-3 shadow-sm border border-slate-200">
                  <img
                    src="/guides/acta-recaptcha.png"
                    alt="Casilla de verificación No soy un robot"
                    className="h-20 w-auto object-contain"
                  />
                </div>
                <p className="mt-3 text-base font-bold text-slate-900">
                  Haz clic dentro del cuadrito blanco de &ldquo;No soy un robot&rdquo;
                </p>
                <p className="mt-1 text-sm text-slate-700 leading-relaxed">
                  Si aparecen imágenes, <strong>lee la indicación de arriba</strong>, selecciona únicamente las que te pida y presiona <strong>Verificar</strong>. Al detectarlo, GovAssist dará clic en descargar documento automáticamente.
                </p>
              </div>
            ) : guideMode === 'acta_payment_captcha' ? (
              <div className="flex flex-col items-center rounded-2xl border-2 border-blue-200 bg-blue-50/70 p-5 text-center">
                <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-blue-700 text-sm font-bold text-white mb-3">
                  1
                </span>
                <div className="flex items-center justify-center rounded-xl bg-white p-3 shadow-sm border border-slate-200">
                  <img
                    src="/guides/acta-hcaptcha.png"
                    alt="Recuadro de verificación Soy humano con casilla blanca a la izquierda"
                    className="h-20 w-auto object-contain"
                  />
                </div>
                <p className="mt-3 text-base font-bold text-slate-900">
                  Haz clic dentro del cuadrito blanco a la izquierda de &ldquo;Soy humano&rdquo;
                </p>
                <p className="mt-1 text-sm text-slate-700 leading-relaxed">
                  Si aparecen imágenes, <strong>lee la indicación de arriba</strong>, selecciona únicamente las que te pida y presiona <strong>Verificar</strong>. Al finalizar, GovAssist descargará tu comprobante en automático.
                </p>
              </div>
            ) : guideMode === 'acta_privacy' ? (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div className="flex flex-col items-center rounded-2xl border-2 border-blue-200 bg-blue-50/70 p-4 text-center">
                  <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-blue-700 text-sm font-bold text-white mb-2">
                    1
                  </span>
                  <div className="flex h-20 items-center justify-center rounded-xl bg-white px-3 py-2 shadow-sm border border-slate-200">
                    <img
                      src="/guides/acta-recaptcha.png"
                      alt="Casilla de verificación No soy un robot"
                      className="h-14 w-auto object-contain"
                    />
                  </div>
                  <p className="mt-3 text-sm font-bold text-slate-900">
                    Primero: No soy un robot
                  </p>
                  <p className="mt-1 text-xs text-slate-700 leading-relaxed">
                    Haz clic en el cuadrito blanco. Si aparecen imágenes, <strong>lee la indicación de arriba</strong>, selecciona únicamente las que te pida y presiona <strong>Verificar</strong>.
                  </p>
                </div>

                <div className="flex flex-col items-center rounded-2xl border-2 border-[#8A1538]/30 bg-[#8A1538]/5 p-4 text-center">
                  <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-[#8A1538] text-sm font-bold text-white mb-2">
                    2
                  </span>
                  <div className="flex h-20 items-center justify-center rounded-xl bg-white px-3 py-2 shadow-sm border border-slate-200">
                    <img
                      src="/guides/acta-siguiente.png"
                      alt="Botón guinda que dice Siguiente"
                      className="h-12 w-auto object-contain"
                    />
                  </div>
                  <p className="mt-3 text-sm font-bold text-slate-900">
                    Después: Botón Siguiente
                  </p>
                  <p className="mt-1 text-xs text-slate-700 leading-relaxed">
                    Presiona el botón guinda que dice <strong>Siguiente</strong> para ver tus datos.
                  </p>
                </div>
              </div>
            ) : guideMode === 'imss_constancia_captcha' ? (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div className="flex flex-col items-center rounded-2xl border-2 border-amber-300 bg-amber-50/70 p-4 text-center">
                  <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-amber-600 text-sm font-bold text-white mb-2">
                    1
                  </span>
                  <div className="flex flex-col gap-2 w-full items-center justify-center rounded-xl bg-white px-2 py-2 shadow-sm border border-slate-200">
                    <img
                      src="/guides/imss-captcha.png"
                      alt="Imagen del código de verificación"
                      className="max-h-10 w-auto object-contain"
                    />
                    <img
                      src="/guides/imss-casilla.png"
                      alt="Espacio en blanco para escribir el código"
                      className="max-h-8 w-4/5 object-contain"
                    />
                  </div>
                  <p className="mt-3 text-sm font-bold text-slate-900">
                    Primero: Código de verificación
                  </p>
                  <p className="mt-1 text-xs text-slate-700 leading-relaxed">
                    Escribe el código que ves en la imagen dentro del espacio en blanco (respetando mayúsculas y minúsculas).
                  </p>
                </div>

                <div className="flex flex-col items-center rounded-2xl border-2 border-[#8A1538]/30 bg-[#8A1538]/5 p-4 text-center">
                  <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-[#8A1538] text-sm font-bold text-white mb-2">
                    2
                  </span>
                  <div className="flex h-20 items-center justify-center rounded-xl bg-white px-4 py-2 shadow-sm border border-slate-200">
                    <span className="rounded border-2 border-[#8A1538] bg-white px-4 py-2 text-sm font-bold text-[#8A1538]">
                      Enviar constancia
                    </span>
                  </div>
                  <p className="mt-3 text-sm font-bold text-slate-900">
                    Después: Enviar constancia
                  </p>
                  <p className="mt-1 text-xs text-slate-700 leading-relaxed">
                    GovAssist seleccionará tu <strong>reporte {selectedImssReportType}</strong>. Solo presiona <strong>Enviar constancia</strong>.
                  </p>
                </div>
              </div>
            ) : guideMode === 'imss_captcha' ? (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div className="flex flex-col items-center rounded-2xl border-2 border-amber-300 bg-amber-50/70 p-4 text-center">
                  <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-amber-600 text-sm font-bold text-white mb-2">
                    1
                  </span>
                  <div className="flex flex-col gap-2 w-full items-center justify-center rounded-xl bg-white px-2 py-2 shadow-sm border border-slate-200">
                    <img
                      src="/guides/imss-captcha.png"
                      alt="Imagen del captcha con letras y números"
                      className="max-h-10 w-auto object-contain"
                    />
                    <img
                      src="/guides/imss-casilla.png"
                      alt="Espacio en blanco para escribir el captcha"
                      className="max-h-8 w-4/5 object-contain"
                    />
                  </div>
                  <p className="mt-3 text-sm font-bold text-slate-900">
                    Primero: Escribe el captcha
                  </p>
                  <p className="mt-1 text-xs text-slate-700 leading-relaxed">
                    Coloca el texto que se muestra en la imagen dentro del espacio en blanco (respetando mayúsculas y minúsculas).
                  </p>
                </div>

                <div className="flex flex-col items-center rounded-2xl border-2 border-[#8A1538]/30 bg-[#8A1538]/5 p-4 text-center">
                  <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-[#8A1538] text-sm font-bold text-white mb-2">
                    2
                  </span>
                  <div className="flex h-20 items-center justify-center rounded-xl bg-white px-4 py-2 shadow-sm border border-slate-200">
                    <img
                      src="/guides/imss-continuar.png"
                      alt="Botón con borde guinda que dice Continuar"
                      className="h-12 w-auto object-contain"
                    />
                  </div>
                  <p className="mt-3 text-sm font-bold text-slate-900">
                    Después: Botón Continuar
                  </p>
                  <p className="mt-1 text-xs text-slate-700 leading-relaxed">
                    Una vez escrito el texto, haz clic en el botón <strong>Continuar</strong>.
                  </p>
                </div>
              </div>
            ) : guideMode === 'nss_captcha' ? (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div className="flex flex-col items-center rounded-2xl border-2 border-amber-300 bg-amber-50/70 p-4 text-center">
                  <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-amber-600 text-sm font-bold text-white mb-2">
                    1
                  </span>
                  <div className="flex h-20 w-full items-center justify-center rounded-xl bg-white px-2 py-2 shadow-sm border border-slate-200">
                    <img
                      src="/guides/nss-captcha.png"
                      alt="Imagen del captcha y casilla Captura al lado"
                      className="max-h-14 w-full object-contain"
                    />
                  </div>
                  <p className="mt-3 text-sm font-bold text-slate-900">
                    Primero: Casilla &ldquo;Captura&rdquo;
                  </p>
                  <p className="mt-1 text-xs text-slate-700 leading-relaxed">
                    Haz clic en la casilla <strong>Captura</strong> (a la derecha de la imagen) y escribe las letras y números que veas en pantalla.
                  </p>
                </div>

                <div className="flex flex-col items-center rounded-2xl border-2 border-[#8A1538]/30 bg-[#8A1538]/5 p-4 text-center">
                  <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-[#8A1538] text-sm font-bold text-white mb-2">
                    2
                  </span>
                  <div className="flex h-20 items-center justify-center rounded-xl bg-white px-4 py-2 shadow-sm border border-slate-200">
                    <img
                      src="/guides/nss-continuar.png"
                      alt="Botón con borde guinda que dice Continuar"
                      className="h-12 w-auto object-contain"
                    />
                  </div>
                  <p className="mt-3 text-sm font-bold text-slate-900">
                    Después: Botón Continuar
                  </p>
                  <p className="mt-1 text-xs text-slate-700 leading-relaxed">
                    Una vez escrito el texto, haz clic en el botón <strong>Continuar</strong>.
                  </p>
                </div>
              </div>
            ) : guideMode === 'acta_login' ? (
              <div className="flex flex-col items-center rounded-2xl border-2 border-teal-200 bg-teal-50/60 p-5 text-center">
                <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-teal-700 text-sm font-bold text-white mb-3">
                  1
                </span>
                <div className="flex items-center justify-center rounded-xl bg-white p-3 shadow-sm border border-slate-200">
                  <img
                    src="/guides/acta-hcaptcha.png"
                    alt="Recuadro de verificación Soy humano con casilla blanca a la izquierda"
                    className="h-20 w-auto object-contain"
                  />
                </div>
                <p className="mt-3 text-base font-bold text-slate-900">
                  Haz clic dentro del cuadrito blanco a la izquierda de &ldquo;Soy humano&rdquo;
                </p>
                <p className="mt-1 text-sm text-slate-700 leading-relaxed">
                  Si aparecen imágenes, <strong>lee la indicación de arriba</strong>, selecciona únicamente las que te pida y presiona <strong>Verificar</strong>.
                </p>
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div className="flex flex-col items-center rounded-2xl border-2 border-blue-200 bg-blue-50/70 p-4 text-center">
                  <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-blue-700 text-sm font-bold text-white mb-2">
                    1
                  </span>
                  <div className="flex h-20 items-center justify-center rounded-xl bg-white px-4 py-2 shadow-sm border border-slate-200">
                    <img
                      src="/guides/curp-captcha.png"
                      alt="Ícono de verificación con flechas azules y gris"
                      className="h-14 w-auto object-contain"
                    />
                  </div>
                  <p className="mt-3 text-sm font-bold text-slate-900">
                    Primero: Verificación
                  </p>
                  <p className="mt-1 text-xs text-slate-700 leading-relaxed">
                    Presiona este ícono de flechas azules (o la casilla &ldquo;No soy un robot&rdquo;).
                  </p>
                </div>

                <div className="flex flex-col items-center rounded-2xl border-2 border-[#8A1538]/30 bg-[#8A1538]/5 p-4 text-center">
                  <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-[#8A1538] text-sm font-bold text-white mb-2">
                    2
                  </span>
                  <div className="flex h-20 items-center justify-center rounded-xl bg-white px-4 py-2 shadow-sm border border-slate-200">
                    <img
                      src="/guides/curp-buscar.png"
                      alt="Botón guinda con lupa que dice Buscar"
                      className="h-12 w-auto object-contain"
                    />
                  </div>
                  <p className="mt-3 text-sm font-bold text-slate-900">
                    Después: Botón Buscar
                  </p>
                  <p className="mt-1 text-xs text-slate-700 leading-relaxed">
                    Presiona el botón guinda con la lupa que dice <strong>Buscar</strong>.
                  </p>
                </div>

                <div className="flex flex-col items-center rounded-2xl border-2 border-rose-300 bg-rose-50/70 p-4 text-center">
                  <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-rose-700 text-sm font-bold text-white mb-2">
                    3
                  </span>
                  <div className="flex h-20 w-full items-center justify-center rounded-xl bg-white px-2 py-2 shadow-sm border border-slate-200">
                    <img
                      src="/guides/curp-captcha-error.png"
                      alt="Recuadro rojo con mensaje Captcha inválido"
                      className="max-h-14 w-full object-contain"
                    />
                  </div>
                  <p className="mt-3 text-sm font-bold text-slate-900">
                    Si sale &ldquo;Captcha inválido&rdquo;
                  </p>
                  <p className="mt-1 text-xs text-slate-700 leading-relaxed">
                    Si aparece este aviso rojo, vuelve a presionar el botón <strong>Buscar</strong> una vez más.
                  </p>
                </div>
              </div>
            )}

            {guideCountdown !== null && (
              <p className="text-center text-sm font-semibold text-[#8A1538]" aria-live="polite">
                {guideMode === 'llave_final_captcha'
                  ? `Abriendo Llave MX para crear tu cuenta en ${guideCountdown} segundos...`
                  : guideMode === 'llave_curp_captcha'
                  ? `Abriendo Llave MX con tu CURP en ${guideCountdown} segundos...`
                  : guideMode === 'acta_rfc_captcha'
                  ? `Abriendo verificación de descarga en ${guideCountdown} segundos...`
                  : guideMode === 'acta_payment_captcha'
                    ? `Abriendo verificación del comprobante en ${guideCountdown} segundos...`
                    : guideMode === 'acta_privacy'
                      ? `Abriendo la verificación del Acta en ${guideCountdown} segundos...`
                      : guideMode === 'imss_constancia_captcha'
                        ? `Abriendo tu reporte ${selectedImssReportType} en ${guideCountdown} segundos...`
                        : guideMode === 'imss_captcha'
                          ? `Abriendo el portal de Semanas Cotizadas en ${guideCountdown} segundos...`
                        : guideMode === 'nss_captcha'
                          ? `Abriendo el portal del IMSS en ${guideCountdown} segundos...`
                        : guideMode === 'acta_login'
                        ? `Abriendo Llave MX en ${guideCountdown} segundos...`
                        : `Abriendo la página de la CURP en ${guideCountdown} segundos...`}
              </p>
            )}

            <div className="flex flex-col sm:flex-row gap-3 mt-1">
              <button
                type="button"
                onClick={handleStartProcedureNow}
                className="flex-1 rounded-2xl bg-[#8A1538] px-5 py-4 text-base font-bold text-white shadow-lg hover:bg-[#5a0c24] transition-all focus:outline-none focus:ring-4 focus:ring-[#8A1538]/40"
              >
                Entendido, abrir página ahora
              </button>
              <button
                type="button"
                onClick={() => {
                  setGuideCountdown(null);
                  lastSpokenKeyRef.current = '';
                  const repeatClickText = getRepeatGuideText(guideMode);
                  speak(
                    repeatClickText,
                    () => { if (sttSupported) startListening(); }
                  );
                }}
                className="rounded-2xl border border-slate-300 bg-slate-100 px-4 py-4 text-sm font-bold text-slate-800 hover:bg-slate-200 transition-all"
              >
                Necesito más tiempo
              </button>
            </div>
          </div>
        )}

        {/* 1. Estado: Conectando con gob.mx (con vista remota interactiva en producción) */}
        {currentState === 'connecting' && (
          remoteViewImage ? (
            <div className="my-4 flex flex-col gap-3">
              <p className="text-center text-xs font-bold text-[#8A1538]">
                Portal oficial en vivo: toca o haz clic directamente en el captcha o botón que necesites
              </p>
              <div
                ref={remoteContainerRef}
                className="overflow-hidden rounded-2xl border-2 border-[#8A1538]/40 bg-slate-100 shadow-md"
              >
                <img
                  src={remoteViewImage}
                  alt="Vista interactiva del portal oficial"
                  onClick={(e) => void handleRemoteImageClick(e)}
                  onTouchStart={handleRemoteTouchStart}
                  onTouchEnd={handleRemoteTouchEnd}
                  className="w-full h-auto cursor-pointer select-none touch-none"
                />
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="text"
                  value={remoteTextInput}
                  onChange={(e) => setRemoteTextInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      void handleRemoteSendText();
                    }
                  }}
                  placeholder="Si pide texto de captcha, escríbelo aquí..."
                  className="flex-1 min-w-[160px] rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-[#8A1538] focus:outline-none"
                />
                <button
                  type="button"
                  onClick={() => void handleRemoteSendText()}
                  disabled={!remoteTextInput}
                  className="rounded-xl bg-[#8A1538] px-3 py-2 text-xs font-bold text-white hover:bg-[#5a0c24] disabled:opacity-40"
                >
                  Enviar texto
                </button>
                <button
                  type="button"
                  onClick={() => void handleRemoteKey('Backspace')}
                  className="rounded-xl border border-slate-300 bg-white px-2.5 py-2 text-xs font-bold text-slate-700 hover:bg-slate-100"
                >
                  Borrar
                </button>
                <button
                  type="button"
                  onClick={() => void handleRemoteScroll(-260)}
                  className="rounded-xl border border-slate-300 bg-white px-2.5 py-2 text-xs font-bold text-slate-700 hover:bg-slate-100"
                >
                  Subir
                </button>
                <button
                  type="button"
                  onClick={() => void handleRemoteScroll(260)}
                  className="rounded-xl border border-slate-300 bg-white px-2.5 py-2 text-xs font-bold text-slate-700 hover:bg-slate-100"
                >
                  Bajar
                </button>
              </div>
            </div>
          ) : (
            <div className="my-8 flex flex-col items-center text-center">
              <div className="relative flex h-20 w-20 items-center justify-center">
                <div className="absolute h-full w-full animate-ping rounded-full bg-[#8A1538]/20" />
                <div className="h-16 w-16 animate-spin rounded-full border-4 border-[#8A1538] border-t-transparent" />
              </div>
              <h3 className="mt-6 text-xl font-bold text-slate-900">
                Conectando con el portal de gob.mx...
              </h3>
              <p className="mt-2 text-base text-slate-600 max-w-sm">
                Estamos ingresando tus datos validados en los servidores federales. Por favor, mantén esta ventana abierta.
              </p>
              <div className="mt-4 rounded-2xl border border-amber-300 bg-amber-50 p-4 text-left text-sm font-semibold text-amber-900">
                Importante: Cuando se abra la ventana de gob.mx, primero haz clic en la casilla del captcha (&ldquo;No soy un robot&rdquo;) y después haz clic en el botón &ldquo;Buscar&rdquo;.
              </div>
              {/* Disparador de emergencia para simular error de red si se desea probar */}
              <button
                type="button"
                onClick={() => setCurrentState('error')}
                className="mt-6 text-xs text-slate-400 hover:text-red-600 underline"
              >
                (Probar pantalla de error de conexión)
              </button>
            </div>
          )
        )}

        {/* 2. Estado: Error de Conexión */}
        {currentState === 'error' && (
          <div className="my-6 text-center animate-fadeIn">
            <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-2xl bg-red-100 text-red-700">
              <svg className="w-9 h-9" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
              </svg>
            </div>
            <h3 className="mt-4 text-xl font-bold text-slate-900">
              Intermitencia en el portal oficial
            </h3>
            <p className="mt-2 text-base text-slate-600">
              {errorMsg || 'El servicio de gob.mx no respondió en el tiempo esperado. Por favor reintenta la conexión.'}
            </p>
            <div className="mt-6 flex flex-col gap-3">
              <button
                type="button"
                onClick={handleRetry}
                className="flex min-h-[48px] w-full items-center justify-center rounded-2xl bg-[#8A1538] px-6 text-base font-bold text-white shadow-md hover:bg-[#5a0c24]"
              >
                Reintentar conexión
              </button>
              <button
                type="button"
                onClick={onClose}
                className="flex min-h-[48px] w-full items-center justify-center rounded-2xl border border-slate-300 bg-white px-6 text-base font-semibold text-slate-700 hover:bg-slate-50"
              >
                Cerrar ventana
              </button>
            </div>
          </div>
        )}

        {/* 4. Estado: Éxito y Consulta Concluida */}
        {currentState === 'success' && (
          <div className="my-6 text-center animate-fadeIn">
            <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-2xl bg-emerald-100 text-emerald-700">
              <svg className="w-9 h-9" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M5 13l4 4L19 7" />
              </svg>
            </div>
            <h3 className="mt-4 text-2xl font-black text-slate-900">
              {rpaResult?.procedure ? `¡${rpaResult.procedure} Listo!` : '¡Trámite Completado con Éxito!'}
            </h3>
            <p className="mt-2 text-base text-slate-600">
              {rpaResult?.message || 'Tu constancia oficial ha sido verificada y está lista para descarga.'}
            </p>
            <div className="mt-6 flex flex-col gap-3">
              {nextActaStep === 'aviso_privacidad' && (
                <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-left space-y-3">
                  <p className="text-xs font-bold uppercase tracking-wider text-[#8A1538]">
                    Aviso de privacidad simplificado
                  </p>
                  <p className="text-sm text-slate-700 leading-relaxed">
                    La recolección de datos personales se lleva a cabo a través del Registro Civil y RENAPO para buscar, generar, validar y obtener tu acta de nacimiento.
                  </p>
                  <button
                    type="button"
                    onClick={handleContinueActaPrivacy}
                    className="flex min-h-[50px] w-full items-center justify-center rounded-2xl bg-[#8A1538] px-6 text-base font-bold text-white shadow-lg hover:bg-[#5a0c24] active:scale-95 transition"
                  >
                    Aceptar Aviso de Privacidad Integral y continuar
                  </button>
                </div>
              )}

              {nextActaStep === 'confirmar_datos' && (
                <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-left space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <p className="text-xs font-bold uppercase tracking-wider text-[#8A1538]">
                      Verificación de datos del acta
                    </p>
                    {ttsSupported && (
                      <button
                        type="button"
                        onClick={() => speakActaDataSequentially(actaDatos)}
                        className="rounded-lg bg-[#003B5C] px-3 py-1 text-xs font-bold text-white hover:bg-[#002a42]"
                      >
                        Escuchar datos
                      </button>
                    )}
                  </div>

                  {actaDatos && Object.keys(actaDatos).length > 0 && (
                    <div className="max-h-52 overflow-y-auto rounded-xl border border-slate-200 bg-white p-3 text-xs space-y-1">
                      {Object.entries(actaDatos).map(([k, v]) => (
                        <div
                          key={k}
                          ref={(el) => { actaRowRefs.current[k] = el; }}
                          className={`flex justify-between gap-2 border-b border-slate-100 pb-1 transition-colors ${
                            activeActaField === k ? 'bg-amber-100/90 border-amber-300 rounded-lg px-2 py-1' : ''
                          }`}
                        >
                          <span className="font-bold text-slate-600">{k}:</span>
                          <span className="text-right font-semibold text-slate-900">{v}</span>
                        </div>
                      ))}
                    </div>
                  )}

                  {!actaDatosConfirmados && !showCorreccionInfo && (
                    <div className="flex flex-col gap-2 pt-1">
                      <button
                        type="button"
                        onClick={() => {
                          actaSpeechSeqRef.current += 1;
                          setActiveActaField(null);
                          setActaPayStep('metodo');
                          setActaDatosConfirmados(true);
                        }}
                        className="flex min-h-[48px] w-full items-center justify-center rounded-2xl bg-[#8A1538] px-4 text-base font-bold text-white shadow hover:bg-[#5a0c24] transition"
                      >
                        Sí, mis datos son correctos
                      </button>
                      <button
                        type="button"
                        onClick={() => setShowCorreccionInfo(true)}
                        className="flex min-h-[46px] w-full items-center justify-center rounded-2xl border border-amber-400 bg-amber-50 px-4 text-sm font-bold text-amber-900 hover:bg-amber-100 transition"
                      >
                        Mis datos tienen un error, solicitar corrección
                      </button>
                      {sttSupported && (
                        <button
                          type="button"
                          onClick={() => toggleVoiceForField('confirm')}
                          className={`flex min-h-[42px] w-full items-center justify-center rounded-xl text-sm font-bold transition ${
                            isListening && voiceTargetField === 'confirm'
                              ? 'bg-red-600 text-white animate-pulse'
                              : 'bg-[#003B5C] text-white hover:bg-[#002a42]'
                          }`}
                        >
                          {isListening && voiceTargetField === 'confirm' ? 'Escuchando respuesta...' : 'Responder con mi voz'}
                        </button>
                      )}
                    </div>
                  )}

                  {showCorreccionInfo && (
                    <div className="rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950 space-y-2">
                      <p className="font-black text-base">Resumen: Corrección de registro de acta</p>
                      <p>
                        Permite corregir errores de digitalización en el Sistema Nacional de Registro de Identidad.
                      </p>
                      <ul className="list-disc pl-5 space-y-1 text-xs">
                        <li><strong>Requisitos:</strong> Cuenta Llave MX, identificación oficial vigente y el acta a corregir en formato PDF, JPG o PNG.</li>
                        <li><strong>Pasos:</strong> Inicia sesión con Llave MX, ingresa los datos del titular y sube tu identificación y el acta.</li>
                        <li><strong>Tiempo de respuesta:</strong> 5 días hábiles.</li>
                        <li><strong>Documento que se obtiene:</strong> Confirmación digital de la corrección.</li>
                      </ul>
                      <button
                        type="button"
                        onClick={handleCloseForCorrection}
                        className="mt-2 flex min-h-[44px] w-full items-center justify-center rounded-xl bg-amber-700 px-4 text-sm font-bold text-white hover:bg-amber-800"
                      >
                        Entendido, cerrar este trámite
                      </button>
                    </div>
                  )}

                  {actaDatosConfirmados && (
                    <div className="space-y-3 pt-1">
                      <label className="block text-sm font-bold text-slate-700">
                        ¿Cómo deseas realizar el pago?
                      </label>
                      <select
                        value={actaMetodoPago}
                        onChange={(e) => {
                          setActaMetodoPago(e.target.value as 'ventanilla' | 'en_linea');
                          if (actaPayStep === 'metodo') setActaPayStep('poblacion');
                        }}
                        className={`w-full rounded-xl border bg-white p-3 text-sm font-medium text-slate-900 ${
                          actaPayStep === 'metodo' ? 'border-[#8A1538] ring-2 ring-[#8A1538]/30' : 'border-slate-300'
                        }`}
                      >
                        <option value="ventanilla">Formato de pago del estado en banco o tienda</option>
                        <option value="en_linea">Pago en línea con tarjeta Visa o Mastercard</option>
                      </select>
                      <label className="block text-sm font-bold text-slate-700">
                        Población o localidad obligatoria
                      </label>
                      <div className="flex gap-2">
                        <input
                          type="text"
                          value={actaPoblacion}
                          onChange={(e) => setActaPoblacion(e.target.value)}
                          placeholder="Ej. Calpulalpan"
                          className={`flex-1 rounded-xl border bg-white p-3 text-sm text-slate-900 ${
                            actaPayStep === 'poblacion' ? 'border-[#8A1538] ring-2 ring-[#8A1538]/30' : 'border-slate-300'
                          }`}
                        />
                        {sttSupported && (
                          <button
                            type="button"
                            onClick={() => toggleVoiceForField('poblacion')}
                            className={`px-3 rounded-xl text-xs font-bold text-white ${
                              isListening && voiceTargetField === 'poblacion' ? 'bg-red-600 animate-pulse' : 'bg-[#003B5C]'
                            }`}
                          >
                            {isListening && voiceTargetField === 'poblacion' ? 'Alto' : 'Voz'}
                          </button>
                        )}
                      </div>
                      <label className="block text-sm font-bold text-slate-700">
                        RFC obligatorio
                      </label>
                      <div className="flex gap-2">
                        <input
                          type="text"
                          value={actaRfc}
                          onChange={(e) => setActaRfc(e.target.value.toUpperCase())}
                          placeholder="Ej. SAPR0104166SA"
                          maxLength={13}
                          className={`flex-1 rounded-xl border bg-white p-3 text-sm uppercase text-slate-900 ${
                            actaPayStep === 'rfc' ? 'border-[#8A1538] ring-2 ring-[#8A1538]/30' : 'border-slate-300'
                          }`}
                        />
                        {sttSupported && (
                          <button
                            type="button"
                            onClick={() => toggleVoiceForField('rfc')}
                            className={`px-3 rounded-xl text-xs font-bold text-white ${
                              isListening && voiceTargetField === 'rfc' ? 'bg-red-600 animate-pulse' : 'bg-[#003B5C]'
                            }`}
                          >
                            {isListening && voiceTargetField === 'rfc' ? 'Alto' : 'Voz'}
                          </button>
                        )}
                      </div>
                      {actaPayStep === 'ready' && (
                        <div className="flex flex-wrap gap-2 pt-1">
                          <button
                            type="button"
                            onClick={() => {
                              stopSpeaking();
                              stopListening();
                              setEditingPayField('metodo');
                              setActaPayStep('metodo');
                            }}
                            className="flex-1 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-bold text-slate-700 hover:bg-slate-100"
                          >
                            Corregir pago
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              stopSpeaking();
                              stopListening();
                              setActaPoblacion('');
                              setEditingPayField('poblacion');
                              setActaPayStep('poblacion');
                            }}
                            className="flex-1 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-bold text-slate-700 hover:bg-slate-100"
                          >
                            Corregir población
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              stopSpeaking();
                              stopListening();
                              setActaRfc('');
                              setEditingPayField('rfc');
                              setActaPayStep('rfc');
                            }}
                            className="flex-1 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-bold text-slate-700 hover:bg-slate-100"
                          >
                            Corregir RFC
                          </button>
                        </div>
                      )}
                      <button
                        type="button"
                        disabled={!actaPoblacion.trim() || actaRfc.trim().length < 12}
                        onClick={handleConfirmActaAndPay}
                        className="flex min-h-[50px] w-full items-center justify-center rounded-2xl bg-[#8A1538] px-6 text-base font-bold text-white shadow-lg hover:bg-[#5a0c24] disabled:opacity-50 active:scale-95 transition"
                      >
                        Confirmar datos y continuar al pago
                      </button>
                    </div>
                  )}
                </div>
              )}

              {nextActaStep === 'confirmar_pago' && (
                <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-left space-y-3">
                  <p className="text-xs font-bold uppercase tracking-wider text-[#8A1538]">
                    Confirmación de pago
                  </p>
                  {pagoDatos && Object.keys(pagoDatos).length > 0 && (
                    <div className="rounded-xl border border-slate-200 bg-white p-3 text-sm space-y-2">
                      {Object.entries(pagoDatos).map(([k, v]) => (
                        <div key={k} className="flex justify-between gap-2 border-b border-slate-100 pb-1">
                          <span className="font-bold text-slate-600">{k}:</span>
                          <span className="text-right font-semibold text-slate-900">{v}</span>
                        </div>
                      ))}
                    </div>
                  )}
                  <div className="rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs font-semibold text-amber-900">
                    ¡Importante! Es indispensable conservar este folio de seguimiento para descargar el acta o hacer cualquier aclaración.
                  </div>
                  <button
                    type="button"
                    onClick={handleFinalConfirmPago}
                    className="flex min-h-[50px] w-full items-center justify-center rounded-2xl bg-[#8A1538] px-6 text-base font-bold text-white shadow-lg hover:bg-[#5a0c24] active:scale-95 transition"
                  >
                    Confirmar y generar comprobante
                  </button>
                </div>
              )}

              {nextActaStep === 'llave_pedir_curp' && (
                <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-left space-y-3">
                  <p className="text-xs font-bold uppercase tracking-wider text-[#8A1538]">
                    Paso 1: CURP para tu Cuenta Llave MX
                  </p>
                  {!llaveCurpConfirmStep ? (
                    <>
                      <label className="block text-sm font-bold text-slate-700">
                        Dicta o escribe tu CURP (18 caracteres):
                      </label>
                      <input
                        type="text"
                        maxLength={18}
                        value={llaveCurpInput}
                        onChange={(e) => setLlaveCurpInput(e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 18))}
                        placeholder="Ej. SAPR010416HHGNSFA4"
                        className="w-full rounded-xl border border-slate-300 bg-white p-3 text-base font-mono uppercase text-slate-900"
                      />
                      <button
                        type="button"
                        disabled={llaveCurpInput.trim().length !== 18}
                        onClick={() => setLlaveCurpConfirmStep(true)}
                        className="flex min-h-[48px] w-full items-center justify-center rounded-2xl bg-[#8A1538] px-6 text-base font-bold text-white shadow-lg hover:bg-[#5a0c24] disabled:opacity-50"
                      >
                        Continuar para confirmar CURP
                      </button>
                    </>
                  ) : (
                    <>
                      <div className="rounded-xl border border-blue-200 bg-blue-50 p-3 text-center">
                        <p className="text-xs font-bold text-blue-900 uppercase">¿Tu CURP es correcta?</p>
                        <p className="mt-1 text-lg font-black font-mono tracking-wider text-slate-900">
                          {llaveCurpInput}
                        </p>
                      </div>
                      <div className="flex gap-3">
                        <button
                          type="button"
                          onClick={handleConfirmLlaveCurp}
                          className="flex-1 min-h-[48px] rounded-2xl bg-emerald-700 px-4 text-base font-bold text-white shadow hover:bg-emerald-800"
                        >
                          Sí, es correcta
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setLlaveCurpInput('');
                            setLlaveCurpConfirmStep(false);
                          }}
                          className="flex-1 min-h-[48px] rounded-2xl bg-rose-700 px-4 text-base font-bold text-white shadow hover:bg-rose-800"
                        >
                          No, corregir
                        </button>
                      </div>
                    </>
                  )}
                </div>
              )}

              {nextActaStep === 'llave_domicilio' && (
                <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-left space-y-3">
                  <p className="text-xs font-bold uppercase tracking-wider text-[#8A1538]">
                    Paso 2: Domicilio para tu Cuenta Llave MX
                  </p>
                  <div className="space-y-2">
                    <label className="block text-xs font-bold text-slate-700">* País de residencia</label>
                    <input
                      type="text"
                      value={llavePais}
                      onChange={(e) => setLlavePais(e.target.value)}
                      className={`w-full rounded-xl border bg-white p-2.5 text-sm text-slate-900 ${
                        llaveDomStep === 'pais' ? 'border-[#8A1538] ring-2 ring-[#8A1538]/30' : 'border-slate-300'
                      }`}
                    />
                    <label className="block text-xs font-bold text-slate-700">* Código Postal (5 dígitos)</label>
                    <input
                      type="text"
                      inputMode="numeric"
                      maxLength={5}
                      value={llaveCp}
                      onChange={(e) => setLlaveCp(e.target.value.replace(/\D/g, '').slice(0, 5))}
                      placeholder="Ej. 90200"
                      className={`w-full rounded-xl border bg-white p-2.5 text-sm text-slate-900 ${
                        llaveDomStep === 'cp' ? 'border-[#8A1538] ring-2 ring-[#8A1538]/30' : 'border-slate-300'
                      }`}
                    />
                    <label className="block text-xs font-bold text-slate-700">* Calle</label>
                    <input
                      type="text"
                      value={llaveCalle}
                      onChange={(e) => setLlaveCalle(e.target.value)}
                      placeholder="Nombre de tu calle"
                      className={`w-full rounded-xl border bg-white p-2.5 text-sm text-slate-900 ${
                        llaveDomStep === 'calle' ? 'border-[#8A1538] ring-2 ring-[#8A1538]/30' : 'border-slate-300'
                      }`}
                    />
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="block text-xs font-bold text-slate-700 mb-1">* Número exterior</label>
                        <input
                          type="text"
                          value={llaveNumExt}
                          onChange={(e) => setLlaveNumExt(e.target.value)}
                          placeholder="Ej. 14"
                          className={`w-full rounded-xl border bg-white p-2.5 text-sm text-slate-900 ${
                            llaveDomStep === 'ext' ? 'border-[#8A1538] ring-2 ring-[#8A1538]/30' : 'border-slate-300'
                          }`}
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-bold text-slate-700 mb-1">Número interior (opcional)</label>
                        <input
                          type="text"
                          value={llaveNumInt}
                          onChange={(e) => setLlaveNumInt(e.target.value)}
                          placeholder="Opcional"
                          className={`w-full rounded-xl border bg-white p-2.5 text-sm text-slate-900 ${
                            llaveDomStep === 'int' ? 'border-[#8A1538] ring-2 ring-[#8A1538]/30' : 'border-slate-300'
                          }`}
                        />
                      </div>
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    <button type="button" onClick={() => { setEditingDomField('cp'); setLlaveDomStep('cp'); }} className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-bold text-slate-700">Corregir CP</button>
                    <button type="button" onClick={() => { setEditingDomField('calle'); setLlaveDomStep('calle'); }} className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-bold text-slate-700">Corregir calle</button>
                    <button type="button" onClick={() => { setEditingDomField('ext'); setLlaveDomStep('ext'); }} className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-bold text-slate-700">Corregir ext.</button>
                    <button type="button" onClick={() => { setEditingDomField('int'); setLlaveDomStep('int'); }} className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-bold text-slate-700">Corregir int.</button>
                  </div>
                  <button
                    type="button"
                    disabled={llaveCp.trim().length !== 5 || !llaveCalle.trim() || !llaveNumExt.trim()}
                    onClick={handleSubmitLlaveDomicilio}
                    className="flex min-h-[48px] w-full items-center justify-center rounded-2xl bg-[#8A1538] px-6 text-base font-bold text-white shadow-lg hover:bg-[#5a0c24] disabled:opacity-50"
                  >
                    Confirmar domicilio y continuar
                  </button>
                </div>
              )}

              {nextActaStep === 'llave_contacto' && (
                <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-left space-y-3">
                  <p className="text-xs font-bold uppercase tracking-wider text-[#8A1538]">
                    Paso 3: Teléfono y correo para tu Cuenta Llave MX
                  </p>
                  {llaveContactError && (
                    <div className="rounded-xl border border-red-300 bg-red-50 p-3 text-xs font-bold text-red-800">
                      {llaveContactError}
                    </div>
                  )}
                  <div className="space-y-2">
                    <label className="block text-xs font-bold text-slate-700">* Número de celular (10 dígitos)</label>
                    <input
                      type="tel"
                      inputMode="numeric"
                      maxLength={10}
                      value={llaveTel}
                      onChange={(e) => setLlaveTel(e.target.value.replace(/\D/g, '').slice(0, 10))}
                      placeholder="Ej. 2221234567"
                      className={`w-full rounded-xl border bg-white p-2.5 text-sm text-slate-900 ${
                        llaveContactoStep === 'telefono' ? 'border-[#8A1538] ring-2 ring-[#8A1538]/30' : 'border-slate-300'
                      }`}
                    />
                    <label className="block text-xs font-bold text-slate-700">* Correo electrónico</label>
                    <input
                      type="email"
                      value={llaveCorreo}
                      onChange={(e) => setLlaveCorreo(e.target.value)}
                      placeholder="Ej. correo@ejemplo.com"
                      className={`w-full rounded-xl border bg-white p-2.5 text-sm text-slate-900 ${
                        llaveContactoStep === 'correo' ? 'border-[#8A1538] ring-2 ring-[#8A1538]/30' : 'border-slate-300'
                      }`}
                    />
                  </div>
                  <div className="flex gap-2">
                    <button type="button" onClick={() => { setLlaveTel(''); setEditingContactoField('telefono'); setLlaveContactoStep('telefono'); }} className="flex-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-bold text-slate-700">Corregir celular</button>
                    <button type="button" onClick={() => { setLlaveCorreo(''); setEditingContactoField('correo'); setLlaveContactoStep('correo'); }} className="flex-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-bold text-slate-700">Corregir correo</button>
                  </div>
                  <button
                    type="button"
                    disabled={llaveTel.trim().length !== 10 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(llaveCorreo.trim())}
                    onClick={handleSubmitLlaveContacto}
                    className="flex min-h-[48px] w-full items-center justify-center rounded-2xl bg-[#8A1538] px-6 text-base font-bold text-white shadow-lg hover:bg-[#5a0c24] disabled:opacity-50"
                  >
                    Confirmar datos de contacto y continuar
                  </button>
                </div>
              )}

              {nextActaStep === 'llave_password' && (
                <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-left space-y-3">
                  <p className="text-xs font-bold uppercase tracking-wider text-[#8A1538]">
                    Paso 4: Crea tu contraseña de Llave MX
                  </p>
                  {!llavePassConfirmStep ? (
                    <>
                      <label className="block text-sm font-bold text-slate-700">
                        Contraseña nueva:
                      </label>
                      <input
                        type="text"
                        autoComplete="off"
                        value={llavePassInput}
                        onChange={(e) => setLlavePassInput(e.target.value)}
                        placeholder="Mínimo 8 caracteres"
                        className="w-full rounded-xl border border-slate-300 bg-white p-3 text-base font-mono text-slate-900"
                      />
                      <p className="text-[11px] text-slate-600">
                        Dictado por voz: di letra + <strong>mayúscula</strong>/<strong>minúscula</strong>, <strong>espacio</strong>, números o símbolos (<strong>arroba</strong>, <strong>punto</strong>, <strong>guion</strong>, <strong>gato</strong>).
                      </p>
                      <ul className="text-xs space-y-1">
                        <li className={llavePassInput.length >= 8 ? 'text-emerald-700 font-bold' : 'text-slate-600'}>
                          {llavePassInput.length >= 8 ? '✓' : '○'} Al menos 8 caracteres
                        </li>
                        <li className={/[A-ZÁÉÍÓÚÑ]/.test(llavePassInput) ? 'text-emerald-700 font-bold' : 'text-slate-600'}>
                          {/[A-ZÁÉÍÓÚÑ]/.test(llavePassInput) ? '✓' : '○'} Al menos 1 mayúscula
                        </li>
                        <li className={/[a-záéíóúñ]/.test(llavePassInput) ? 'text-emerald-700 font-bold' : 'text-slate-600'}>
                          {/[a-záéíóúñ]/.test(llavePassInput) ? '✓' : '○'} Al menos 1 minúscula
                        </li>
                        <li className={/\d/.test(llavePassInput) ? 'text-emerald-700 font-bold' : 'text-slate-600'}>
                          {/\d/.test(llavePassInput) ? '✓' : '○'} Al menos 1 número
                        </li>
                      </ul>
                      <button
                        type="button"
                        disabled={
                          llavePassInput.length < 8 ||
                          !/[A-ZÁÉÍÓÚÑ]/.test(llavePassInput) ||
                          !/[a-záéíóúñ]/.test(llavePassInput) ||
                          !/\d/.test(llavePassInput)
                        }
                        onClick={() => setLlavePassConfirmStep(true)}
                        className="flex min-h-[48px] w-full items-center justify-center rounded-2xl bg-[#8A1538] px-6 text-base font-bold text-white shadow-lg hover:bg-[#5a0c24] disabled:opacity-50"
                      >
                        Continuar para confirmar contraseña
                      </button>
                    </>
                  ) : (
                    <>
                      <div className="rounded-xl border border-blue-200 bg-blue-50 p-3 text-center">
                        <p className="text-xs font-bold text-blue-900 uppercase">¿Tu contraseña es correcta?</p>
                        <p className="mt-1 text-lg font-black font-mono text-slate-900">{llavePassInput}</p>
                      </div>
                      <div className="flex gap-3">
                        <button
                          type="button"
                          onClick={handleConfirmLlavePassword}
                          className="flex-1 min-h-[48px] rounded-2xl bg-emerald-700 px-4 text-base font-bold text-white shadow hover:bg-emerald-800"
                        >
                          Sí, continuar al captcha
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setLlavePassInput('');
                            setLlavePassConfirmStep(false);
                          }}
                          className="flex-1 min-h-[48px] rounded-2xl bg-rose-700 px-4 text-base font-bold text-white shadow hover:bg-rose-800"
                        >
                          No, corregir
                        </button>
                      </div>
                    </>
                  )}
                </div>
              )}

              {nextActaStep === 'llave_creada' && (
                <div className="rounded-2xl border border-emerald-200 bg-emerald-50 p-4 text-center space-y-3">
                  <p className="text-sm font-bold text-emerald-900">
                    ¡Tu Cuenta Llave MX está lista! Ahora regresa al inicio para iniciar sesión y obtener tu Acta de Nacimiento.
                  </p>
                  <button
                    type="button"
                    onClick={() => onLlaveCreated?.()}
                    className="flex min-h-[50px] w-full items-center justify-center rounded-2xl bg-[#8A1538] px-6 text-base font-bold text-white shadow-lg hover:bg-[#5a0c24]"
                  >
                    Continuar con mi Acta de Nacimiento
                  </button>
                </div>
              )}

              {nextActaStep === 'datos_tarjeta' && (
                <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-left space-y-3">
                  <p className="text-xs font-bold uppercase tracking-wider text-[#8A1538]">
                    Pago en línea con tarjeta (VISA / Mastercard)
                  </p>
                  <div className="rounded-xl border border-emerald-300 bg-emerald-50 p-3 text-xs font-semibold text-emerald-900">
                    Privacidad garantizada: Ninguno de los datos de tu tarjeta se guarda o almacena de ninguna manera; solo se usan en este instante en el portal oficial.
                  </div>
                  <div className="space-y-2">
                    <label className="block text-xs font-bold text-slate-700">Número de tarjeta</label>
                    <input
                      type="text"
                      inputMode="numeric"
                      autoComplete="off"
                      value={cardNumber}
                      onChange={(e) => setCardNumber(e.target.value.replace(/[^\d\s]/g, '').slice(0, 19))}
                      placeholder="1234 1234 1234 1234"
                      className="w-full rounded-xl border border-slate-300 bg-white p-3 text-sm text-slate-900"
                    />
                    <div className="grid grid-cols-3 gap-2">
                      <div>
                        <label className="block text-xs font-bold text-slate-700 mb-1">Mes</label>
                        <select
                          value={cardMonth}
                          onChange={(e) => setCardMonth(e.target.value)}
                          className="w-full rounded-xl border border-slate-300 bg-white p-2.5 text-sm text-slate-900"
                        >
                          <option value="">Mes</option>
                          {Array.from({ length: 12 }, (_, i) => String(i + 1).padStart(2, '0')).map((m) => (
                            <option key={m} value={m}>{m}</option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="block text-xs font-bold text-slate-700 mb-1">Año</label>
                        <select
                          value={cardYear}
                          onChange={(e) => setCardYear(e.target.value)}
                          className="w-full rounded-xl border border-slate-300 bg-white p-2.5 text-sm text-slate-900"
                        >
                          <option value="">Año</option>
                          {Array.from({ length: 12 }, (_, i) => String(new Date().getFullYear() + i)).map((y) => (
                            <option key={y} value={y}>{y}</option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="block text-xs font-bold text-slate-700 mb-1">CVV/CVV2</label>
                        <input
                          type="password"
                          inputMode="numeric"
                          autoComplete="off"
                          maxLength={4}
                          value={cardCvv}
                          onChange={(e) => setCardCvv(e.target.value.replace(/\D/g, '').slice(0, 4))}
                          placeholder="123"
                          className="w-full rounded-xl border border-slate-300 bg-white p-2.5 text-sm text-slate-900"
                        />
                      </div>
                    </div>
                    <label className="block text-xs font-bold text-slate-700">Nombre del titular de la tarjeta</label>
                    <input
                      type="text"
                      autoComplete="off"
                      value={cardHolder}
                      onChange={(e) => setCardHolder(e.target.value)}
                      placeholder="Como aparece en la tarjeta"
                      className="w-full rounded-xl border border-slate-300 bg-white p-3 text-sm text-slate-900"
                    />
                  </div>
                  <div className="rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs font-semibold text-amber-900">
                    Al enviar, se abrirá la ventana del banco para que escribas las letras y números del captcha, presiones <strong>Enviar respuesta</strong> y después hagas clic en <strong>Pagar</strong>.
                  </div>
                  <button
                    type="button"
                    disabled={
                      cardNumber.replace(/\D/g, '').length < 13 ||
                      !cardMonth ||
                      !cardYear ||
                      cardCvv.trim().length < 3 ||
                      cardHolder.trim().length < 2
                    }
                    onClick={handleSubmitCardPayment}
                    className="flex min-h-[50px] w-full items-center justify-center rounded-2xl bg-[#8A1538] px-6 text-base font-bold text-white shadow-lg hover:bg-[#5a0c24] disabled:opacity-50 active:scale-95 transition"
                  >
                    Enviar datos y resolver captcha de pago
                  </button>
                </div>
              )}

              {needsImssToken && (
                <div className="rounded-2xl border border-amber-300 bg-amber-50/70 p-4 text-left space-y-3">
                  <p className="text-xs font-bold uppercase tracking-wider text-amber-900">
                    Número de verificación SMS (IMSS)
                  </p>
                  {!imssCodeConfirmStep ? (
                    <>
                      <p className="text-sm text-slate-800 leading-relaxed">
                        Ingresa o dicta el número de <strong>6 dígitos</strong> que se envió a tu teléfono celular
                        {rpaResult?.data?.telefono ? ` (${String(rpaResult.data.telefono)})` : ''}:
                      </p>
                      {Boolean(rpaResult?.data?.token_error) && (
                        <div className="rounded-xl border border-rose-300 bg-rose-50 p-2.5 text-xs font-semibold text-rose-800">
                          El número anterior no coincidió. Revisa tu mensaje de texto e inténtalo de nuevo.
                        </div>
                      )}
                      <input
                        type="text"
                        inputMode="numeric"
                        maxLength={6}
                        value={imssTokenInput}
                        onChange={(e) => setImssTokenInput(e.target.value.replace(/\D/g, '').slice(0, 6))}
                        placeholder="6 dígitos (ej. 863095)"
                        className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-center text-lg font-bold tracking-widest text-slate-900 focus:border-[#8A1538] focus:outline-none"
                      />
                      <button
                        type="button"
                        disabled={!/^\d{6}$/.test(imssTokenInput.trim())}
                        onClick={() => setImssCodeConfirmStep(true)}
                        className="flex min-h-[48px] w-full items-center justify-center rounded-xl bg-[#8A1538] px-4 text-base font-bold text-white shadow hover:bg-[#5a0c24] disabled:opacity-50 transition"
                      >
                        Continuar ({imssTokenInput.length}/6 dígitos)
                      </button>
                    </>
                  ) : (
                    <>
                      <div className="rounded-xl border border-blue-200 bg-blue-50 p-3 text-center">
                        <p className="text-xs font-bold text-blue-900 uppercase">¿Es correcto este número?</p>
                        <p className="mt-1 text-xl font-black tracking-widest font-mono text-slate-900">{imssTokenInput}</p>
                      </div>
                      <div className="flex gap-3">
                        <button
                          type="button"
                          disabled={isSubmittingImssToken}
                          onClick={handleSubmitImssToken}
                          className="flex-1 min-h-[48px] rounded-2xl bg-emerald-700 px-4 text-base font-bold text-white shadow hover:bg-emerald-800 disabled:opacity-50"
                        >
                          {isSubmittingImssToken ? 'Validando...' : 'Sí, es correcto'}
                        </button>
                        <button
                          type="button"
                          disabled={isSubmittingImssToken}
                          onClick={() => {
                            setImssTokenInput('');
                            setImssCodeConfirmStep(false);
                          }}
                          className="flex-1 min-h-[48px] rounded-2xl bg-rose-700 px-4 text-base font-bold text-white shadow hover:bg-rose-800 disabled:opacity-50"
                        >
                          No, corregir
                        </button>
                      </div>
                    </>
                  )}
                </div>
              )}

              {needsImssReportType && (
                <div className="rounded-2xl border border-emerald-300 bg-emerald-50/70 p-4 text-left space-y-3">
                  <p className="text-xs font-bold uppercase tracking-wider text-emerald-900">
                    Tipo de Constancia de Semanas Cotizadas
                  </p>
                  <p className="text-sm text-slate-800 leading-relaxed">
                    Elige cómo deseas descargar tu constancia:
                  </p>
                  <div className="flex flex-col sm:flex-row gap-3">
                    <button
                      type="button"
                      onClick={() => handleChooseImssReportType('simple')}
                      className="flex-1 min-h-[50px] rounded-2xl bg-[#003B5C] px-4 text-base font-bold text-white shadow hover:bg-[#002a42] transition"
                    >
                      Reporte simple
                    </button>
                    <button
                      type="button"
                      onClick={() => handleChooseImssReportType('detallado')}
                      className="flex-1 min-h-[50px] rounded-2xl bg-[#8A1538] px-4 text-base font-bold text-white shadow hover:bg-[#5a0c24] transition"
                    >
                      Reporte detallado
                    </button>
                  </div>
                </div>
              )}

              {needsEmailVerification && (
                <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-left space-y-3">
                  {nssGuideStep === 1 ? (
                    <>
                      <div className="rounded-xl border border-blue-200 bg-blue-50/80 p-3 space-y-2.5">
                        <p className="text-xs font-bold uppercase tracking-wider text-blue-900">
                          Paso 1: Correo que te envió el IMSS
                        </p>
                        <p className="text-xs text-slate-700 leading-relaxed">
                          Busca en tu bandeja (o en correo no deseado) un mensaje de <strong>serviciosdigitales</strong> como este:
                        </p>
                        <div className="rounded-lg bg-white p-1.5 border border-slate-200 shadow-sm">
                          <img
                            src="/guides/nss-correo-bandeja.png"
                            alt="Ejemplo de correo recibido de serviciosdigitales en la bandeja de entrada"
                            className="w-full h-auto rounded object-contain"
                          />
                        </div>
                        <p className="text-xs text-slate-700 leading-relaxed">
                          Ábrelo y haz clic (o toca) en la liga azul <strong>&ldquo;Solicitud de Asignación o Localización de NSS&rdquo;</strong>:
                        </p>
                        <div className="rounded-lg bg-white p-1.5 border border-slate-200 shadow-sm">
                          <img
                            src="/guides/nss-correo-liga.png"
                            alt="Ejemplo del correo abierto mostrando la liga azul Solicitud de Asignación o Localización de NSS"
                            className="w-full max-h-48 rounded object-contain"
                          />
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => setNssGuideStep(2)}
                        className="flex min-h-[48px] w-full items-center justify-center rounded-xl bg-[#8A1538] px-4 text-base font-bold text-white shadow hover:bg-[#5a0c24] transition"
                      >
                        Siguiente: Cómo descargar mis documentos
                      </button>
                    </>
                  ) : nssGuideStep === 2 ? (
                    <>
                      <div className="rounded-xl border border-emerald-200 bg-emerald-50/80 p-4 space-y-3 text-center">
                        <p className="text-xs font-bold uppercase tracking-wider text-emerald-900">
                          Paso 2: Descarga tu NSS y tu Tarjeta
                        </p>
                        <p className="text-sm text-slate-800 leading-relaxed">
                          Una vez que abras la liga del correo como se explicó en el paso anterior, verás una tabla con tus documentos. Presiona este ícono en cada fila para descargar tu <strong>Número de Seguridad Social</strong> y tu <strong>Tarjeta de NSS</strong>:
                        </p>
                        <div className="mx-auto inline-flex items-center justify-center rounded-xl bg-white p-4 border border-slate-200 shadow-sm">
                          <img
                            src="/guides/nss-icono-descarga.png"
                            alt="Ícono de flecha hacia abajo para descargar documentos del NSS"
                            className="h-16 w-16 object-contain"
                          />
                        </div>
                      </div>
                      <div className="flex gap-2">
                        <button
                          type="button"
                          onClick={() => setNssGuideStep(1)}
                          className="rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm font-bold text-slate-700 hover:bg-slate-100 transition"
                        >
                          Anterior
                        </button>
                        <button
                          type="button"
                          onClick={() => setNssGuideStep(3)}
                          className="flex-1 min-h-[48px] rounded-xl bg-[#8A1538] px-4 text-base font-bold text-white shadow hover:bg-[#5a0c24] transition"
                        >
                          Siguiente: Abrir mi correo
                        </button>
                      </div>
                    </>
                  ) : (
                    <>
                      <div className="rounded-xl border border-blue-200 bg-blue-50/80 p-4 space-y-2 text-center">
                        <p className="text-xs font-bold uppercase tracking-wider text-blue-900">
                          Paso 3: Confirmación para abrir tu correo
                        </p>
                        <p className="text-sm text-slate-800 leading-relaxed">
                          {isMobileDevice()
                            ? '¿Confirmas que deseas abrir tu aplicación de correo en este dispositivo para buscar el mensaje del IMSS?'
                            : '¿Confirmas que deseas abrir tu correo en el navegador para buscar el mensaje del IMSS?'}
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={() => {
                          openEmailForNss();
                        }}
                        className="flex min-h-[48px] w-full items-center justify-center rounded-xl bg-[#003B5C] px-4 text-base font-bold text-white shadow hover:bg-[#002a42] transition"
                      >
                        {isMobileDevice() ? 'Sí, abrir aplicación de correo' : 'Sí, abrir mi correo en el navegador'}
                      </button>
                      <div className="flex gap-2">
                        <button
                          type="button"
                          onClick={() => setNssGuideStep(2)}
                          className="rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm font-bold text-slate-700 hover:bg-slate-100 transition"
                        >
                          Anterior
                        </button>
                        <button
                          type="button"
                          onClick={handleFinishProcedure}
                          className="flex-1 min-h-[48px] rounded-xl bg-emerald-700 px-4 text-base font-bold text-white shadow hover:bg-emerald-800 transition"
                        >
                          Ya los descargué · Finalizar trámite
                        </button>
                      </div>
                    </>
                  )}
                </div>
              )}

              {rpaResult?.download_urls && rpaResult.download_urls.length > 1 ? (
                rpaResult.download_urls.map((urlItem, idx) => (
                  <button
                    key={urlItem}
                    type="button"
                    onClick={() => handleDownloadUrl(urlItem)}
                    className="flex min-h-[50px] w-full items-center justify-center rounded-2xl bg-[#8A1538] px-6 text-lg font-bold text-white shadow-lg hover:bg-[#5a0c24] active:scale-95 transition"
                  >
                    {idx === 0 ? 'Descargar Tarjeta NSS (PDF 1)' : `Descargar Comprobante NSS (PDF ${idx + 1})`}
                  </button>
                ))
              ) : rpaResult?.download_url ? (
                <button
                  type="button"
                  onClick={handleDownloadPDF}
                  className="flex min-h-[50px] w-full items-center justify-center rounded-2xl bg-[#8A1538] px-6 text-lg font-bold text-white shadow-lg hover:bg-[#5a0c24] active:scale-95 transition"
                >
                  Descargar Documento Oficial (PDF)
                </button>
              ) : null}
              {!needsImssToken && !needsImssReportType && (
                <button
                  type="button"
                  onClick={handleFinishProcedure}
                  className="text-sm font-semibold text-slate-500 hover:text-slate-800"
                >
                  Finalizar trámite
                </button>
              )}
            </div>
          </div>
        )}

        {/* 4. Estado: Modo Móvil / Tableta (abre en Safari/Chrome del dispositivo y regresa a la PWA) */}
        {currentState === 'mobile_browser' && (
          <div className="my-5 flex flex-col gap-4">
            {(() => {
              const portal = getMobilePortalInfo(rpaEndpoint);
              const payloadEntries = Object.entries(rpaPayload || {}).filter(
                ([k, v]) => k !== 'session_id' && v !== null && v !== undefined && String(v).trim() !== ''
              );
              return (
                <>
                  <div className="rounded-2xl border border-emerald-200 bg-emerald-50/80 p-4 text-left space-y-2">
                    <p className="text-xs font-bold uppercase tracking-wider text-emerald-900">
                      Portal oficial en tu dispositivo móvil
                    </p>
                    <p className="text-sm text-slate-800 leading-relaxed">
                      Toca <strong>Abrir portal oficial en mi navegador</strong> para completar tu trámite directamente en <strong>{portal.portalName}</strong>. Al terminar, regresa a esta app y presiona <strong>Ya terminé</strong>.
                    </p>
                  </div>

                  {payloadEntries.length > 0 && (
                    <div className="rounded-2xl border border-slate-200 bg-slate-50 p-3.5 space-y-2 text-left">
                      <p className="text-xs font-bold uppercase tracking-wider text-slate-600">
                        Tus datos listos para copiar
                      </p>
                      <div className="space-y-2">
                        {payloadEntries.map(([key, val]) => {
                          const strVal = String(val);
                          const niceLabel = key.replace(/_/g, ' ').toUpperCase();
                          return (
                            <div
                              key={key}
                              className="flex items-center justify-between gap-2 rounded-xl bg-white px-3 py-2 border border-slate-200"
                            >
                              <div className="min-w-0">
                                <p className="text-[11px] font-bold text-slate-500">{niceLabel}</p>
                                <p className="text-sm font-bold text-slate-900 break-all">{strVal}</p>
                              </div>
                              <button
                                type="button"
                                onClick={() => void handleCopyMobileField(key, strVal)}
                                className="shrink-0 rounded-lg bg-slate-100 px-3 py-1.5 text-xs font-bold text-slate-800 hover:bg-slate-200"
                              >
                                {copiedField === key ? '¡Copiado!' : 'Copiar'}
                              </button>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  <a
                    href={portal.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="flex min-h-[52px] w-full items-center justify-center rounded-2xl bg-[#8A1538] px-6 text-base font-bold text-white shadow-lg hover:bg-[#5a0c24] transition"
                  >
                    Abrir portal oficial en mi navegador
                  </a>

                  <button
                    type="button"
                    onClick={handleFinishProcedure}
                    className="flex min-h-[48px] w-full items-center justify-center rounded-2xl bg-emerald-700 px-6 text-base font-bold text-white shadow hover:bg-emerald-800 transition"
                  >
                    Ya terminé · Regresar a GovAssist
                  </button>
                </>
              );
            })()}
          </div>
        )}
      </div>
    </div>
  );
};
