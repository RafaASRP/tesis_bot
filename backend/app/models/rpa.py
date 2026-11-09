from typing import Any, Optional
from pydantic import BaseModel, Field

class CurpClaveRequest(BaseModel):
    curp: str = Field(
        ...,
        min_length=18,
        max_length=18,
        description="Clave Única de Registro de Población a 18 caracteres",
        examples=["ROPR010416HDFSN01"]
    )
    session_id: str = Field(default="default_session", description="Identificador de sesión efímera (LGPDPPSO)")

class CurpDatosRequest(BaseModel):
    nombres: str = Field(..., min_length=2, description="Nombre o nombres de pila del solicitante")
    primer_apellido: str = Field(..., min_length=2, description="Primer apellido (apellido paterno)")
    segundo_apellido: Optional[str] = Field(default=None, description="Segundo apellido (materno) o 'No tiene'")
    fecha_nacimiento: str = Field(..., description="Fecha de nacimiento en formato canónico o numérico")
    dia: Optional[str] = Field(default=None, description="Día en dos dígitos (01-31)")
    mes: Optional[str] = Field(default=None, description="Mes en dos dígitos (01-12) o textual")
    anio: Optional[str] = Field(default=None, description="Año de nacimiento a 4 dígitos")
    genero: str = Field(..., description="Género ('Hombre' o 'Mujer')")
    estado: str = Field(..., description="Entidad federativa de nacimiento")
    session_id: str = Field(default="default_session", description="Identificador de sesión efímera")

class ActaNacimientoRequest(BaseModel):
    curp: Optional[str] = Field(default=None, min_length=18, max_length=18)
    nombres: Optional[str] = Field(default=None)
    primer_apellido: Optional[str] = Field(default=None)
    segundo_apellido: Optional[str] = Field(default=None)
    fecha_nacimiento: Optional[str] = Field(default=None)
    estado: Optional[str] = Field(default=None)
    genero: Optional[str] = Field(default=None)
    session_id: str = Field(default="default_session")

class SemanasImssRequest(BaseModel):
    curp: str = Field(..., min_length=18, max_length=18, description="CURP del asegurado")
    nss: str = Field(..., min_length=11, max_length=11, description="Número de Seguridad Social a 11 dígitos")
    correo: str = Field(..., description="Correo electrónico del solicitante para recepción oficial")
    session_id: str = Field(default="default_session")

class PasaporteRequest(BaseModel):
    curp: str = Field(..., min_length=18, max_length=18)
    vigencia_anios: int = Field(default=3, description="Vigencia solicitada (3, 6 o 10 años)")
    es_inapam: bool = Field(default=False, description="Aplica 50% de descuento INAPAM para adultos mayores de 60 años")
    session_id: str = Field(default="default_session")

class CedulaRequest(BaseModel):
    nombres: str = Field(..., min_length=2, description="Nombre(s) del profesionista")
    primer_apellido: str = Field(..., min_length=2, description="Primer apellido")
    segundo_apellido: Optional[str] = Field(default=None, description="Segundo apellido")
    session_id: str = Field(default="default_session")

class RPAResponse(BaseModel):
    success: bool = Field(..., description="Indica si la operación concluyó exitosamente")
    message: str = Field(..., description="Mensaje empático y claro en lenguaje ciudadano")
    procedure: str = Field(..., description="Nombre del trámite procesado")
    data: Optional[dict[str, Any]] = Field(default=None, description="Datos registrales obtenidos")
    download_url: Optional[str] = Field(default=None, description="Ruta efímera de descarga de PDF oficial")
    requires_hitl: bool = Field(default=False, description="Bandera para delegar resolución al usuario en modal accesible")
    error_code: Optional[str] = Field(default=None, description="Código de contingencia técnica en caso de fallo")
