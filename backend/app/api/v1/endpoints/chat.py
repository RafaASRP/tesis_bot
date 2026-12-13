import time
import logging
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.models.chat import ChatRequest, ChatResponse
from app.services.llm.groq_client import SESSION_STATES, process_chat_turn

router = APIRouter()
logger = logging.getLogger("govassist-chat")


class SessionResetRequest(BaseModel):
    session_id: str


@router.post("/reset")
async def reset_chat_session(payload: SessionResetRequest):
    """Purga inmediatamente los datos efímeros en RAM de una sesión (LGPDPPSO)."""
    removed = SESSION_STATES.pop(payload.session_id, None) is not None
    logger.info(f"Purga de sesión efímera solicitada: {payload.session_id} (existía={removed})")
    return {"purged": True}


@router.post("/query", response_model=ChatResponse)
async def chat_query(payload: ChatRequest):
    try:
        start = time.perf_counter()
        messages = payload.messages or []
        last_msg = messages[-1].content if messages else ""

        logger.info(
            f"Procesando historial de chat ({len(messages)} mensajes, sesión={payload.session_id}). "
            f"Último: {last_msg[:40]}..."
        )

        result = process_chat_turn(messages, session_id=payload.session_id)
        latency = round(time.perf_counter() - start, 4)

        return ChatResponse(
            reply=result["reply"],
            detected_intent=result.get("detected_intent"),
            required_data=result.get("required_data", []),
            is_fallback=result.get("is_fallback", False),
            sources=result.get("sources", ["gob.mx", "GovAssist Core Engine"]),
            latency_seconds=latency,
            action=result.get("action"),
            rpa_endpoint=result.get("rpa_endpoint"),
            rpa_payload=result.get("rpa_payload"),
            post_rpa_command=result.get("post_rpa_command"),
        )
    except Exception as e:
        logger.error(f"Error crítico en chat_query: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))
