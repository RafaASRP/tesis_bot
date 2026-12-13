'use client';

import React, { useRef, useState, useEffect, useCallback } from 'react';
import { extractDocumentFromPhoto, getEphemeralSessionId } from '../lib/api';
import { useSpeechSynthesis } from '../hooks/useSpeechSynthesis';
import { useSpeechRecognition } from '../hooks/useSpeechRecognition';

interface ExperimentalCameraOCRProps {
  isOpen: boolean;
  onClose: () => void;
  onDataExtracted: (summaryText: string) => void;
  mode?: 'curp' | 'semanas_imss';
}

export const ExperimentalCameraOCR: React.FC<ExperimentalCameraOCRProps> = ({
  isOpen,
  onClose,
  onDataExtracted,
  mode = 'curp',
}) => {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const streamRef = useRef<MediaStream | null>(null);

  const [documentHint, setDocumentHint] = useState(
    mode === 'semanas_imss' ? 'Constancia de Semanas Cotizadas o documento con CURP y NSS' : 'Documento con CURP'
  );
  const [capturedImage, setCapturedImage] = useState<string | null>(null);
  const [isProcessing, setIsProcessing] = useState(false);
  const [statusMessage, setStatusMessage] = useState('');
  const [extractedData, setExtractedData] = useState<Record<string, string | null> | null>(null);
  const [cameraError, setCameraError] = useState('');
  const [autoCaptureEnabled, setAutoCaptureEnabled] = useState(true);
  const [autoScanHint, setAutoScanHint] = useState('Coloca tu documento frente a la cámara...');
  const [isMobileProd, setIsMobileProd] = useState(false);
  const [isPortraitMobile, setIsPortraitMobile] = useState(false);
  const [availableCameras, setAvailableCameras] = useState<MediaDeviceInfo[]>([]);
  const [selectedDeviceId, setSelectedDeviceId] = useState<string>('');
  const isScanningFrameRef = useRef(false);
  const lastSpokenOcrRef = useRef('');
  const voiceActionTimerRef = useRef<NodeJS.Timeout | null>(null);

  const { speak, stop: stopSpeaking, supported: ttsSupported } = useSpeechSynthesis();
  const { startListening, stopListening, isListening, transcript, supported: sttSupported } = useSpeechRecognition();

  useEffect(() => {
    if (!isOpen) {
      if (streamRef.current) {
        streamRef.current.getTracks().forEach((t) => t.stop());
        streamRef.current = null;
      }
      setCapturedImage(null);
      setExtractedData(null);
      setStatusMessage('');
      setCameraError('');
      setAutoScanHint('Coloca tu documento frente a la cámara...');
      lastSpokenOcrRef.current = '';
      if (voiceActionTimerRef.current) clearTimeout(voiceActionTimerRef.current);
      stopSpeaking();
      stopListening();
      return;
    }

    if (typeof navigator !== 'undefined' && navigator.mediaDevices?.getUserMedia) {
      const attachStream = async (stream: MediaStream) => {
        if (streamRef.current && streamRef.current !== stream) {
          streamRef.current.getTracks().forEach((t) => t.stop());
        }
        streamRef.current = stream;
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          void videoRef.current.play().catch(() => {});
        }
        // Activar autoenfoque y exposición continua en cámaras móviles (Android / iOS) cuando esté soportado
        try {
          const track = stream.getVideoTracks()[0];
          const caps = track?.getCapabilities ? (track.getCapabilities() as Record<string, unknown>) : null;
          if (track && caps) {
            const adv: Record<string, unknown> = {};
            if (Array.isArray(caps.focusMode) && caps.focusMode.includes('continuous')) adv.focusMode = 'continuous';
            if (Array.isArray(caps.exposureMode) && caps.exposureMode.includes('continuous')) adv.exposureMode = 'continuous';
            if (Array.isArray(caps.whiteBalanceMode) && caps.whiteBalanceMode.includes('continuous')) adv.whiteBalanceMode = 'continuous';
            if (Object.keys(adv).length > 0) {
              await track.applyConstraints({ advanced: [adv as MediaTrackConstraintSet] });
            }
          }
        } catch {
          // Ignorar si el navegador/cámara no soporta constraints avanzados
        }
        try {
          const devices = await navigator.mediaDevices.enumerateDevices();
          const videoInputs = devices.filter((d) => d.kind === 'videoinput');
          setAvailableCameras(videoInputs);
          const activeTrackId = stream.getVideoTracks()[0]?.getSettings()?.deviceId || '';
          const iphoneCam = videoInputs.find((d) => /iphone|continuity|continuidad/i.test(d.label));
          if (!selectedDeviceId && iphoneCam && iphoneCam.deviceId !== activeTrackId) {
            setSelectedDeviceId(iphoneCam.deviceId);
          } else if (!selectedDeviceId && activeTrackId) {
            setSelectedDeviceId(activeTrackId);
          }
        } catch {
          // Ignorar si enumerateDevices no está disponible
        }
      };

      const videoConstraints: MediaTrackConstraints = selectedDeviceId
        ? { deviceId: { exact: selectedDeviceId }, width: { ideal: 1920 }, height: { ideal: 1080 } }
        : { facingMode: 'environment', width: { ideal: 1920 }, height: { ideal: 1080 } };

      navigator.mediaDevices
        .getUserMedia({ video: videoConstraints })
        .then(attachStream)
        .catch(() => {
          navigator.mediaDevices
            .getUserMedia({ video: true })
            .then(attachStream)
            .catch(() => {
              setCameraError('No se pudo activar la cámara directa. Puedes tomar o subir una foto con el botón inferior.');
            });
        });
    } else {
      setCameraError('Tu navegador no permite cámara directa aquí. Usa el botón para tomar foto.');
    }

    return () => {
      if (streamRef.current) {
        streamRef.current.getTracks().forEach((t) => t.stop());
        streamRef.current = null;
      }
    };
  }, [isOpen, selectedDeviceId]);

  // Re-vincular el stream al <video> si se desmontó/remontó (ej. al presionar "Tomar otra")
  useEffect(() => {
    if (isOpen && !capturedImage && videoRef.current && streamRef.current) {
      if (videoRef.current.srcObject !== streamRef.current) {
        videoRef.current.srcObject = streamRef.current;
      }
      void videoRef.current.play().catch(() => {});
    }
  }, [isOpen, capturedImage]);

  const handleCapturePhoto = () => {
    if (!videoRef.current || !canvasRef.current) return;
    const video = videoRef.current;
    const canvas = canvasRef.current;
    canvas.width = video.videoWidth || 1280;
    canvas.height = video.videoHeight || 720;
    const ctx = canvas.getContext('2d');
    if (ctx) {
      ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
      const dataUrl = canvas.toDataURL('image/jpeg', 0.85);
      setCapturedImage(dataUrl);
    }
  };

  const handleFileCapture = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === 'string') {
        setCapturedImage(reader.result);
      }
    };
    reader.readAsDataURL(file);
  };

  const repairCurpOcrToken = (token: string): string | null => {
    const clean = token.replace(/[^A-Z0-9]/gi, '').toUpperCase();
    if (clean.length !== 18) return null;
    const toLetter: Record<string, string> = { '0': 'O', '1': 'I', '2': 'Z', '3': 'E', '4': 'A', '5': 'S', '6': 'G', '7': 'T', '8': 'B' };
    const toDigit: Record<string, string> = { O: '0', Q: '0', D: '0', U: '0', C: '0', I: '1', L: '1', Z: '2', E: '3', A: '4', S: '5', G: '6', T: '7', B: '8' };
    const chars = clean.split('');
    for (let i = 0; i < 4; i++) if (toLetter[chars[i]]) chars[i] = toLetter[chars[i]];
    for (let i = 4; i < 10; i++) if (toDigit[chars[i]]) chars[i] = toDigit[chars[i]];
    for (let i = 11; i < 16; i++) if (toLetter[chars[i]]) chars[i] = toLetter[chars[i]];
    if (toDigit[chars[17]]) chars[17] = toDigit[chars[17]];
    const repaired = chars.join('');
    return /^[A-Z]{4}\d{6}[HMX][A-Z]{5}[A-Z0-9]\d$/.test(repaired) ? repaired : null;
  };

  const preprocessImageForOcr = (imageDataUrl: string, contrast = 1.75): Promise<string> => {
    return new Promise((resolve) => {
      const img = new Image();
      img.onload = () => {
        try {
          const srcW = img.naturalWidth || img.width;
          const srcH = img.naturalHeight || img.height;
          // Escalar al doble si la cámara es de baja resolución (< 1400px) para ayudar al OCR
          const scale = srcW > 0 && srcW < 1400 ? 2 : 1;
          const canvas = document.createElement('canvas');
          canvas.width = srcW * scale;
          canvas.height = srcH * scale;
          const ctx = canvas.getContext('2d');
          if (!ctx) {
            resolve(imageDataUrl);
            return;
          }
          ctx.imageSmoothingEnabled = true;
          ctx.imageSmoothingQuality = 'high';
          ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
          const imgData = ctx.getImageData(0, 0, canvas.width, canvas.height);
          const d = imgData.data;
          for (let i = 0; i < d.length; i += 4) {
            const lum = 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2];
            const adj = Math.max(0, Math.min(255, (lum - 128) * contrast + 128));
            d[i] = adj;
            d[i + 1] = adj;
            d[i + 2] = adj;
          }
          ctx.putImageData(imgData, 0, 0);
          resolve(canvas.toDataURL('image/png'));
        } catch {
          resolve(imageDataUrl);
        }
      };
      img.onerror = () => resolve(imageDataUrl);
      img.src = imageDataUrl;
    });
  };

  const parseCurpFromOcrText = (rawText: string): string | null => {
    const upper = rawText.toUpperCase();
    // 1. Revisar línea por línea primero para evitar mezclar texto de renglones vecinos
    const lines = upper.split(/\r?\n/);
    for (const line of lines) {
      const lineCompact = line.replace(/[^A-Z0-9]/g, '');
      const directLine = lineCompact.match(/[A-Z]{4}\d{6}[HMX][A-Z]{5}[A-Z0-9]\d/);
      if (directLine) return directLine[0];
      for (let i = 0; i <= lineCompact.length - 18; i++) {
        const slice = lineCompact.slice(i, i + 18);
        const repaired = repairCurpOcrToken(slice);
        if (repaired) return repaired;
      }
    }

    const compact = upper.replace(/[^A-Z0-9\n ]/g, ' ');
    const direct = compact.replace(/\s+/g, '').match(/[A-Z]{4}\d{6}[HMX][A-Z]{5}[A-Z0-9]\d/);
    if (direct) return direct[0];

    const squashed = compact.replace(/\s+/g, '');
    for (let i = 0; i <= squashed.length - 18; i++) {
      const slice = squashed.slice(i, i + 18);
      if (/^[A-Z0-9]{18}$/.test(slice)) {
        const repaired = repairCurpOcrToken(slice);
        if (repaired) return repaired;
      }
    }
    return null;
  };

  const repairNssToken = (rawToken: string): string | null => {
    const map: Record<string, string> = {
      O: '0', Q: '0', D: '0', I: '1', L: '1', Z: '2', S: '5', B: '8', G: '6',
    };
    const cleaned = rawToken
      .toUpperCase()
      .replace(/[^A-Z0-9]/g, '')
      .split('')
      .map((ch) => (/\d/.test(ch) ? ch : map[ch] || ''))
      .join('');
    if (/^\d{11}$/.test(cleaned)) return cleaned;
    return null;
  };

  const parseNssFromOcrText = (rawText: string): string | null => {
    const upper = rawText.toUpperCase();
    const lines = upper.split(/\r?\n/);
    // 1. Priorizar líneas que mencionen NSS / Seguridad Social / IMSS / Afiliación
    for (const line of lines) {
      if (/(NSS|SEGURIDAD\s*SOCIAL|IMSS|AFILIACI[OÓ]N|N[UÚ]MERO\s*DE\s*SEGURIDAD)/.test(line)) {
        const matchDigits = line.replace(/[\s-]+/g, '').match(/\d{11}/);
        if (matchDigits) return matchDigits[0];
        const afterLabel = line.split(/(?:NSS|SEGURIDAD\s*SOCIAL|IMSS|AFILIACI[OÓ]N)/).pop() || line;
        const compactToken = afterLabel.replace(/[^A-Z0-9]/g, '');
        for (let i = 0; i <= compactToken.length - 11; i++) {
          const repaired = repairNssToken(compactToken.slice(i, i + 11));
          if (repaired) return repaired;
        }
      }
    }
    // 2. Buscar cualquier secuencia exacta de 11 dígitos en líneas o texto completo
    for (const line of lines) {
      const compact = line.replace(/[\s-]+/g, ' ');
      const exact = compact.match(/(?:^|\D)(\d{11})(?:\D|$)/);
      if (exact) return exact[1];
    }
    const globalExact = upper.replace(/[\s-]+/g, ' ').match(/(?:^|\D)(\d{11})(?:\D|$)/);
    return globalExact ? globalExact[1] : null;
  };

  const evaluateFrameQuality = (ctx: CanvasRenderingContext2D, w: number, h: number): { ok: boolean; score: number; reason: string } => {
    const sampleW = Math.min(320, w);
    const sampleH = Math.min(180, h);
    const sx = Math.max(0, Math.floor((w - sampleW) / 2));
    const sy = Math.max(0, Math.floor((h - sampleH) / 2));
    const data = ctx.getImageData(sx, sy, sampleW, sampleH).data;
    let sumLum = 0;
    let edgeSum = 0;
    let count = 0;
    for (let y = 0; y < sampleH; y += 2) {
      for (let x = 0; x < sampleW - 2; x += 2) {
        const idx = (y * sampleW + x) * 4;
        const lum = 0.299 * data[idx] + 0.587 * data[idx + 1] + 0.114 * data[idx + 2];
        const nextIdx = (y * sampleW + (x + 2)) * 4;
        const nextLum = 0.299 * data[nextIdx] + 0.587 * data[nextIdx + 1] + 0.114 * data[nextIdx + 2];
        sumLum += lum;
        edgeSum += Math.abs(lum - nextLum);
        count++;
      }
    }
    const avgLum = count ? sumLum / count : 0;
    const avgEdge = count ? edgeSum / count : 0;
    if (avgLum < 40) return { ok: false, score: avgEdge, reason: 'Poca luz: ilumina un poco más el documento' };
    if (avgEdge < 6.5) return { ok: false, score: avgEdge, reason: 'Acerca o enfoca un poco más el documento' };
    return { ok: true, score: avgEdge, reason: 'Buen enfoque, estabilizando para capturar...' };
  };

  const analyzeImageDataUrl = async (imageDataUrl: string) => {
    setIsProcessing(true);
    setStatusMessage('Analizando documento en memoria...');
    try {
      const res = await extractDocumentFromPhoto(imageDataUrl, documentHint, getEphemeralSessionId());
      if (res.success && res.extracted && Object.values(res.extracted).some(Boolean)) {
        setStatusMessage(res.message);
        setExtractedData(res.extracted);
        return;
      }
      setStatusMessage(
        mode === 'semanas_imss'
          ? 'Leyendo CURP y NSS localmente en memoria (OCR)...'
          : 'Leyendo CURP localmente en memoria (OCR)...'
      );
      const { curp: localCurp, nss: localNss } = await extractFieldsLocallyWithTesseract(imageDataUrl);
      if (mode === 'semanas_imss' && (localCurp || localNss)) {
        const found: Record<string, string | null> = {};
        if (localCurp) found.curp = localCurp;
        if (localNss) found.nss = localNss;
        const summaryParts = [
          localCurp ? `CURP: ${localCurp}` : null,
          localNss ? `NSS: ${localNss}` : null,
        ].filter(Boolean);
        setStatusMessage(`Datos extraídos automáticamente: ${summaryParts.join(' | ')}`);
        setExtractedData(found);
      } else if (localCurp) {
        setStatusMessage(`CURP extraída automáticamente: ${localCurp}`);
        setExtractedData({ curp: localCurp });
      } else {
        setStatusMessage(
          mode === 'semanas_imss'
            ? 'No logré leer tu CURP o tu NSS con claridad. Presiona "Tomar otra", acerca más el documento con buena luz o díctalos en el chat.'
            : 'No logré leer la CURP de 18 caracteres con claridad. Presiona "Tomar otra", acerca más la CURP con buena luz o díctala en el chat.'
        );
      }
    } catch {
      try {
        setStatusMessage(
          mode === 'semanas_imss'
            ? 'Leyendo CURP y NSS localmente en memoria (OCR)...'
            : 'Leyendo CURP localmente en memoria (OCR)...'
        );
        const { curp: localCurp, nss: localNss } = await extractFieldsLocallyWithTesseract(imageDataUrl);
        if (mode === 'semanas_imss' && (localCurp || localNss)) {
          const found: Record<string, string | null> = {};
          if (localCurp) found.curp = localCurp;
          if (localNss) found.nss = localNss;
          const summaryParts = [
            localCurp ? `CURP: ${localCurp}` : null,
            localNss ? `NSS: ${localNss}` : null,
          ].filter(Boolean);
          setStatusMessage(`Datos extraídos automáticamente: ${summaryParts.join(' | ')}`);
          setExtractedData(found);
        } else if (localCurp) {
          setStatusMessage(`CURP extraída automáticamente: ${localCurp}`);
          setExtractedData({ curp: localCurp });
        } else {
          setStatusMessage(
            mode === 'semanas_imss'
              ? 'No logré leer tu CURP o tu NSS con claridad. Presiona "Tomar otra" y acerca el documento con buena luz.'
              : 'No logré leer la CURP de 18 caracteres con claridad. Presiona "Tomar otra" y acerca el documento con buena luz.'
          );
        }
      } catch (ocrErr) {
        setStatusMessage(ocrErr instanceof Error ? ocrErr.message : 'Error al analizar la fotografía.');
      }
    } finally {
      setIsProcessing(false);
    }
  };

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const checkOrientation = () => {
      const mobile =
        /Android|webOS|iPhone|iPad|iPod|BlackBerry|IEMobile|Opera Mini/i.test(navigator.userAgent) ||
        (window.matchMedia && window.matchMedia('(pointer: coarse)').matches && navigator.maxTouchPoints > 0);
      const host = window.location.hostname;
      const isProd = host !== 'localhost' && host !== '127.0.0.1' && host !== '::1';
      const activeMobileProd = mobile && isProd;
      setIsMobileProd(activeMobileProd);
      setIsPortraitMobile(activeMobileProd && window.innerHeight > window.innerWidth);
    };
    checkOrientation();
    window.addEventListener('resize', checkOrientation);
    window.addEventListener('orientationchange', checkOrientation);
    return () => {
      window.removeEventListener('resize', checkOrientation);
      window.removeEventListener('orientationchange', checkOrientation);
    };
  }, [isOpen]);

  useEffect(() => {
    if (!isOpen || !isMobileProd || !isPortraitMobile || capturedImage || !ttsSupported) return;
    speak('Por favor voltea tu teléfono en posición horizontal para tomar la fotografía del documento.');
  }, [isOpen, isMobileProd, isPortraitMobile, capturedImage, ttsSupported, speak]);

  useEffect(() => {
    if (!isOpen || capturedImage || cameraError || !autoCaptureEnabled || (isMobileProd && isPortraitMobile)) return;
    let cancelled = false;
    let workerInstance: { recognize: (img: string) => Promise<{ data?: { text?: string } }>; terminate: () => Promise<unknown> } | null = null;
    let intervalId: ReturnType<typeof setInterval> | null = null;
    let stableGoodFrames = 0;
    let bestFrameUrl = '';
    let bestFrameScore = -1;
    let prevMotionSample: number[] | null = null;

    const initAutoScan = async () => {
      try {
        const { createWorker } = await import('tesseract.js');
        if (cancelled) return;
        const worker = await createWorker('eng');
        if (cancelled) {
          await worker.terminate();
          return;
        }
        workerInstance = worker;
      } catch {
        // Aunque falle el worker rápido, la detección de nitidez sigue haciendo autodisparo
      }

      if (cancelled) return;

      intervalId = setInterval(async () => {
        if (cancelled || isScanningFrameRef.current || !videoRef.current || !canvasRef.current) return;
        const video = videoRef.current;
        if (video.readyState < 2 || !video.videoWidth || !video.videoHeight) return;

        isScanningFrameRef.current = true;
        try {
          const canvas = canvasRef.current;
          canvas.width = video.videoWidth;
          canvas.height = video.videoHeight;
          const ctx = canvas.getContext('2d');
          if (!ctx) return;
          ctx.drawImage(video, 0, 0, canvas.width, canvas.height);

          const quality = evaluateFrameQuality(ctx, canvas.width, canvas.height);
          if (!quality.ok) {
            stableGoodFrames = 0;
            bestFrameScore = -1;
            bestFrameUrl = '';
            prevMotionSample = null;
            setAutoScanHint(quality.reason);
            return;
          }

          // En móviles en producción, verificar estabilidad entre cuadros (evitar fotos movidas por pulso de la mano)
          if (isMobileProd) {
            const mw = Math.min(160, canvas.width);
            const mh = Math.min(90, canvas.height);
            const sx = Math.max(0, Math.floor((canvas.width - mw) / 2));
            const sy = Math.max(0, Math.floor((canvas.height - mh) / 2));
            const mData = ctx.getImageData(sx, sy, mw, mh).data;
            const sample: number[] = [];
            for (let i = 0; i < mData.length; i += 32) {
              sample.push(0.299 * mData[i] + 0.587 * mData[i + 1] + 0.114 * mData[i + 2]);
            }
            if (prevMotionSample && prevMotionSample.length === sample.length) {
              let diffSum = 0;
              for (let k = 0; k < sample.length; k++) {
                diffSum += Math.abs(sample[k] - prevMotionSample[k]);
              }
              const avgMotion = diffSum / sample.length;
              prevMotionSample = sample;
              if (avgMotion > 14) {
                stableGoodFrames = 0;
                setAutoScanHint('Mantén el teléfono firme un segundo para estabilizar...');
                return;
              }
            } else {
              prevMotionSample = sample;
            }
          }

          stableGoodFrames += 1;
          const frameDataUrl = canvas.toDataURL('image/jpeg', 0.92);
          if (quality.score > bestFrameScore) {
            bestFrameScore = quality.score;
            bestFrameUrl = frameDataUrl;
          }
          setAutoScanHint(`Buen enfoque (${stableGoodFrames}/3)... mantén firme el documento`);

          if (workerInstance) {
            const ocrReadyUrl = await preprocessImageForOcr(frameDataUrl, 1.75);
            const res = await workerInstance.recognize(ocrReadyUrl);
            if (cancelled) return;
            const rawOcr = res?.data?.text || '';
            const foundCurp = parseCurpFromOcrText(rawOcr);
            const foundNss = mode === 'semanas_imss' ? parseNssFromOcrText(rawOcr) : null;
            if (mode === 'semanas_imss') {
              if (foundCurp && foundNss) {
                setCapturedImage(frameDataUrl);
                setExtractedData({ curp: foundCurp, nss: foundNss });
                setStatusMessage(`¡Documento enfocado! CURP: ${foundCurp} | NSS: ${foundNss}`);
                return;
              }
            } else if (foundCurp) {
              setCapturedImage(frameDataUrl);
              setExtractedData({ curp: foundCurp });
              setStatusMessage(`¡Documento enfocado! CURP extraída automáticamente: ${foundCurp}`);
              return;
            }
          }

          // Autodisparo tras 3 lecturas estables de buena nitidez para cámaras de menor resolución
          if (stableGoodFrames >= 3 && bestFrameUrl) {
            const chosen = bestFrameUrl;
            setCapturedImage(chosen);
            void analyzeImageDataUrl(chosen);
          }
        } catch {
          // Ignorar errores transitorios de frame
        } finally {
          isScanningFrameRef.current = false;
        }
      }, 950);
    };

    void initAutoScan();

    return () => {
      cancelled = true;
      isScanningFrameRef.current = false;
      if (intervalId) clearInterval(intervalId);
      if (workerInstance) {
        void workerInstance.terminate().catch(() => {});
      }
    };
  }, [isOpen, capturedImage, cameraError, autoCaptureEnabled, mode, isMobileProd, isPortraitMobile]);

  useEffect(() => {
    if (isOpen) {
      setDocumentHint(
        mode === 'semanas_imss' ? 'Constancia de Semanas Cotizadas o documento con CURP y NSS' : 'Documento con CURP'
      );
    }
  }, [isOpen, mode]);

  const extractFieldsLocallyWithTesseract = async (
    imageDataUrl: string
  ): Promise<{ curp: string | null; nss: string | null }> => {
    const Tesseract = (await import('tesseract.js')).default;
    let foundCurp: string | null = null;
    let foundNss: string | null = null;

    // Dos pasadas de contraste + escalado 2x para cámaras económicas o de baja resolución
    for (const contrast of [1.85, 1.35]) {
      const processedUrl = await preprocessImageForOcr(imageDataUrl, contrast);
      const resProcessed = await Tesseract.recognize(processedUrl, 'eng');
      const text = resProcessed?.data?.text || '';
      if (!foundCurp) foundCurp = parseCurpFromOcrText(text);
      if (mode === 'semanas_imss' && !foundNss) foundNss = parseNssFromOcrText(text);
      if (mode === 'curp' && foundCurp) return { curp: foundCurp, nss: null };
      if (mode === 'semanas_imss' && foundCurp && foundNss) return { curp: foundCurp, nss: foundNss };
    }

    const resRaw = await Tesseract.recognize(imageDataUrl, 'eng');
    const rawText = resRaw?.data?.text || '';
    if (!foundCurp) foundCurp = parseCurpFromOcrText(rawText);
    if (mode === 'semanas_imss' && !foundNss) foundNss = parseNssFromOcrText(rawText);
    return { curp: foundCurp, nss: foundNss };
  };

  const handleAnalyzePhoto = async () => {
    if (!capturedImage) return;
    await analyzeImageDataUrl(capturedImage);
  };

  const handleRetakePhoto = useCallback(() => {
    if (voiceActionTimerRef.current) clearTimeout(voiceActionTimerRef.current);
    lastSpokenOcrRef.current = '';
    stopSpeaking();
    stopListening();
    setCapturedImage(null);
    setExtractedData(null);
    setStatusMessage('');
  }, [stopSpeaking, stopListening]);

  const handleUseExtracted = useCallback(() => {
    if (!extractedData) return;
    if (voiceActionTimerRef.current) clearTimeout(voiceActionTimerRef.current);
    lastSpokenOcrRef.current = '';
    stopSpeaking();
    stopListening();
    const parts = Object.entries(extractedData)
      .filter(([, v]) => v && String(v).trim() !== '' && String(v).toLowerCase() !== 'null')
      .map(([k, v]) => `${k}: ${v}`);
    if (parts.length > 0) {
      onDataExtracted(`Datos extraídos de mi ${documentHint}: ${parts.join(', ')}`);
    }
    onClose();
  }, [extractedData, documentHint, onDataExtracted, onClose, stopSpeaking, stopListening]);

  // Avisar por voz cuando se extrae la CURP (o cuando falla la lectura) y activar micrófono
  useEffect(() => {
    if (!isOpen || !ttsSupported) return;
    if (extractedData) {
      const curpVal = extractedData.curp ? String(extractedData.curp).trim() : '';
      const nssVal = extractedData.nss ? String(extractedData.nss).trim() : '';
      const key = `ok:${curpVal}|${nssVal}|${JSON.stringify(extractedData)}`;
      if (lastSpokenOcrRef.current === key) return;
      lastSpokenOcrRef.current = key;
      let msg = 'Extraje los datos de tu documento. Indícame si son correctos para continuar, o di tomar otra fotografía.';
      if (curpVal && nssVal) {
        msg = `Extraje de tu documento la CURP ${curpVal.split('').join(' ')} y tu Número de Seguridad Social ${nssVal.split('').join(' ')}. Indícame si son correctos para continuar, o di tomar otra fotografía.`;
      } else if (curpVal) {
        msg = `Extraje de tu documento la CURP ${curpVal.split('').join(' ')}. Indícame si es correcta para continuar, o di tomar otra fotografía.`;
      } else if (nssVal) {
        msg = `Extraje de tu documento el Número de Seguridad Social ${nssVal.split('').join(' ')}. Indícame si es correcto para continuar, o di tomar otra fotografía.`;
      }
      speak(msg, () => {
        if (sttSupported) startListening();
      });
      return;
    }
    if (capturedImage && !isProcessing && /no logr[eé]/i.test(statusMessage)) {
      const key = `fail:${statusMessage}`;
      if (lastSpokenOcrRef.current === key) return;
      lastSpokenOcrRef.current = key;
      const failMsg =
        mode === 'semanas_imss'
          ? 'No logré leer tu CURP o NSS con claridad. Di tomar otra para intentar con una nueva fotografía.'
          : 'No logré leer la CURP con claridad. Di tomar otra para intentar con una nueva fotografía.';
      speak(failMsg, () => {
        if (sttSupported) startListening();
      });
    }
  }, [isOpen, ttsSupported, sttSupported, extractedData, capturedImage, isProcessing, statusMessage, speak, startListening]);

  const wasListeningRef = useRef(false);

  // Escuchar respuesta por voz: confirmar ("sí", "es correcta") o retomar ("no", "tomar otra")
  useEffect(() => {
    if (isListening) {
      wasListeningRef.current = true;
    }
    const endedWithTranscript = !isListening && wasListeningRef.current && transcript.trim().length > 0;
    if (!isOpen || (!isListening && !endedWithTranscript) || !transcript.trim()) return;
    if (voiceActionTimerRef.current) clearTimeout(voiceActionTimerRef.current);

    const low = transcript.toLowerCase().trim();
    const wantsRetake = /\b(no|incorrect[oa]s?|mal|error|tomar\s+otra|otra|repetir|nuevo|nueva|corregir|cambiar)\b/.test(low);
    const wantsConfirm =
      !wantsRetake &&
      /\b(s[ií]|correct[oa]s?|bien|adelante|continuar|usar|aceptar|confirmar|listo|perfecto|claro|as[ií]\s+es|de\s+acuerdo|est[aá]n?\s+bien)\b/.test(low);

    if (wantsRetake) {
      voiceActionTimerRef.current = setTimeout(() => {
        wasListeningRef.current = false;
        handleRetakePhoto();
      }, endedWithTranscript ? 120 : 450);
    } else if (wantsConfirm && extractedData) {
      voiceActionTimerRef.current = setTimeout(() => {
        wasListeningRef.current = false;
        handleUseExtracted();
      }, endedWithTranscript ? 120 : 450);
    }

    return () => {
      if (voiceActionTimerRef.current) clearTimeout(voiceActionTimerRef.current);
    };
  }, [isOpen, isListening, transcript, extractedData, handleRetakePhoto, handleUseExtracted]);

  useEffect(() => {
    if (!isOpen) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = prevOverflow;
    };
  }, [isOpen]);

  if (!isOpen) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Captura experimental de documento por fotografía"
      className="fixed inset-0 z-[100] flex items-start sm:items-center justify-center bg-black/85 p-4 backdrop-blur-md overflow-y-auto overscroll-contain"
    >
      <div className={`my-auto w-full ${isMobileProd && !isPortraitMobile ? 'max-w-3xl' : 'max-w-xl'} max-h-[90dvh] overflow-y-auto overscroll-contain rounded-3xl bg-white p-5 md:p-8 shadow-2xl border border-slate-200`}>
        <div className="flex items-center justify-between border-b border-slate-200 pb-3 mb-4">
          <span className="inline-block rounded-full bg-amber-100 px-3 py-1 text-xs font-black text-amber-900 uppercase tracking-wider">
            Versión de Prueba (Experimental)
          </span>
          <button
            type="button"
            onClick={onClose}
            className="text-sm font-bold text-slate-500 hover:text-slate-900"
          >
            Cerrar
          </button>
        </div>

        <h2 className="text-2xl font-black text-slate-900 mb-2">
          Tomar fotografía de documento
        </h2>
        <p className="text-sm text-slate-600 mb-4">
          La imagen se analiza únicamente al momento en memoria y no se guarda en disco.
        </p>

        <div className="mb-4">
          <label className="block text-sm font-bold text-slate-700 mb-1">Tipo de documento:</label>
          <select
            value={documentHint}
            onChange={(e) => setDocumentHint(e.target.value)}
            className="w-full rounded-xl border border-slate-300 p-3 text-base font-medium text-slate-900"
          >
            {mode === 'semanas_imss' && (
              <option value="Constancia de Semanas Cotizadas o documento con CURP y NSS">
                Constancia de Semanas Cotizadas anterior (con CURP y NSS)
              </option>
            )}
            <option value="Documento con CURP">Cualquier documento que tenga tu CURP</option>
            <option value="INE">Credencial para Votar (INE)</option>
            <option value="CURP">Constancia CURP anterior</option>
            <option value="Acta de Nacimiento">Acta de Nacimiento</option>
            <option value="Licencia o Pasaporte">Licencia de conducir o Pasaporte</option>
          </select>
        </div>

        {!capturedImage && availableCameras.length > 1 && (
          <div className="mb-3">
            <label className="block text-xs font-bold text-slate-700 mb-1">Cámara activa (puedes elegir tu iPhone):</label>
            <select
              value={selectedDeviceId}
              onChange={(e) => setSelectedDeviceId(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-white p-2.5 text-sm font-medium text-slate-900"
            >
              {availableCameras.map((cam, idx) => (
                <option key={cam.deviceId || idx} value={cam.deviceId}>
                  {cam.label || `Cámara ${idx + 1}`}
                </option>
              ))}
            </select>
          </div>
        )}

        {!capturedImage ? (
          <div className="space-y-4">
            {isMobileProd && isPortraitMobile && (
              <div className="flex items-center gap-3 rounded-2xl border-2 border-amber-400 bg-amber-50 p-3.5 text-left">
                <svg className="h-9 w-9 shrink-0 text-amber-700" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 7h11a2 2 0 012 2v8a2 2 0 01-2 2H4a2 2 0 01-2-2V9a2 2 0 012-2zm15 2l3-2v10l-3-2" />
                </svg>
                <div>
                  <p className="text-sm font-extrabold text-amber-950">
                    Voltea tu teléfono en horizontal
                  </p>
                  <p className="text-xs text-amber-900">
                    Gira tu celular de lado para que la credencial o constancia se lea con mayor nitidez.
                  </p>
                </div>
              </div>
            )}
            {!cameraError ? (
              <div className={`relative overflow-hidden rounded-2xl bg-black ${isMobileProd && !isPortraitMobile ? 'max-h-[58vh] aspect-[16/9]' : 'aspect-video'} flex items-center justify-center`}>
                <video ref={videoRef} autoPlay playsInline muted className="w-full h-full object-cover" />
                <div className="pointer-events-none absolute inset-4 rounded-xl border-2 border-dashed border-white/75" />
                <div className="pointer-events-none absolute bottom-2 left-1/2 -translate-x-1/2 rounded-full bg-black/75 px-3 py-1 text-xs font-bold text-white whitespace-nowrap">
                  {autoCaptureEnabled ? autoScanHint : 'Captura automática pausada'}
                </div>
              </div>
            ) : (
              <div className="rounded-2xl bg-slate-100 p-4 text-sm text-slate-700">{cameraError}</div>
            )}
            {!cameraError && (
              <div className="flex justify-center">
                <button
                  type="button"
                  onClick={() => setAutoCaptureEnabled((prev) => !prev)}
                  className={`rounded-full px-3 py-1 text-xs font-bold border transition ${
                    autoCaptureEnabled
                      ? 'bg-emerald-50 text-emerald-800 border-emerald-300'
                      : 'bg-slate-100 text-slate-700 border-slate-300'
                  }`}
                >
                  {autoCaptureEnabled ? 'Captura automática: ACTIVA' : 'Activar captura automática'}
                </button>
              </div>
            )}
            <canvas ref={canvasRef} className="hidden" />
            <div className="flex flex-col sm:flex-row gap-3">
              {!cameraError && (
                <button
                  type="button"
                  onClick={handleCapturePhoto}
                  className="flex-1 py-3 px-4 rounded-xl bg-[#8A1538] text-white font-bold text-base hover:bg-[#5a0c24]"
                >
                  Capturar Foto Ahora
                </button>
              )}
              <label className="flex-1 py-3 px-4 rounded-xl bg-[#003B5C] text-white font-bold text-base text-center cursor-pointer hover:bg-[#002a42]">
                Tomar / Elegir Foto
                <input
                  type="file"
                  accept="image/*"
                  capture="environment"
                  onChange={handleFileCapture}
                  className="hidden"
                />
              </label>
            </div>
          </div>
        ) : (
          <div className="space-y-4">
            <img src={capturedImage} alt="Documento capturado" className="w-full max-h-60 object-contain rounded-2xl border border-slate-200 bg-slate-50" />
            <div className="flex gap-3">
              <button
                type="button"
                onClick={handleRetakePhoto}
                className="flex-1 py-3 rounded-xl border border-slate-300 font-bold text-slate-700 hover:bg-slate-50"
              >
                Tomar otra
              </button>
              <button
                type="button"
                disabled={isProcessing}
                onClick={handleAnalyzePhoto}
                className="flex-1 py-3 rounded-xl bg-[#8A1538] text-white font-bold hover:bg-[#5a0c24] disabled:opacity-50"
              >
                {isProcessing ? 'Extrayendo...' : 'Extraer Datos'}
              </button>
            </div>
          </div>
        )}

        {statusMessage && (
          <div className="mt-4 rounded-xl bg-slate-100 p-3 text-sm font-medium text-slate-800">
            {statusMessage}
          </div>
        )}

        {extractedData && (
          <div className="mt-4 space-y-3">
            {extractedData.curp && (
              <div className="rounded-xl border-2 border-emerald-500 bg-emerald-50 p-3 text-center">
                <p className="text-xs font-bold uppercase tracking-wider text-emerald-800">CURP extraída del documento</p>
                <p className="mt-1 text-lg font-black tracking-wider font-mono text-emerald-950">{extractedData.curp}</p>
              </div>
            )}
            {extractedData.nss && (
              <div className="rounded-xl border-2 border-emerald-500 bg-emerald-50 p-3 text-center">
                <p className="text-xs font-bold uppercase tracking-wider text-emerald-800">NSS extraído del documento</p>
                <p className="mt-1 text-lg font-black tracking-wider font-mono text-emerald-950">{extractedData.nss}</p>
              </div>
            )}
            <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 p-3 text-sm text-emerald-950">
              {Object.entries(extractedData).map(([k, v]) => (
                <div key={k}>
                  <span className="font-bold">{k}:</span> {v || 'No detectado'}
                </div>
              ))}
            </div>
            <button
              type="button"
              onClick={handleUseExtracted}
              className="w-full py-3 rounded-xl bg-emerald-700 text-white font-bold text-base hover:bg-emerald-800"
            >
              {extractedData.curp && extractedData.nss
                ? `Usar CURP y NSS para continuar`
                : extractedData.curp
                ? `Usar CURP (${extractedData.curp}) para continuar`
                : extractedData.nss
                ? `Usar NSS (${extractedData.nss}) para continuar`
                : 'Usar estos datos en el asistente'}
            </button>
            {isListening && (
              <p className="text-center text-xs font-bold text-[#8A1538] animate-pulse">
                {mode === 'semanas_imss'
                  ? 'Escuchando... Di “son correctos” para continuar o “tomar otra” para repetir la foto.'
                  : 'Escuchando... Di “es correcta” para continuar o “tomar otra” para repetir la foto.'}
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
