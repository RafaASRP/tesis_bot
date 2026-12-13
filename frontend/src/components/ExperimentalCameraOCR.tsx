'use client';

import React, { useRef, useState, useEffect } from 'react';
import { extractDocumentFromPhoto, getEphemeralSessionId } from '../lib/api';

interface ExperimentalCameraOCRProps {
  isOpen: boolean;
  onClose: () => void;
  onDataExtracted: (summaryText: string) => void;
}

export const ExperimentalCameraOCR: React.FC<ExperimentalCameraOCRProps> = ({
  isOpen,
  onClose,
  onDataExtracted,
}) => {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const streamRef = useRef<MediaStream | null>(null);

  const [documentHint, setDocumentHint] = useState('INE');
  const [capturedImage, setCapturedImage] = useState<string | null>(null);
  const [isProcessing, setIsProcessing] = useState(false);
  const [statusMessage, setStatusMessage] = useState('');
  const [extractedData, setExtractedData] = useState<Record<string, string | null> | null>(null);
  const [cameraError, setCameraError] = useState('');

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
      return;
    }

    if (typeof navigator !== 'undefined' && navigator.mediaDevices?.getUserMedia) {
      navigator.mediaDevices
        .getUserMedia({ video: { facingMode: 'environment' } })
        .then((stream) => {
          streamRef.current = stream;
          if (videoRef.current) {
            videoRef.current.srcObject = stream;
          }
        })
        .catch(() => {
          setCameraError('No se pudo activar la cámara directa. Puedes tomar o subir una foto con el botón inferior.');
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
  }, [isOpen]);

  if (!isOpen) return null;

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

  const handleAnalyzePhoto = async () => {
    if (!capturedImage) return;
    setIsProcessing(true);
    setStatusMessage('Analizando fotografía en memoria...');
    try {
      const res = await extractDocumentFromPhoto(capturedImage, documentHint, getEphemeralSessionId());
      setStatusMessage(res.message);
      if (res.success && res.extracted) {
        setExtractedData(res.extracted);
      }
    } catch (err) {
      setStatusMessage(err instanceof Error ? err.message : 'Error al analizar la fotografía.');
    } finally {
      setIsProcessing(false);
    }
  };

  const handleUseExtracted = () => {
    if (!extractedData) return;
    const parts = Object.entries(extractedData)
      .filter(([, v]) => v && String(v).trim() !== '' && String(v).toLowerCase() !== 'null')
      .map(([k, v]) => `${k}: ${v}`);
    if (parts.length > 0) {
      onDataExtracted(`Datos extraídos de mi ${documentHint}: ${parts.join(', ')}`);
    }
    onClose();
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Captura experimental de documento por fotografía"
      className="fixed inset-0 z-[100] flex items-center justify-center bg-black/85 p-4 backdrop-blur-md overflow-y-auto"
    >
      <div className="w-full max-w-xl rounded-3xl bg-white p-6 md:p-8 shadow-2xl border border-slate-200">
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
            <option value="INE">Credencial para Votar (INE)</option>
            <option value="CURP">Constancia CURP</option>
            <option value="Acta de Nacimiento">Acta de Nacimiento</option>
          </select>
        </div>

        {!capturedImage ? (
          <div className="space-y-4">
            {!cameraError ? (
              <div className="relative overflow-hidden rounded-2xl bg-black aspect-video flex items-center justify-center">
                <video ref={videoRef} autoPlay playsInline className="w-full h-full object-cover" />
              </div>
            ) : (
              <div className="rounded-2xl bg-slate-100 p-4 text-sm text-slate-700">{cameraError}</div>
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
                onClick={() => {
                  setCapturedImage(null);
                  setExtractedData(null);
                  setStatusMessage('');
                }}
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
            <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-950">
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
              Usar estos datos en el asistente
            </button>
          </div>
        )}
      </div>
    </div>
  );
};
