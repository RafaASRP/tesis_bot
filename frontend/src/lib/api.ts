export const getApiBaseUrl = (): string => {
  const envUrl = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:10000';
  const cleanBase = envUrl.replace(/\/+$/, '');
  if (cleanBase.endsWith('/api/v1')) {
    return cleanBase;
  }
  return `${cleanBase}/api/v1`;
};

let inMemorySessionId: string | null = null;

export const getEphemeralSessionId = (): string => {
  if (typeof window === 'undefined') return 'ssr_session';
  // Seguridad LGPDPPSO: nunca reutilizar session_id entre recargas de página
  try {
    window.sessionStorage.removeItem('govassist_session_id');
  } catch {
    // Ignorar restricciones de almacenamiento
  }
  if (inMemorySessionId) return inMemorySessionId;
  inMemorySessionId = `sess_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
  return inMemorySessionId;
};

export const rotateEphemeralSessionId = (): string => {
  inMemorySessionId = `sess_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
  return inMemorySessionId;
};

export const resetChatSession = (sessionId: string): void => {
  if (typeof window === 'undefined' || !sessionId) return;
  const url = `${getApiBaseUrl()}/chat/reset`;
  const payload = JSON.stringify({ session_id: sessionId });
  if (navigator.sendBeacon) {
    const blob = new Blob([payload], { type: 'application/json' });
    navigator.sendBeacon(url, blob);
    return;
  }
  fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: payload,
    keepalive: true,
  }).catch(() => {});
};

export interface ChatRequest {
  message: string;
  session_id?: string;
}

export interface ChatResponse {
  reply: string;
  follow_up_reply?: string | null;
  detected_intent?: string | null;
  required_data?: string[];
  is_fallback?: boolean;
  sources?: string[];
  latency_seconds?: number;
  action?: string | null;
  rpa_endpoint?: string | null;
  rpa_payload?: Record<string, unknown> | null;
  post_rpa_command?: string | null;
}

export interface RPAResponse {
  success: boolean;
  message: string;
  procedure: string;
  data?: Record<string, unknown> | null;
  download_url?: string | null;
  download_urls?: string[] | null;
  requires_hitl: boolean;
  error_code?: string | null;
}

export async function executeRPAProcedure(
  endpoint: string,
  payload: Record<string, unknown>
): Promise<RPAResponse> {
  const baseUrl = getApiBaseUrl();
  const normalizedEndpoint = endpoint.startsWith('/') ? endpoint : `/${endpoint}`;
  const response = await fetch(`${baseUrl}${normalizedEndpoint}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    throw new Error(`Error al ejecutar trámite (${response.status})`);
  }

  return await response.json();
}

export function getDownloadUrl(downloadPath: string): string {
  if (downloadPath.startsWith('http://') || downloadPath.startsWith('https://')) {
    return downloadPath;
  }
  const envUrl = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:10000';
  const cleanOrigin = envUrl.replace(/\/+$/, '').replace(/\/api\/v1$/, '');
  const normalized = downloadPath.startsWith('/') ? downloadPath : `/${downloadPath}`;
  return `${cleanOrigin}${normalized}`;
}

export async function sendChatMessage(data: ChatRequest): Promise<ChatResponse> {
  const baseUrl = getApiBaseUrl();
  const url = `${baseUrl}/chat/query`;

  const response = await fetch(url, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      messages: [
        {
          role: 'user',
          content: data.message,
        }
      ],
      session_id: data.session_id || getEphemeralSessionId(),
    }),
  });

  if (!response.ok) {
    throw new Error(`HTTP error! status: ${response.status}`);
  }

  return await response.json();
}

export interface TelemetryMetricsRequest {
  session_id: string;
  procedure_type: string;
  task_time_seconds: number;
  error_count: number;
  llm_latency_ms: number;
  success: 0 | 1;
  is_post_test?: boolean;
}

export async function sendTelemetryMetrics(payload: TelemetryMetricsRequest): Promise<void> {
  const baseUrl = getApiBaseUrl();
  await fetch(`${baseUrl}/telemetry/metrics`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      ...payload,
      is_post_test: payload.is_post_test ?? true,
    }),
  });
}

export function calculateSUSScore(scores: number[]): number {
  const sum = scores.reduce((acc, val, idx) => {
    return acc + (idx % 2 === 0 ? val - 1 : 5 - val);
  }, 0);
  return Math.round(sum * 2.5 * 100) / 100;
}

export async function submitSUSSurvey(sessionId: string, scores: number[]): Promise<{ sus_score?: number }> {
  const baseUrl = getApiBaseUrl();
  const globalScore = calculateSUSScore(scores);
  const response = await fetch(`${baseUrl}/telemetry/sus`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      session_id: sessionId,
      scores,
      global_score: globalScore,
    }),
  });

  if (!response.ok) {
    throw new Error(`Error al enviar encuesta SUS: ${response.status}`);
  }

  return await response.json();
}

export interface ExperimentalOCRResponse {
  success: boolean;
  is_experimental: boolean;
  message: string;
  extracted: Record<string, string | null>;
}

export async function extractDocumentFromPhoto(
  imageBase64: string,
  documentHint: string,
  sessionId: string
): Promise<ExperimentalOCRResponse> {
  const baseUrl = getApiBaseUrl();
  const response = await fetch(`${baseUrl}/experimental/ocr/extract`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      image_base64: imageBase64,
      document_hint: documentHint,
      session_id: sessionId,
    }),
  });

  if (!response.ok) {
    throw new Error(`Error en OCR experimental (${response.status})`);
  }

  return await response.json();
}

export async function transcribeAudioWithWhisper(
  audioBase64: string,
  mimeType: string,
  prompt?: string
): Promise<string | null> {
  try {
    const baseUrl = getApiBaseUrl();
    const response = await fetch(`${baseUrl}/stt/transcribe`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        audio_base64: audioBase64,
        mime_type: mimeType,
        prompt,
      }),
    });
    if (!response.ok) return null;
    const data = (await response.json()) as { transcript?: string | null; fallback?: boolean };
    return !data.fallback && data.transcript ? data.transcript : null;
  } catch {
    return null;
  }
}
