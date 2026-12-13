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
    genero: str = Field(..., description="Género ('Hombre', 'Mujer' o 'No binario')")
    estado: str = Field(..., description="Entidad federativa de nacimiento")
    session_id: str = Field(default="default_session", description="Identificador de sesión efímera")

class ActaNacimientoRequest(BaseModel):
    llave_usuario: Optional[str] = Field(default=None, description="Usuario de Cuenta Llave MX (número de celular o correo electrónico)")
    llave_password: Optional[str] = Field(default=None, description="Contraseña de Cuenta Llave MX (uso efímero en RAM)")
    metodo_pago: Optional[str] = Field(default="ventanilla", description="Método de pago: 'en_linea' o 'ventanilla'")
    poblacion: Optional[str] = Field(default=None, description="Población o localidad obligatoria en MetodoPago")
    rfc: Optional[str] = Field(default=None, description="RFC obligatorio para el comprobante de pago")
    curp: Optional[str] = Field(default=None, min_length=18, max_length=18)
    nombres: Optional[str] = Field(default=None)
    primer_apellido: Optional[str] = Field(default=None)
    segundo_apellido: Optional[str] = Field(default=None)
    fecha_nacimiento: Optional[str] = Field(default=None)
    estado: Optional[str] = Field(default=None)
    genero: Optional[str] = Field(default=None)
    session_id: str = Field(default="default_session")

class ActaStepRequest(BaseModel):
    session_id: str = Field(default="default_session", description="Sesión activa del navegador RPA")


class LlaveCurpStepRequest(BaseModel):
    session_id: str = Field(default="default_session")
    curp: str = Field(..., min_length=18, max_length=18, description="CURP de 18 caracteres")


class LlaveDomicilioRequest(BaseModel):
    session_id: str = Field(default="default_session")
    pais: str = Field(default="México", description="País de residencia")
    codigo_postal: str = Field(..., min_length=5, max_length=5, description="Código postal a 5 dígitos")
    calle: str = Field(..., min_length=1, description="Calle")
    num_exterior: str = Field(..., min_length=1, description="Número exterior")
    num_interior: Optional[str] = Field(default="", description="Número interior (opcional)")


class LlaveContactoRequest(BaseModel):
    session_id: str = Field(default="default_session")
    telefono: str = Field(..., min_length=10, max_length=10, description="Número de celular a 10 dígitos")
    correo: Optional[str] = Field(default="", description="Correo electrónico (opcional)")


class LlavePasswordRequest(BaseModel):
    session_id: str = Field(default="default_session")
    password: str = Field(..., min_length=8, description="Contraseña que cumple requisitos de Llave MX (solo RAM)")


class ActaTarjetaRequest(BaseModel):
    session_id: str = Field(default="default_session")
    numero_tarjeta: str = Field(..., min_length=13, max_length=19, description="Número de tarjeta VISA/Mastercard (solo RAM)")
    mes_exp: str = Field(..., min_length=1, max_length=2, description="Mes de expiración (01-12)")
    anio_exp: str = Field(..., min_length=2, max_length=4, description="Año de expiración (ej. 2027)")
    cvv: str = Field(..., min_length=3, max_length=4, description="Código de seguridad CVV/CVV2 (solo RAM)")
    titular: str = Field(..., min_length=2, description="Nombre del titular como aparece en la tarjeta")

class ActaPagoRequest(BaseModel):
    session_id: str = Field(default="default_session", description="Sesión activa del navegador RPA")
    metodo_pago: str = Field(default="ventanilla", description="'en_linea' o 'ventanilla'")
    poblacion: str = Field(..., min_length=2, description="Población o localidad obligatoria")
    rfc: str = Field(..., min_length=12, max_length=13, description="RFC obligatorio")

class LlaveMxCreateRequest(BaseModel):
    curp: str = Field(..., min_length=18, max_length=18, description="CURP del ciudadano para registro Llave MX")
    codigo_postal: str = Field(..., min_length=5, max_length=5, description="Código postal a 5 dígitos")
    correo: str = Field(..., description="Correo electrónico personal")
    telefono: str = Field(..., min_length=10, max_length=10, description="Teléfono celular a 10 dígitos")
    session_id: str = Field(default="default_session")

class SemanasImssRequest(BaseModel):
    curp: str = Field(..., min_length=18, max_length=18, description="CURP del asegurado")
    nss: str = Field(..., min_length=11, max_length=11, description="Número de Seguridad Social a 11 dígitos")
    correo: str = Field(..., description="Correo electrónico del solicitante para recepción oficial")
    telefono: str = Field(..., min_length=10, max_length=10, description="Teléfono celular registrado en el IMSS a 10 dígitos")
    session_id: str = Field(default="default_session")

class SemanasImssTokenRequest(BaseModel):
    token: str = Field(..., min_length=6, max_length=6, pattern=r"^\d{6}$", description="Número de verificación SMS de 6 dígitos enviado por el IMSS")
    session_id: str = Field(default="default_session")

class SemanasImssReporteRequest(BaseModel):
    reporte_tipo: str = Field(..., pattern="^(simple|detallado)$", description="Tipo de reporte: simple o detallado")
    session_id: str = Field(default="default_session")

class NssRequest(BaseModel):
    curp: str = Field(..., min_length=18, max_length=18, description="CURP del solicitante")
    correo: str = Field(..., description="Correo electrónico del solicitante para recepción de su NSS")
    session_id: str = Field(default="default_session")

class NssVerificationRequest(BaseModel):
    verification_url: str = Field(..., min_length=10, description="Liga de verificación enviada por el IMSS al correo")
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
    download_urls: Optional[list[str]] = Field(default=None, description="Rutas efímeras cuando el trámite genera múltiples PDFs (ej. 2 archivos del NSS)")
    requires_hitl: bool = Field(default=False, description="Bandera para delegar resolución al usuario en modal accesible")
    error_code: Optional[str] = Field(default=None, description="Código de contingencia técnica en caso de fallo")
