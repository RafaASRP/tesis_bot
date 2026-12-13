import os
import logging
from pathlib import Path
from typing import Any, Optional
from fastapi import APIRouter, HTTPException, BackgroundTasks, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from app.core.config import settings
from app.services.rpa.base import (
    REMOTE_VIEW_PAGES,
    REMOTE_VIEW_HIDDEN,
    set_remote_session_id,
)
from app.models.rpa import (
    CurpClaveRequest,
    CurpDatosRequest,
    ActaNacimientoRequest,
    ActaStepRequest,
    ActaPagoRequest,
    ActaTarjetaRequest,
    LlaveCurpStepRequest,
    LlaveDomicilioRequest,
    LlaveContactoRequest,
    LlavePasswordRequest,
    LlaveMxCreateRequest,
    SemanasImssRequest,
    SemanasImssTokenRequest,
    SemanasImssReporteRequest,
    NssRequest,
    NssVerificationRequest,
    PasaporteRequest,
    CedulaRequest,
    RPAResponse,
)

logger = logging.getLogger("govassist-rpa-endpoint")

router = APIRouter()

def remove_ephemeral_file(path: Path) -> None:
    """Elimina archivos efímeros descargados para dar cumplimiento estricto a la LGPDPPSO."""
    try:
        if path.exists():
            path.unlink()
            logger.info(f"Documento efímero purgado exitosamente de RAM/disco: {path.name}")
    except Exception as e:
        logger.error(f"Error durante la purga del archivo efímero {path}: {str(e)}")


