from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

class MessageItem(BaseModel):
    role: str = Field(..., pattern="^(user|assistant|system)$", description="Rol del emisor del mensaje")
    content: str = Field(..., min_length=1, description="Contenido en texto plano del mensaje")

class ChatRequest(BaseModel):
    messages: List[MessageItem] = Field(..., description="Historial de la conversación")
    session_id: str = Field(default="default_session", description="ID efímero de la sesión de voz/texto")

class ChatResponse(BaseModel):
    reply: str = Field(..., description="Respuesta empática generada por el LLM o el fallback")
    follow_up_reply: Optional[str] = Field(
        default=None,
        description="Segundo mensaje secuencial opcional para dividir instrucciones largas"
    )
    detected_intent: Optional[str] = Field(
        default=None,
        description="Trámite detectado: curp, acta_nacimiento, semanas_imss, pasaporte"
    )
    required_data: Optional[List[str]] = Field(
        default_factory=list,
        description="Lista de entidades faltantes para ejecutar el RPA (ej. ['clave_curp'] o ['nombre', 'fecha_nacimiento'])"
    )
    is_fallback: bool = Field(default=False, description="Bandera que indica si la respuesta provino del sistema heurístico local")
    sources: Optional[List[str]] = Field(
        default_factory=list,
        description="Fuentes normativas o motores utilizados para generar la respuesta"
    )
    latency_seconds: Optional[float] = Field(
        default=None,
        description="Tiempo de respuesta del motor conversacional en segundos"
    )
    action: Optional[str] = Field(
        default=None,
        description="Acción sugerida al frontend (ej. 'execute_rpa')"
    )
    rpa_endpoint: Optional[str] = Field(
        default=None,
        description="Ruta relativa del endpoint RPA a invocar (ej. '/rpa/curp/datos')"
    )
    rpa_payload: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Carga útil validada para invocar el endpoint RPA"
    )
    post_rpa_command: Optional[str] = Field(
        default=None,
        description="Comando interno para encadenar otro trámite al finalizar el actual"
    )
