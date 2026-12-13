import base64
import io
import logging
import os
from typing import Optional
from fastapi import APIRouter
from groq import Groq
from pydantic import BaseModel
from app.core.config import settings

logger = logging.getLogger("govassist-stt")
router = APIRouter()

DEFAULT_WHISPER_PROMPT = (
    "Español de México. Trámites gubernamentales: CURP de 18 caracteres, RFC, "
    "correo electrónico, nombres y apellidos mexicanos, Sí, No, correcto, incorrecto, "
    "dictar, deletrear, doble hache, doble cero."
)


class STTRequest(BaseModel):
    audio_base64: str
    mime_type: str = "audio/webm"
    prompt: Optional[str] = None


class STTResponse(BaseModel):
    transcript: Optional[str] = None
    model: Optional[str] = None
    fallback: bool = False


@router.post("/transcribe", response_model=STTResponse)
def transcribe_audio(payload: STTRequest) -> STTResponse:
    """
    Transcribe audio usando Groq Whisper (capa gratuita $0) con contexto de trámites mexicanos.
    Si no hay GROQ_API_KEY o ocurre un límite/error, retorna fallback=True sin interrumpir el flujo.
    """
    api_key = (os.getenv("GROQ_API_KEY", "") or settings.GROQ_API_KEY).strip()
    if not api_key or "invalid" in api_key.lower():
        return STTResponse(transcript=None, model=None, fallback=True)

    raw_b64 = payload.audio_base64.split(",", 1)[-1].strip()
    if not raw_b64:
        return STTResponse(transcript=None, model=None, fallback=True)

    try:
        audio_bytes = base64.b64decode(raw_b64)
        if len(audio_bytes) < 400:
            return STTResponse(transcript=None, model=None, fallback=True)

        ext = "webm"
        mime_low = payload.mime_type.lower()
        if "mp4" in mime_low or "m4a" in mime_low:
            ext = "m4a"
        elif "ogg" in mime_low:
            ext = "ogg"
        elif "wav" in mime_low:
            ext = "wav"

        audio_file = io.BytesIO(audio_bytes)
        audio_file.name = f"voice.{ext}"

        stt_model = os.getenv("GROQ_STT_MODEL", "whisper-large-v3-turbo")
        client = Groq(api_key=api_key)
        res = client.audio.transcriptions.create(
            file=(audio_file.name, audio_file.read()),
            model=stt_model,
            language="es",
            prompt=(payload.prompt or DEFAULT_WHISPER_PROMPT)[:400],
            temperature=0.0,
        )
        text = (getattr(res, "text", None) or "").strip()
        if not text:
            return STTResponse(transcript=None, model=stt_model, fallback=True)
        return STTResponse(transcript=text, model=stt_model, fallback=False)
    except Exception as e:
        logger.warning(f"Fallo STT Groq Whisper ({e}). Se usará respaldo del navegador.")
        return STTResponse(transcript=None, model=None, fallback=True)