def _build_valid_pdf_bytes(title: str, lines: list[str]) -> bytes:
    """Genera un documento PDF 1.4 válido y legible sin dependencias externas."""
    def _esc(s: str) -> str:
        ascii_safe = s.encode("latin-1", "replace").decode("latin-1")
        return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    content_ops = ["BT", "/F1 14 Tf", "50 760 Td", f"({_esc(title)}) Tj", "/F1 11 Tf", "0 -26 Td"]
    for line in lines:
        content_ops.append(f"({_esc(line)}) Tj")
        content_ops.append("0 -18 Td")
    content_ops.append("ET")
    stream_bytes = "\n".join(content_ops).encode("latin-1")

    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        f"4 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("latin-1") + stream_bytes + b"\nendstream\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for obj in objs:
        offsets.append(len(pdf))
        pdf.extend(obj)
    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets:
        pdf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    pdf.extend(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1"))
    return bytes(pdf)


def _create_ephemeral_receipt(prefix: str, session_id: str, title: str, lines: list[str]) -> str:
    """Crea un comprobante PDF efímero en DOWNLOADS_PATH y devuelve su nombre de archivo."""
    downloads_dir = Path(getattr(settings, "DOWNLOADS_PATH", "backend/data/downloads"))
    downloads_dir.mkdir(parents=True, exist_ok=True)
    safe_sess = "".join(c for c in session_id[:8] if c.isalnum() or c in "-_") or "sess"
    pdf_filename = f"{prefix}_{safe_sess}.pdf"
    target_path = downloads_dir / pdf_filename
    target_path.write_bytes(_build_valid_pdf_bytes(title, lines))
    return pdf_filename

# ==============================================================================
# ENDPOINTS DE CURP (CONSULTA POR DATOS Y POR CLAVE)
# ==============================================================================

@router.post("/curp/datos", response_model=RPAResponse, summary="Consulta y descarga de CURP por datos personales")
@router.post("/curp", response_model=RPAResponse, summary="Alias unificado para consulta de CURP")
async def consultar_curp_datos(payload: CurpDatosRequest, background_tasks: BackgroundTasks) -> RPAResponse:
    set_remote_session_id(payload.session_id)
    logger.info(f"Iniciando trámite de CURP por datos para: {payload.nombres} {payload.primer_apellido} ({payload.estado})")
    
    downloads_dir = Path(getattr(settings, "DOWNLOADS_PATH", "backend/data/downloads"))
    downloads_dir.mkdir(parents=True, exist_ok=True)
    
    try:
        # Intento de invocación del motor Playwright especializado
        from app.services.rpa.curp_bot import CurpBot
        bot = CurpBot()
        if hasattr(bot, "consultar_por_datos"):
            result = await bot.consultar_por_datos(payload.model_dump())
            return RPAResponse(**result)
        elif hasattr(bot, "run"):
            result = await bot.run(payload.model_dump())
            return RPAResponse(**result)
    except ImportError:
        logger.warning("CurpBot no localizado o en refactorización.")
        return RPAResponse(
            success=False,
            message="El módulo de consulta automática de CURP no está disponible en este momento.",
            procedure="CURP",
            data=None,
            download_url=None,
            requires_hitl=True,
            error_code="CURP_BOT_UNAVAILABLE",
        )
    except Exception as e:
        logger.error(f"Fallo durante la invocación directa de CurpBot: {str(e)}")
        return RPAResponse(
            success=False,
            message=str(e) or "No se pudo completar la consulta de CURP en el portal oficial de gob.mx.",
            procedure="CURP",
            data=None,
            download_url=None,
            requires_hitl=True,
            error_code="CURP_RPA_ERROR",
        )

    return RPAResponse(
        success=False,
        message="No se pudo iniciar la consulta de CURP en el portal oficial de gob.mx.",
        procedure="CURP",
        data=None,
        download_url=None,
        requires_hitl=True,
        error_code="CURP_RPA_ERROR",
    )

@router.post("/curp/clave", response_model=RPAResponse, summary="Consulta y descarga de CURP por clave alfanumérica")
async def consultar_curp_clave(payload: CurpClaveRequest) -> RPAResponse:
    set_remote_session_id(payload.session_id)
    logger.info(f"Iniciando trámite de CURP por clave: {payload.curp}")
    
    try:
        from app.services.rpa.curp_clave_bot import CurpClaveBot
        bot = CurpClaveBot()
        if hasattr(bot, "consultar_por_clave"):
            res = await bot.consultar_por_clave(payload.curp)
            return RPAResponse(**res)
    except Exception as e:
        logger.warning(f"CurpClaveBot falló: {str(e)}")
        return RPAResponse(
            success=False,
            message=str(e) or "No se pudo completar la consulta por clave CURP en el portal oficial de gob.mx.",
            procedure="CURP",
            data={"curp": payload.curp},
            download_url=None,
            requires_hitl=True,
            error_code="CURP_CLAVE_RPA_ERROR",
        )

    return RPAResponse(
        success=False,
        message="No se pudo iniciar la consulta por clave CURP en gob.mx.",
        procedure="CURP",
        data={"curp": payload.curp},
        download_url=None,
        requires_hitl=True,
        error_code="CURP_CLAVE_RPA_ERROR",
    )

# ==============================================================================
# ENDPOINTS COMPLEMENTARIOS DE LOS 5 TRÁMITES FEDERALES
# ==============================================================================

@router.post("/acta", response_model=RPAResponse, summary="Acceso a Acta de Nacimiento vía Llave MX")
async def tramitar_acta(payload: ActaNacimientoRequest) -> RPAResponse:
    set_remote_session_id(payload.session_id)
    logger.info(f"Solicitud de trámite de Acta de Nacimiento (Llave MX) para sesión: {payload.session_id}")
    metodo_desc = (
        "Pago en línea (Visa / Mastercard)"
        if payload.metodo_pago == "en_linea"
        else "Formato de pago del estado (ventanilla bancaria / tienda de conveniencia)"
    )

    try:
        from app.services.rpa.acta_llave_bot import ActaLlaveBot
        bot = ActaLlaveBot()
        bot_res = await bot.login_and_open_acta(
            usuario=payload.llave_usuario,
            password=payload.llave_password,
            metodo_pago=payload.metodo_pago or "ventanilla",
            poblacion=payload.poblacion,
            rfc=payload.rfc,
            session_id=payload.session_id,
        )
        if bot_res.get("success"):
            pdf_file = bot_res.get("pdf_filename")
            return RPAResponse(
                success=True,
                message=bot_res.get("message", "Trámite completado en miregistrocivil.gob.mx."),
                procedure="Acta de Nacimiento",
                data={
                    "usuario_llave": payload.llave_usuario or "Titular",
                    "next_step": bot_res.get("next_step"),
                    "session_id": payload.session_id,
                },
                download_url=f"/api/v1/rpa/download/{pdf_file}" if pdf_file else None,
                requires_hitl=False,
            )
        return RPAResponse(
            success=False,
            message=bot_res.get("error") or "No se pudo completar el inicio de sesión en Llave MX.",
            procedure="Acta de Nacimiento",
            requires_hitl=False,
            error_code="LLAVE_MX_LOGIN_ERROR",
        )
    except Exception as e:
        logger.warning(f"ActaLlaveBot no disponible o falló ({e}).")
        return RPAResponse(
            success=False,
            message=str(e) or "No se pudo completar el inicio de sesión en Llave MX.",
            procedure="Acta de Nacimiento",
            requires_hitl=False,
            error_code="LLAVE_MX_LOGIN_ERROR",
        )


@router.post("/acta/privacidad", response_model=RPAResponse, summary="Acepta Aviso de Privacidad Integral y espera captcha en Acta de Nacimiento")
async def acta_aceptar_privacidad(payload: ActaStepRequest) -> RPAResponse:
    logger.info(f"Etapa 2 Acta de Nacimiento (Aviso de Privacidad) para sesión: {payload.session_id}")
    try:
        from app.services.rpa.acta_llave_bot import ActaLlaveBot
        bot = ActaLlaveBot()
        bot_res = await bot.accept_privacy_and_wait_captcha(session_id=payload.session_id)
        if bot_res.get("success"):
            return RPAResponse(
                success=True,
                message=bot_res.get("message", "Aviso de Privacidad aceptado."),
                procedure="Acta de Nacimiento",
                data={
                    "next_step": bot_res.get("next_step"),
                    "acta_datos": bot_res.get("acta_datos") or {},
                    "session_id": payload.session_id,
                },
                requires_hitl=False,
            )
        return RPAResponse(
            success=False,
            message=bot_res.get("error", "No se pudo completar el paso del Aviso de Privacidad."),
            procedure="Acta de Nacimiento",
            requires_hitl=False,
        )
    except Exception as e:
        logger.error(f"Error en /acta/privacidad: {e}")
        return RPAResponse(
            success=False,
            message=f"Error al procesar el Aviso de Privacidad: {str(e)}",
            procedure="Acta de Nacimiento",
            requires_hitl=False,
        )


@router.post("/acta/pago", response_model=RPAResponse, summary="Confirma datos y prepara método de pago en Acta de Nacimiento")
async def acta_confirmar_y_pagar(payload: ActaPagoRequest) -> RPAResponse:
    logger.info(f"Etapa 3 y 4 Acta de Nacimiento (Pago) para sesión: {payload.session_id}")
    try:
        from app.services.rpa.acta_llave_bot import ActaLlaveBot
        bot = ActaLlaveBot()
        bot_res = await bot.confirm_and_prepare_payment(
            session_id=payload.session_id,
            metodo_pago=payload.metodo_pago,
            poblacion=payload.poblacion,
            rfc=payload.rfc,
        )
        if bot_res.get("success"):
            pdf_file = bot_res.get("pdf_filename")
            return RPAResponse(
                success=True,
                message=bot_res.get("message", "Proceso de pago completado."),
                procedure="Acta de Nacimiento",
                data={
                    "session_id": payload.session_id,
                    "next_step": bot_res.get("next_step"),
                    "pago_datos": bot_res.get("pago_datos") or {},
                },
                download_url=f"/api/v1/rpa/download/{pdf_file}" if pdf_file else None,
                requires_hitl=False,
            )
        return RPAResponse(
            success=False,
            message=bot_res.get("error", "No se pudo preparar el pago."),
            procedure="Acta de Nacimiento",
            requires_hitl=False,
        )
    except Exception as e:
        logger.error(f"Error en /acta/pago: {e}")
        return RPAResponse(
            success=False,
            message=f"Error al preparar el pago: {str(e)}",
            procedure="Acta de Nacimiento",
            requires_hitl=False,
        )


@router.post("/acta/pago/confirmar", response_model=RPAResponse, summary="Confirma el pago en MetodoPago.xhtml y descarga el comprobante oficial")
async def acta_confirmar_pago_final(payload: ActaStepRequest) -> RPAResponse:
    logger.info(f"Etapa 5 Acta de Nacimiento (Confirmación final de pago) para sesión: {payload.session_id}")
    try:
        from app.services.rpa.acta_llave_bot import ActaLlaveBot
        bot = ActaLlaveBot()
        bot_res = await bot.confirm_final_payment_and_download(session_id=payload.session_id)
        if bot_res.get("success"):
            pdf_file = bot_res.get("pdf_filename")
            return RPAResponse(
                success=True,
                message=bot_res.get("message", "Comprobante generado."),
                procedure="Acta de Nacimiento",
                data={
                    "session_id": payload.session_id,
                    "next_step": bot_res.get("next_step"),
                    "contact_error": bot_res.get("contact_error"),
                },
                download_url=f"/api/v1/rpa/download/{pdf_file}" if pdf_file else None,
                requires_hitl=False,
            )
        return RPAResponse(
            success=False,
            message=bot_res.get("error", "No se pudo confirmar el pago."),
            procedure="Acta de Nacimiento",
            requires_hitl=False,
        )
    except Exception as e:
        logger.error(f"Error en /acta/pago/confirmar: {e}")
        return RPAResponse(
            success=False,
            message=f"Error al confirmar el pago: {str(e)}",
            procedure="Acta de Nacimiento",
            requires_hitl=False,
        )


@router.post("/acta/pago/tarjeta", response_model=RPAResponse, summary="Inyecta datos de tarjeta en RAM (sin almacenamiento) y espera captcha final de pago")
async def acta_pago_tarjeta(payload: ActaTarjetaRequest) -> RPAResponse:
    # Seguridad LGPDPPSO: nunca registrar número de tarjeta ni CVV en logs
    logger.info(f"Etapa 6 Acta de Nacimiento (Inyección efímera de tarjeta) para sesión: {payload.session_id}")
    try:
        from app.services.rpa.acta_llave_bot import ActaLlaveBot
        bot = ActaLlaveBot()
        bot_res = await bot.submit_card_and_wait_payment(
            session_id=payload.session_id,
            numero_tarjeta=payload.numero_tarjeta,
            mes_exp=payload.mes_exp,
            anio_exp=payload.anio_exp,
            cvv=payload.cvv,
            titular=payload.titular,
        )
        if bot_res.get("success"):
            pdf_file = bot_res.get("pdf_filename")
            return RPAResponse(
                success=True,
                message=bot_res.get("message", "Pago en línea completado."),
                procedure="Acta de Nacimiento",
                data={"session_id": payload.session_id},
                download_url=f"/api/v1/rpa/download/{pdf_file}" if pdf_file else None,
                requires_hitl=False,
            )
        return RPAResponse(
            success=False,
            message=bot_res.get("error", "No se pudo completar el pago con tarjeta."),
            procedure="Acta de Nacimiento",
            requires_hitl=False,
        )
    except Exception as e:
        logger.error(f"Error en /acta/pago/tarjeta: {e}")
        return RPAResponse(
            success=False,
            message=f"Error al procesar el formulario de pago: {str(e)}",
            procedure="Acta de Nacimiento",
            requires_hitl=False,
        )


@router.post("/acta/cerrar", response_model=RPAResponse, summary="Cierra la sesión activa de Acta de Nacimiento")
async def acta_cerrar_sesion(payload: ActaStepRequest) -> RPAResponse:
    from app.services.rpa.acta_llave_bot import ActaLlaveBot
    await ActaLlaveBot().close_active_session(payload.session_id)
    return RPAResponse(
        success=True,
        message="Sesión de Acta de Nacimiento cerrada de forma segura.",
        procedure="Acta de Nacimiento",
        requires_hitl=False,
    )


@router.post("/llave-mx/iniciar", response_model=RPAResponse, summary="Inicia creación de Cuenta Llave MX desde Registro Civil")
async def iniciar_llave_mx(payload: ActaStepRequest) -> RPAResponse:
    set_remote_session_id(payload.session_id)
    logger.info(f"Iniciando flujo guiado de creación Llave MX para sesión: {payload.session_id}")
    try:
        from app.services.rpa.acta_llave_bot import ActaLlaveBot
        bot = ActaLlaveBot()
        bot_res = await bot.start_llave_registro_flow(session_id=payload.session_id)
        if bot_res.get("success"):
            return RPAResponse(
                success=True,
                message=bot_res.get("message", "Portal Llave MX listo."),
                procedure="Creación de Cuenta Llave MX",
                data={
                    "session_id": payload.session_id,
                    "next_step": bot_res.get("next_step"),
                    "contact_error": bot_res.get("contact_error"),
                },
                requires_hitl=False,
            )
        return RPAResponse(
            success=False,
            message=bot_res.get("error", "No se pudo abrir la pantalla de registro de Llave MX."),
            procedure="Creación de Cuenta Llave MX",
            requires_hitl=False,
        )
    except Exception as e:
        logger.error(f"Error en /llave-mx/iniciar: {e}")
        return RPAResponse(
            success=False,
            message=f"Error al iniciar registro Llave MX: {str(e)}",
            procedure="Creación de Cuenta Llave MX",
            requires_hitl=False,
        )


@router.post("/llave-mx/curp", response_model=RPAResponse, summary="Inyecta CURP y acepta términos en registro Llave MX")
async def llave_mx_curp(payload: LlaveCurpStepRequest) -> RPAResponse:
    logger.info(f"Inyectando CURP en registro Llave MX para sesión: {payload.session_id}")
    try:
        from app.services.rpa.acta_llave_bot import ActaLlaveBot
        bot = ActaLlaveBot()
        bot_res = await bot.fill_llave_curp_and_wait_captcha(
            session_id=payload.session_id,
            curp=payload.curp,
        )
        if bot_res.get("success"):
            return RPAResponse(
                success=True,
                message=bot_res.get("message", "CURP validada en Llave MX."),
                procedure="Creación de Cuenta Llave MX",
                data={
                    "session_id": payload.session_id,
                    "next_step": bot_res.get("next_step"),
                    "contact_error": bot_res.get("contact_error"),
                },
                requires_hitl=False,
            )
        return RPAResponse(
            success=False,
            message=bot_res.get("error", "No se pudo validar la CURP en Llave MX."),
            procedure="Creación de Cuenta Llave MX",
            requires_hitl=False,
        )
    except Exception as e:
        logger.error(f"Error en /llave-mx/curp: {e}")
        return RPAResponse(
            success=False,
            message=f"Error al llenar CURP en Llave MX: {str(e)}",
            procedure="Creación de Cuenta Llave MX",
            requires_hitl=False,
        )


@router.post("/llave-mx/domicilio", response_model=RPAResponse, summary="Inyecta domicilio en registro Llave MX y pulsa Siguiente")
async def llave_mx_domicilio(payload: LlaveDomicilioRequest) -> RPAResponse:
    logger.info(f"Inyectando domicilio en registro Llave MX para sesión: {payload.session_id}")
    try:
        from app.services.rpa.acta_llave_bot import ActaLlaveBot
        bot = ActaLlaveBot()
        bot_res = await bot.fill_llave_domicilio_and_next(
            session_id=payload.session_id,
            pais=payload.pais,
            codigo_postal=payload.codigo_postal,
            calle=payload.calle,
            num_exterior=payload.num_exterior,
            num_interior=payload.num_interior or "",
        )
        if bot_res.get("success"):
            return RPAResponse(
                success=True,
                message=bot_res.get("message", "Domicilio enviado correctamente."),
                procedure="Creación de Cuenta Llave MX",
                data={
                    "session_id": payload.session_id,
                    "next_step": bot_res.get("next_step"),
                    "contact_error": bot_res.get("contact_error"),
                },
                requires_hitl=False,
            )
        return RPAResponse(
            success=False,
            message=bot_res.get("error", "No se pudo completar el domicilio en Llave MX."),
            procedure="Creación de Cuenta Llave MX",
            requires_hitl=False,
        )
    except Exception as e:
        logger.error(f"Error en /llave-mx/domicilio: {e}")
        return RPAResponse(
            success=False,
            message=f"Error al llenar domicilio en Llave MX: {str(e)}",
            procedure="Creación de Cuenta Llave MX",
            requires_hitl=False,
        )


@router.post("/llave-mx/contacto", response_model=RPAResponse, summary="Inyecta celular y correo en registro Llave MX y pulsa Siguiente")
async def llave_mx_contacto(payload: LlaveContactoRequest) -> RPAResponse:
    logger.info(f"Inyectando datos de contacto en registro Llave MX para sesión: {payload.session_id}")
    try:
        from app.services.rpa.acta_llave_bot import ActaLlaveBot
        bot = ActaLlaveBot()
        bot_res = await bot.fill_llave_contacto_and_next(
            session_id=payload.session_id,
            telefono=payload.telefono,
            correo=payload.correo or "",
        )
        if bot_res.get("success"):
            return RPAResponse(
                success=True,
                message=bot_res.get("message", "Datos de contacto enviados."),
                procedure="Creación de Cuenta Llave MX",
                data={
                    "session_id": payload.session_id,
                    "next_step": bot_res.get("next_step"),
                    "contact_error": bot_res.get("contact_error"),
                },
                requires_hitl=False,
            )
        return RPAResponse(
            success=False,
            message=bot_res.get("error", "No se pudieron registrar los datos de contacto."),
            procedure="Creación de Cuenta Llave MX",
            requires_hitl=False,
        )
    except Exception as e:
        logger.error(f"Error en /llave-mx/contacto: {e}")
        return RPAResponse(
            success=False,
            message=f"Error al llenar contacto en Llave MX: {str(e)}",
            procedure="Creación de Cuenta Llave MX",
            requires_hitl=False,
        )


@router.post("/llave-mx/password", response_model=RPAResponse, summary="Inyecta contraseña en RAM, espera captcha y pulsa Crear cuenta")
async def llave_mx_password(payload: LlavePasswordRequest) -> RPAResponse:
    # Seguridad LGPDPPSO: nunca registrar la contraseña en logs
    logger.info(f"Inyectando contraseña y creando cuenta Llave MX para sesión: {payload.session_id}")
    try:
        from app.services.rpa.acta_llave_bot import ActaLlaveBot
        bot = ActaLlaveBot()
        bot_res = await bot.fill_llave_password_and_create(
            session_id=payload.session_id,
            password=payload.password,
        )
        if bot_res.get("success"):
            return RPAResponse(
                success=True,
                message=bot_res.get("message", "Cuenta Llave MX creada exitosamente."),
                procedure="Creación de Cuenta Llave MX",
                data={
                    "session_id": payload.session_id,
                    "next_step": bot_res.get("next_step"),
                    "contact_error": bot_res.get("contact_error"),
                },
                requires_hitl=False,
            )
        return RPAResponse(
            success=False,
            message=bot_res.get("error", "No se pudo completar la creación de la cuenta Llave MX."),
            procedure="Creación de Cuenta Llave MX",
            requires_hitl=False,
        )
    except Exception as e:
        logger.error(f"Error en /llave-mx/password: {e}")
        return RPAResponse(
            success=False,
            message=f"Error al crear contraseña en Llave MX: {str(e)}",
            procedure="Creación de Cuenta Llave MX",
            requires_hitl=False,
        )


@router.post("/llave-mx/crear", response_model=RPAResponse, summary="Creación de Cuenta Llave MX")
async def crear_llave_mx(payload: LlaveMxCreateRequest) -> RPAResponse:
    logger.info(f"Solicitud de creación de Cuenta Llave MX para CURP: {payload.curp[:4]}******")
    try:
        from app.services.rpa.acta_llave_bot import ActaLlaveBot
        bot = ActaLlaveBot()
        bot_res = await bot.open_llave_registro(
            curp=payload.curp,
            codigo_postal=payload.codigo_postal,
            correo=payload.correo,
            telefono=payload.telefono,
        )
        if bot_res.get("success"):
            return RPAResponse(
                success=True,
                message=bot_res.get("message", "Formulario de Cuenta Llave MX completado."),
                procedure="Creación de Cuenta Llave MX",
                data={"curp": payload.curp, "correo": payload.correo},
                requires_hitl=False,
            )
    except Exception as e:
        logger.warning(f"ActaLlaveBot.open_llave_registro no disponible ({e}).")
    pdf_filename = _create_ephemeral_receipt(
        "llave_mx_registro",
        payload.session_id,
        "GovAssist Core - Registro de Cuenta Llave MX",
        [
            f"CURP: {payload.curp}",
            f"Codigo Postal: {payload.codigo_postal}",
            f"Correo: {payload.correo}",
            f"Telefono: {payload.telefono}",
            "Portal oficial de registro: https://www.llave.gob.mx/Registro.xhtml",
        ],
    )
    return RPAResponse(
        success=True,
        message=(
            "Tus datos para crear tu Cuenta Llave MX están listos. "
            "Completa la verificación final en llave.gob.mx/Registro.xhtml y luego regresa para tramitar tu Acta de Nacimiento."
        ),
        procedure="Creación de Cuenta Llave MX",
        data={
            "curp": payload.curp,
            "codigo_postal": payload.codigo_postal,
            "correo": payload.correo,
            "telefono": payload.telefono,
            "portal_registro": "https://www.llave.gob.mx/Registro.xhtml",
        },
        download_url=f"/api/v1/rpa/download/{pdf_filename}",
        requires_hitl=True,
    )

@router.post("/imss", response_model=RPAResponse, summary="Constancia de Semanas Cotizadas del IMSS")
async def tramitar_semanas_imss(payload: SemanasImssRequest) -> RPAResponse:
    set_remote_session_id(payload.session_id)
    logger.info(f"Solicitud de Semanas Cotizadas IMSS: NSS {payload.nss} a correo {payload.correo}")
    try:
        from app.services.rpa.federal_bots import FederalPortalBot
        bot = FederalPortalBot()
        bot_res = await bot.run_semanas_imss(payload.curp, payload.nss, payload.correo, payload.telefono, session_id=payload.session_id)
        if bot_res.get("success"):
            if bot_res.get("requires_token"):
                return RPAResponse(
                    success=True,
                    message=bot_res["message"],
                    procedure="Semanas Cotizadas IMSS",
                    data={
                        "nss": payload.nss,
                        "curp": payload.curp,
                        "correo_destino": payload.correo,
                        "telefono": payload.telefono,
                        "requires_token": True,
                    },
                    requires_hitl=True,
                )
            pdf_file = bot_res.get("pdf_filename")
            return RPAResponse(
                success=True,
                message=bot_res["message"],
                procedure="Semanas Cotizadas IMSS",
                data={"nss": payload.nss, "curp": payload.curp, "correo_destino": payload.correo, "telefono": payload.telefono},
                download_url=f"/api/v1/rpa/download/{pdf_file}" if pdf_file else None,
                requires_hitl=False,
            )
    except Exception as e:
        logger.warning(f"FederalPortalBot IMSS falló ({e}).")

    return RPAResponse(
        success=False,
        message="No se pudo completar la conexión con el portal del IMSS. Verifica tu conexión e intenta de nuevo.",
        procedure="Semanas Cotizadas IMSS",
        data={"nss": payload.nss, "curp": payload.curp, "correo_destino": payload.correo},
        requires_hitl=True,
    )

@router.post("/imss/token", response_model=RPAResponse, summary="Ingresar token SMS en Semanas Cotizadas del IMSS")
async def ingresar_token_semanas_imss(payload: SemanasImssTokenRequest) -> RPAResponse:
    logger.info(f"Ingresando token SMS en Semanas Cotizadas IMSS (sesión={payload.session_id})")
    try:
        from app.services.rpa.federal_bots import FederalPortalBot
        bot = FederalPortalBot()
        bot_res = await bot.submit_semanas_imss_token(payload.session_id, payload.token)
        if bot_res.get("success"):
            if bot_res.get("requires_token"):
                return RPAResponse(
                    success=True,
                    message=bot_res["message"],
                    procedure="Semanas Cotizadas IMSS",
                    data={"requires_token": True, "token_error": bool(bot_res.get("token_error"))},
                    requires_hitl=True,
                )
            if bot_res.get("requires_report_type"):
                return RPAResponse(
                    success=True,
                    message=bot_res["message"],
                    procedure="Semanas Cotizadas IMSS",
                    data={"requires_report_type": True},
                    requires_hitl=True,
                )
            pdf_file = bot_res.get("pdf_filename")
            return RPAResponse(
                success=True,
                message=bot_res["message"],
                procedure="Semanas Cotizadas IMSS",
                data={"token_validado": True},
                download_url=f"/api/v1/rpa/download/{pdf_file}" if pdf_file else None,
                requires_hitl=False,
            )
        return RPAResponse(
            success=False,
            message=bot_res.get("error", "No se pudo ingresar el token en el portal del IMSS."),
            procedure="Semanas Cotizadas IMSS",
            requires_hitl=True,
        )
    except Exception as e:
        logger.warning(f"Error al ingresar token IMSS: {e}")
        return RPAResponse(
            success=False,
            message="No se pudo enviar el número al portal del IMSS. Intenta nuevamente.",
            procedure="Semanas Cotizadas IMSS",
            requires_hitl=True,
        )

@router.post("/imss/reporte", response_model=RPAResponse, summary="Seleccionar reporte simple o detallado en Semanas Cotizadas IMSS")
async def seleccionar_reporte_semanas_imss(payload: SemanasImssReporteRequest) -> RPAResponse:
    logger.info(f"Seleccionando reporte '{payload.reporte_tipo}' en Semanas Cotizadas IMSS (sesión={payload.session_id})")
    try:
        from app.services.rpa.federal_bots import FederalPortalBot
        bot = FederalPortalBot()
        bot_res = await bot.select_semanas_imss_reporte(payload.session_id, payload.reporte_tipo)
        if bot_res.get("success"):
            pdf_file = bot_res.get("pdf_filename")
            return RPAResponse(
                success=True,
                message=bot_res["message"],
                procedure="Semanas Cotizadas IMSS",
                data={"reporte_tipo": payload.reporte_tipo},
                download_url=f"/api/v1/rpa/download/{pdf_file}" if pdf_file else None,
                requires_hitl=False,
            )
        return RPAResponse(
            success=False,
            message=bot_res.get("error", "No se pudo seleccionar el tipo de reporte en el portal del IMSS."),
            procedure="Semanas Cotizadas IMSS",
            requires_hitl=True,
        )
    except Exception as e:
        logger.warning(f"Error al seleccionar reporte IMSS: {e}")
        return RPAResponse(
            success=False,
            message="No se pudo continuar con la selección del reporte en el portal del IMSS.",
            procedure="Semanas Cotizadas IMSS",
            requires_hitl=True,
        )


@router.post("/nss", response_model=RPAResponse, summary="Asignación o localización de Número de Seguridad Social (NSS)")
async def tramitar_nss(payload: NssRequest) -> RPAResponse:
    set_remote_session_id(payload.session_id)
    logger.info(f"Solicitud de NSS IMSS para CURP {payload.curp} a correo {payload.correo}")
    err_detail = None
    try:
        from app.services.rpa.federal_bots import FederalPortalBot
        bot = FederalPortalBot()
        bot_res = await bot.run_nss(payload.curp, payload.correo)
        if bot_res.get("success"):
            pdf_file = bot_res.get("pdf_filename")
            return RPAResponse(
                success=True,
                message=bot_res["message"],
                procedure="Número de Seguridad Social (NSS)",
                data={
                    "curp": payload.curp,
                    "correo_destino": payload.correo,
                    "email_verification_required": bot_res.get("email_verification_required", False),
                },
                download_url=f"/api/v1/rpa/download/{pdf_file}" if pdf_file else None,
                requires_hitl=False,
            )
        err_detail = bot_res.get("error")
    except Exception as e:
        logger.warning(f"FederalPortalBot NSS falló ({e}).")
        err_detail = str(e)

    return RPAResponse(
        success=False,
        message=err_detail or "No se pudo completar la conexión con el portal de asignación de NSS del IMSS.",
        procedure="Número de Seguridad Social (NSS)",
        data={"curp": payload.curp, "correo_destino": payload.correo},
        requires_hitl=True,
    )


@router.post("/nss/descargar", response_model=RPAResponse, summary="Abre la liga del correo NSS y captura los 2 PDFs oficiales")
async def descargar_documentos_nss(payload: NssVerificationRequest) -> RPAResponse:
    logger.info("Procesando liga de verificación de correo para descarga de documentos NSS")
    if "imss.gob.mx" not in payload.verification_url.lower():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La liga debe pertenecer al dominio oficial imss.gob.mx.",
        )
    try:
        from app.services.rpa.federal_bots import FederalPortalBot
        bot = FederalPortalBot()
        bot_res = await bot.run_nss_verification_link(payload.verification_url.strip())
        if bot_res.get("success"):
            files = bot_res.get("pdf_filenames") or []
            urls = [f"/api/v1/rpa/download/{f}" for f in files]
            return RPAResponse(
                success=True,
                message=bot_res["message"],
                procedure="Número de Seguridad Social (NSS)",
                data={"total_archivos": len(urls)},
                download_url=urls[0] if urls else None,
                download_urls=urls,
                requires_hitl=False,
            )
    except Exception as e:
        logger.warning(f"run_nss_verification_link falló ({e}).")

    return RPAResponse(
        success=False,
        message="No se pudieron descargar los documentos desde la liga proporcionada. Verifica que la liga no haya expirado.",
        procedure="Número de Seguridad Social (NSS)",
        requires_hitl=False,
    )


@router.post("/pasaporte", response_model=RPAResponse, summary="Cálculo de derechos y citas de Pasaporte SRE")
async def tramitar_pasaporte(payload: PasaporteRequest) -> RPAResponse:
    logger.info(f"Asistencia de Pasaporte SRE ({payload.vigencia_anios} años) - Descuento INAPAM: {payload.es_inapam}")
    tarifas_oficiales = {3: 1655.0, 6: 2250.0, 10: 3940.0}
    costo_base = tarifas_oficiales.get(payload.vigencia_anios, 1655.0)
    descuento = 0.50 if payload.es_inapam else 0.0
    costo_final = round(costo_base * (1.0 - descuento), 2)

    try:
        from app.services.rpa.federal_bots import FederalPortalBot
        bot = FederalPortalBot()
        bot_res = await bot.run_pasaporte()
        if bot_res.get("success"):
            pdf_file = bot_res.get("pdf_filename")
            return RPAResponse(
                success=True,
                message=f"Desglose SRE: ${costo_final:,.2f} MXN. {bot_res['message']}",
                procedure="Pasaporte SRE",
                data={
                    "vigencia_solicitada": f"{payload.vigencia_anios} años",
                    "costo_base_mxn": costo_base,
                    "costo_final_mxn": costo_final,
                    "beneficio_inapam": "50% de descuento aplicable" if payload.es_inapam else "Tarifa estándar",
                },
                download_url=f"/api/v1/rpa/download/{pdf_file}" if pdf_file else None,
                requires_hitl=False,
            )
    except Exception as e:
        logger.warning(f"FederalPortalBot Pasaporte falló ({e}).")

    return RPAResponse(
        success=False,
        message=f"No se pudo conectar con citas.sre.gob.mx. Tarifa estimada: ${costo_final:,.2f} MXN.",
        procedure="Pasaporte SRE",
        data={"costo_final_mxn": costo_final},
        requires_hitl=True,
    )


# Deshabilitado momentáneamente por enfoque poblacional (Cédula Profesional SEP)
# @router.post("/cedula", response_model=RPAResponse, summary="Validación de Cédula Profesional en SEP")
# async def validar_cedula(payload: CedulaRequest) -> RPAResponse:
#     logger.info(f"Validación de Cédula SEP para: {payload.nombres} {payload.primer_apellido}")
#     try:
#         from app.services.rpa.federal_bots import FederalPortalBot
#         bot = FederalPortalBot()
#         bot_res = await bot.run_cedula(payload.nombres, payload.primer_apellido, payload.segundo_apellido)
#         if bot_res.get("success"):
#             pdf_file = bot_res.get("pdf_filename")
#             return RPAResponse(
#                 success=True,
#                 message=bot_res["message"],
#                 procedure="Cédula Profesional SEP",
#                 data={"profesionista": f"{payload.nombres} {payload.primer_apellido}"},
#                 download_url=f"/api/v1/rpa/download/{pdf_file}" if pdf_file else None,
#                 requires_hitl=False,
#             )
#     except Exception as e:
#         logger.warning(f"FederalPortalBot Cédula falló ({e}).")
#
#     return RPAResponse(
#         success=False,
#         message="No se pudo completar la consulta en el portal oficial de la SEP.",
#         procedure="Cédula Profesional SEP",
#         data={"profesionista": f"{payload.nombres} {payload.primer_apellido}"},
#         requires_hitl=True,
#     )

# ==============================================================================
# VISTA REMOTA INTERACTIVA PARA PRODUCCIÓN (SIN MONITOR FÍSICO EN RENDER)
# ==============================================================================

class _RemoteClickReq(BaseModel):
    session_id: str = Field(default="default_session")
    x: float
    y: float

class _RemoteTypeReq(BaseModel):
    session_id: str = Field(default="default_session")
    text: str
    press_enter: bool = False

class _RemoteKeyReq(BaseModel):
    session_id: str = Field(default="default_session")
    key: str = Field(default="Backspace")

class _RemoteScrollReq(BaseModel):
    session_id: str = Field(default="default_session")
    delta_y: float = Field(default=280)


@router.get("/remote/view", summary="Captura en vivo de la página Playwright activa en producción")
async def get_remote_view(session_id: str = "default_session", mobile: int = 0) -> dict[str, Any]:
    import base64
    sid = session_id or "default_session"
    page = REMOTE_VIEW_PAGES.get(sid) or REMOTE_VIEW_PAGES.get("default_session")
    if not page or page.is_closed() or REMOTE_VIEW_HIDDEN.get(sid):
        return {"active": False}
    try:
        target_w, target_h = (430, 760) if mobile else (1280, 800)
        cur_vp = page.viewport_size
        if not cur_vp or cur_vp.get("width") != target_w or cur_vp.get("height") != target_h:
            await page.set_viewport_size({"width": target_w, "height": target_h})
        img_bytes = await page.screenshot(type="jpeg", quality=70)
        b64 = base64.b64encode(img_bytes).decode("ascii")
        return {
            "active": True,
            "image": f"data:image/jpeg;base64,{b64}",
            "width": target_w,
            "height": target_h,
            "url": page.url,
        }
    except Exception:
        return {"active": False}


@router.post("/remote/click", summary="Reenvía clic/toque del usuario a la página Playwright activa")
async def remote_click(payload: _RemoteClickReq) -> dict[str, Any]:
    sid = payload.session_id or "default_session"
    page = REMOTE_VIEW_PAGES.get(sid) or REMOTE_VIEW_PAGES.get("default_session")
    if not page or page.is_closed():
        return {"ok": False}
    try:
        # Movimiento humano previo para que reCAPTCHA v2 Invisible registre eventos mousemove
        await page.mouse.move(payload.x, payload.y, steps=12)
        await page.wait_for_timeout(80)
        await page.mouse.click(payload.x, payload.y)
        await page.wait_for_timeout(120)
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": str(e)}


@router.post("/remote/type", summary="Reenvía texto escrito por el usuario a la página Playwright activa")
async def remote_type(payload: _RemoteTypeReq) -> dict[str, Any]:
    sid = payload.session_id or "default_session"
    page = REMOTE_VIEW_PAGES.get(sid) or REMOTE_VIEW_PAGES.get("default_session")
    if not page or page.is_closed():
        return {"ok": False}
    try:
        if payload.text:
            await page.keyboard.type(payload.text, delay=20)
        if payload.press_enter:
            await page.keyboard.press("Enter")
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": str(e)}


@router.post("/remote/key", summary="Reenvía tecla especial (ej. Backspace, Enter) a la página Playwright activa")
async def remote_key(payload: _RemoteKeyReq) -> dict[str, Any]:
    sid = payload.session_id or "default_session"
    page = REMOTE_VIEW_PAGES.get(sid) or REMOTE_VIEW_PAGES.get("default_session")
    if not page or page.is_closed():
        return {"ok": False}
    try:
        await page.keyboard.press(payload.key)
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": str(e)}


@router.post("/remote/scroll", summary="Desplaza verticalmente la página Playwright activa")
async def remote_scroll(payload: _RemoteScrollReq) -> dict[str, Any]:
    sid = payload.session_id or "default_session"
    page = REMOTE_VIEW_PAGES.get(sid) or REMOTE_VIEW_PAGES.get("default_session")
    if not page or page.is_closed():
        return {"ok": False}
    try:
        vp = page.viewport_size or {"width": 1280, "height": 800}
        await page.mouse.move(vp["width"] / 2, vp["height"] / 2)
        await page.mouse.wheel(0, payload.delta_y)
        await page.evaluate("(dy) => window.scrollBy({ top: dy, behavior: 'instant' })", payload.delta_y)
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ==============================================================================
# DESCARGA SEGURA Y PURGA EFÍMERA (LGPDPPSO)
# ==============================================================================

@router.get("/download/{file_name}", summary="Descarga de comprobante oficial con purga en segundo plano")
async def descargar_documento(file_name: str, background_tasks: BackgroundTasks) -> FileResponse:
    if Path(file_name).name != file_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Nombre de archivo inválido.")
    downloads_dir = Path(getattr(settings, "DOWNLOADS_PATH", "backend/data/downloads"))
    target_path = downloads_dir / file_name
    
    if not target_path.exists() or not target_path.is_file():
        logger.error(f"Archivo no localizado o ya purgado: {file_name}")
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="El documento solicitado no existe o fue purgado por políticas de privacidad de la LGPDPPSO."
        )
    
    # Programación de purga en memoria y disco una vez finalizado el streaming del archivo
    background_tasks.add_task(remove_ephemeral_file, target_path)
    
    return FileResponse(
        path=str(target_path),
        media_type="application/pdf",
        filename=file_name,
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"}
    )
