import logging
import os
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from playwright.async_api import Page
from app.core.config import settings
from app.services.rpa.base import PlaywrightBaseEngine, REMOTE_SESSION_VAR, set_remote_view_hidden

logger = logging.getLogger(__name__)

ACTIVE_IMSS_SESSIONS: Dict[str, Tuple[PlaywrightBaseEngine, Page]] = {}


class FederalPortalBot:
    """
    Agente RPA con Human-in-the-Loop (HITL) para los portales federales oficiales:
    - Semanas Cotizadas IMSS
    - Asignación / Localización de NSS (IMSS)
    - Citas de Pasaporte (SRE)
    - Registro Nacional de Profesionistas / Cédula Profesional (SEP)
    """

    IMSS_SEMANAS_URL = "https://serviciosdigitales.imss.gob.mx/semanascotizadas-web/usuarios/IngresoAsegurado"
    IMSS_NSS_URL = "https://serviciosdigitales.imss.gob.mx/gestionAsegurados-web-externo/asignacionNSS"
    SRE_CITAS_URL = "https://citas.sre.gob.mx/"
    SEP_CEDULA_URL = "https://www.cedulaprofesional.sep.gob.mx/cedula/presidencia/indexAvanzada.action"

    def __init__(self, headless: bool = False):
        self.headless = headless
        self.download_dir = Path(getattr(settings, "DOWNLOADS_PATH", "backend/data/downloads"))
        self.download_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    async def _set_window_minimized(page: Page, minimized: bool) -> None:
        """Minimiza o restaura únicamente la ventana de esta sesión vía CDP."""
        set_remote_view_hidden(REMOTE_SESSION_VAR.get(""), minimized)
        try:
            cdp = await page.context.new_cdp_session(page)
            win = await cdp.send("Browser.getWindowForTarget")
            win_id = win["windowId"]
            if minimized:
                await cdp.send(
                    "Browser.setWindowBounds",
                    {"windowId": win_id, "bounds": {"windowState": "minimized"}},
                )
            else:
                await cdp.send(
                    "Browser.setWindowBounds",
                    {"windowId": win_id, "bounds": {"windowState": "normal", "left": 50, "top": 50, "width": 1280, "height": 800}},
                )
                await page.bring_to_front()
            await cdp.detach()
        except Exception as e:
            logger.warning(f"No se pudo cambiar estado de ventana vía CDP: {e}")

    async def _run_portal_session(
        self,
        url: str,
        procedure_name: str,
        prefix: str,
        fill_fn,
        timeout_seconds: int = 180,
        success_url_fragment: Optional[str] = None,
        refill_on_empty: bool = False,
    ) -> Dict[str, Any]:
        engine = PlaywrightBaseEngine(headless=self.headless)
        page: Optional[Page] = None
        downloaded_filename: Optional[str] = None
        reached_success_url = False

        try:
            page = await engine.create_stealth_page()

            async def _on_download(download):
                nonlocal downloaded_filename
                try:
                    fname = f"{prefix}_{uuid.uuid4().hex[:6]}.pdf"
                    await download.save_as(str(self.download_dir / fname))
                    downloaded_filename = fname
                    logger.info(f"[{procedure_name}] Documento oficial descargado: {fname}")
                except Exception as dl_err:
                    logger.warning(f"[{procedure_name}] Error guardando PDF: {dl_err}")

            page.on("download", _on_download)
            await page.goto(url, wait_until="domcontentloaded", timeout=25000)

            await fill_fn(page)

            # Esperar interacción HITL hasta que se descargue el PDF, se alcance la URL de éxito o se cierre la ventana
            for _ in range(timeout_seconds):
                if page.is_closed() or downloaded_filename:
                    break
                if success_url_fragment and success_url_fragment in page.url:
                    logger.info(f"[{procedure_name}] URL de validación detectada: {page.url}")
                    reached_success_url = True
                    break
                if refill_on_empty:
                    try:
                        curp_el = page.locator('input[id*="curp"], input[name*="curp"]').first
                        nss_el = page.locator('input[id*="nss"], input[name*="nss"]').first
                        if (
                            await curp_el.count() > 0
                            and await curp_el.is_visible()
                            and await nss_el.count() > 0
                            and await nss_el.is_visible()
                        ):
                            curp_val = (await curp_el.input_value()).strip()
                            nss_val = (await nss_el.input_value()).strip()
                            if not curp_val and not nss_val:
                                logger.info(f"[{procedure_name}] Formulario vacío detectado (ej. error de captcha); rellenando datos automáticamente...")
                                await fill_fn(page)
                    except Exception:
                        pass
                await page.wait_for_timeout(1000)

            return {
                "success": True,
                "procedure": procedure_name,
                "pdf_filename": downloaded_filename,
                "reached_success_url": reached_success_url,
                "message": (
                    f"Documento oficial de {procedure_name} descargado desde el portal de gobierno."
                    if downloaded_filename
                    else f"Trámite de {procedure_name} atendido en el portal oficial."
                ),
            }
        except Exception as e:
            logger.error(f"Error RPA en {procedure_name}: {e}")
            return {"success": False, "error": str(e)}
        finally:
            if page:
                try:
                    await page.context.browser.close()
                except Exception:
                    pass
            await engine.close_browser()

    async def run_semanas_imss(
        self, curp: str, nss: str, correo: str, telefono: str = "", session_id: str = "default_session"
    ) -> Dict[str, Any]:
        prev = ACTIVE_IMSS_SESSIONS.pop(session_id, None)
        if prev:
            prev_engine, prev_page = prev
            try:
                if prev_page and not prev_page.is_closed():
                    await prev_page.context.browser.close()
            except Exception:
                pass
            await prev_engine.close_browser()

        async def _fill(page: Page):
            for selector, val in [
                ('input[id*="curp"], input[name*="curp"]', curp.upper()),
                ('input[id*="nss"], input[name*="nss"]', nss),
            ]:
                el = page.locator(selector).first
                if await el.count() > 0 and await el.is_visible():
                    await el.fill(val)

            # Llenar correo electrónico y confirmación de correo electrónico en la página del IMSS
            email_inputs = page.locator(
                'input[id*="correo"], input[name*="correo"], input[id*="email"], input[name*="email"], input[type="email"]'
            )
            email_count = await email_inputs.count()
            for idx in range(email_count):
                el = email_inputs.nth(idx)
                if await el.is_visible() and await el.is_enabled():
                    await el.fill(correo)

            # Llenar teléfono celular y confirmación de teléfono celular en la página del IMSS
            if telefono:
                phone_inputs = page.locator(
                    'input[id*="telefono" i], input[name*="telefono" i], input[id*="celular" i], input[name*="celular" i], input[placeholder*="teléfono" i], input[placeholder*="telefono" i], input[type="tel"]'
                )
                phone_count = await phone_inputs.count()
                for idx in range(phone_count):
                    el = phone_inputs.nth(idx)
                    if await el.is_visible() and await el.is_enabled():
                        await el.fill(telefono)

            # Enfocar la casilla del captcha para que el usuario escriba el texto y presione Continuar
            captcha_input = page.locator('input[id*="captcha"], input[name*="captcha"], input[placeholder*="captcha" i]').first
            if await captcha_input.count() > 0 and await captcha_input.is_visible():
                await captcha_input.scroll_into_view_if_needed()
                await captcha_input.focus()

        engine = PlaywrightBaseEngine(headless=self.headless)
        page: Optional[Page] = None
        downloaded_filename: Optional[str] = None
        keep_session_open = False

        try:
            page = await engine.create_stealth_page()

            async def _on_download(download):
                nonlocal downloaded_filename
                try:
                    fname = f"imss_semanas_{uuid.uuid4().hex[:6]}.pdf"
                    await download.save_as(str(self.download_dir / fname))
                    downloaded_filename = fname
                    logger.info(f"[Semanas Cotizadas IMSS] Documento oficial descargado: {fname}")
                except Exception as dl_err:
                    logger.warning(f"[Semanas Cotizadas IMSS] Error guardando PDF: {dl_err}")

            page.on("download", _on_download)
            await page.goto(self.IMSS_SEMANAS_URL, wait_until="domcontentloaded", timeout=25000)
            await _fill(page)

            for _ in range(180):
                if page.is_closed() or downloaded_filename:
                    break
                # Detectar pantalla de Token SMS enviado al teléfono
                try:
                    token_el = page.locator(
                        'input[id*="token" i], input[name*="token" i], input[placeholder*="token" i]'
                    ).first
                    if await token_el.count() > 0 and await token_el.is_visible():
                        logger.info("[Semanas Cotizadas IMSS] Pantalla de número de verificación SMS detectada; ocultando ventana.")
                        await self._set_window_minimized(page, True)
                        ACTIVE_IMSS_SESSIONS[session_id] = (engine, page)
                        keep_session_open = True
                        return {
                            "success": True,
                            "requires_token": True,
                            "procedure": "Semanas Cotizadas IMSS",
                            "message": (
                                f"Se envió un número de verificación por mensaje SMS a tu teléfono ({telefono}). "
                                "Por favor dime o escribe el número que recibiste para ingresarlo automáticamente."
                            ),
                        }
                except Exception:
                    pass

                # Si recargó el formulario por error de captcha, rellenar automáticamente
                try:
                    curp_el = page.locator('input[id*="curp"], input[name*="curp"]').first
                    nss_el = page.locator('input[id*="nss"], input[name*="nss"]').first
                    if (
                        await curp_el.count() > 0
                        and await curp_el.is_visible()
                        and await nss_el.count() > 0
                        and await nss_el.is_visible()
                    ):
                        if not (await curp_el.input_value()).strip() and not (await nss_el.input_value()).strip():
                            logger.info("[Semanas Cotizadas IMSS] Formulario vacío detectado (error de captcha); rellenando datos automáticamente...")
                            await _fill(page)
                except Exception:
                    pass

                await page.wait_for_timeout(1000)

            return {
                "success": True,
                "procedure": "Semanas Cotizadas IMSS",
                "pdf_filename": downloaded_filename,
                "message": (
                    "Documento oficial de Semanas Cotizadas IMSS descargado desde el portal de gobierno."
                    if downloaded_filename
                    else "Trámite de Semanas Cotizadas IMSS atendido en el portal oficial."
                ),
            }
        except Exception as e:
            logger.error(f"Error RPA en Semanas Cotizadas IMSS: {e}")
            return {"success": False, "error": str(e)}
        finally:
            if not keep_session_open:
                if page:
                    try:
                        await page.context.browser.close()
                    except Exception:
                        pass
                await engine.close_browser()

    async def submit_semanas_imss_token(self, session_id: str, token: str) -> Dict[str, Any]:
        sess = ACTIVE_IMSS_SESSIONS.get(session_id)
        if not sess:
            return {
                "success": False,
                "error": "No hay una sesión activa esperando token en el portal del IMSS. Inicia el trámite nuevamente.",
            }

        engine, page = sess
        if page.is_closed():
            ACTIVE_IMSS_SESSIONS.pop(session_id, None)
            await engine.close_browser()
            return {"success": False, "error": "La ventana del portal del IMSS fue cerrada."}

        downloaded_filename: Optional[str] = None
        keep_session_open = False

        async def _on_download(download):
            nonlocal downloaded_filename
            try:
                fname = f"imss_semanas_{uuid.uuid4().hex[:6]}.pdf"
                await download.save_as(str(self.download_dir / fname))
                downloaded_filename = fname
                logger.info(f"[Semanas Cotizadas IMSS] Documento oficial descargado tras token: {fname}")
            except Exception as dl_err:
                logger.warning(f"[Semanas Cotizadas IMSS] Error guardando PDF: {dl_err}")

        page.on("download", _on_download)

        try:
            token_el = page.locator(
                'input[id*="token" i], input[name*="token" i], input[placeholder*="token" i]'
            ).first
            if await token_el.count() == 0 or not await token_el.is_visible():
                ACTIVE_IMSS_SESSIONS.pop(session_id, None)
                return {"success": False, "error": "No se encontró el campo de Token en la página del IMSS."}

            await token_el.fill(token.strip())
            cont_btn = page.locator(
                'button:has-text("Continuar"), input[type="submit"][value*="Continuar" i], a:has-text("Continuar")'
            ).first
            if await cont_btn.count() > 0 and await cont_btn.is_visible():
                await cont_btn.click()
            else:
                await token_el.press("Enter")

            await page.wait_for_timeout(2500)

            # Verificar si sigue en la pantalla de token por número inválido/expirado
            if not page.is_closed():
                body_text = (await page.locator("body").inner_text()).lower()
                still_on_token = await token_el.count() > 0 and await token_el.is_visible()
                if still_on_token and any(k in body_text for k in ("incorrecto", "inválido", "invalido", "no coincide", "expirado", "error")):
                    keep_session_open = True
                    return {
                        "success": True,
                        "requires_token": True,
                        "token_error": True,
                        "procedure": "Semanas Cotizadas IMSS",
                        "message": "El número ingresado no fue aceptado por el IMSS. Por favor verifica tu mensaje de texto e ingrésalo nuevamente.",
                    }

            # Número aceptado: mantener la ventana oculta y hacer clic en "Constancia de Semanas y Semáforo de Cotización en el IMSS"
            await self._set_window_minimized(page, True)
            clicked_constancia = False
            for attempt in range(20):
                if page.is_closed() or downloaded_filename:
                    break
                # Si ya estamos en la pantalla de Reporte simple / detallado, salir del bucle de clic
                if await page.locator('text=/Reporte\\s+(?:simple|detallado)/i').count() > 0:
                    clicked_constancia = True
                    break
                constancia_link = page.locator(
                    'a:has-text("Constancia de Semanas"), a:has-text("Semáforo de Cotización"), a:has-text("Semaforo de Cotizacion")'
                ).first
                if await constancia_link.count() > 0 and await constancia_link.is_visible():
                    logger.info("[Semanas Cotizadas IMSS] Haciendo clic automático en Constancia de Semanas y Semáforo de Cotización...")
                    try:
                        await constancia_link.evaluate("el => el.click()")
                        clicked_constancia = True
                    except Exception:
                        await constancia_link.click(force=True)
                        clicked_constancia = True
                    await page.wait_for_timeout(1500)
                    # Verificar si ya cambió de vista; si no, reintentar clic normal en la siguiente iteración
                    if await page.locator('text=/Reporte\\s+(?:simple|detallado)/i').count() > 0:
                        break
                await page.wait_for_timeout(1000)

            # Esperar a que cargue la pantalla de Reporte simple / Reporte detallado manteniendo la ventana oculta
            for _ in range(20):
                if page.is_closed() or downloaded_filename:
                    break
                reporte_opt = page.locator('text=/Reporte\\s+(?:simple|detallado)/i').first
                if await reporte_opt.count() > 0 and await reporte_opt.is_visible():
                    await self._set_window_minimized(page, True)
                    ACTIVE_IMSS_SESSIONS[session_id] = (engine, page)
                    keep_session_open = True
                    return {
                        "success": True,
                        "requires_report_type": True,
                        "procedure": "Semanas Cotizadas IMSS",
                        "message": "¿Deseas tu constancia en reporte simple o en reporte detallado?",
                    }
                # Si sigue viendo el enlace de Constancia sin haber navegado, volver a intentar clic
                if not clicked_constancia:
                    constancia_link = page.locator('a:has-text("Constancia de Semanas")').first
                    if await constancia_link.count() > 0 and await constancia_link.is_visible():
                        try:
                            await constancia_link.click(force=True)
                        except Exception:
                            pass
                await page.wait_for_timeout(1000)

            # Respaldo rápido: si no apareció la pantalla de reporte, restaurar ventana sin bloquear el modal en "Validando..."
            ACTIVE_IMSS_SESSIONS.pop(session_id, None)
            if not page.is_closed() and not downloaded_filename:
                await self._set_window_minimized(page, False)

            return {
                "success": True,
                "procedure": "Semanas Cotizadas IMSS",
                "pdf_filename": downloaded_filename,
                "message": (
                    "Documento oficial de Semanas Cotizadas IMSS descargado desde el portal de gobierno."
                    if downloaded_filename
                    else "Número validado en el portal del IMSS. Continúa en la ventana del portal si aún necesitas descargar tu constancia."
                ),
            }
        except Exception as e:
            ACTIVE_IMSS_SESSIONS.pop(session_id, None)
            logger.error(f"Error al ingresar número en Semanas Cotizadas IMSS: {e}")
            return {"success": False, "error": str(e)}
        finally:
            if not keep_session_open:
                try:
                    if page and not page.is_closed():
                        await page.context.browser.close()
                except Exception:
                    pass
                await engine.close_browser()

    async def select_semanas_imss_reporte(self, session_id: str, reporte_tipo: str) -> Dict[str, Any]:
        sess = ACTIVE_IMSS_SESSIONS.pop(session_id, None)
        if not sess:
            return {
                "success": False,
                "error": "La sesión del portal del IMSS expiró. Por favor inicia el trámite nuevamente.",
            }

        engine, page = sess
        if page.is_closed():
            await engine.close_browser()
            return {"success": False, "error": "La ventana del portal del IMSS fue cerrada."}

        downloaded_filename: Optional[str] = None

        async def _on_download(download):
            nonlocal downloaded_filename
            try:
                fname = f"imss_semanas_{uuid.uuid4().hex[:6]}.pdf"
                await download.save_as(str(self.download_dir / fname))
                downloaded_filename = fname
                logger.info(f"[Semanas Cotizadas IMSS] Constancia ({reporte_tipo}) descargada: {fname}")
            except Exception as dl_err:
                logger.warning(f"[Semanas Cotizadas IMSS] Error guardando PDF: {dl_err}")

        page.on("download", _on_download)

        try:
            target_label = "Reporte detallado" if reporte_tipo == "detallado" else "Reporte simple"
            opt_el = page.locator(f'label:has-text("{target_label}"), text="{target_label}"').first
            if await opt_el.count() > 0 and await opt_el.is_visible():
                await opt_el.click()
            else:
                radio_el = page.locator(f'input[type="radio"][value*="{reporte_tipo}" i]').first
                if await radio_el.count() > 0:
                    await radio_el.check()

            # Enfocar el campo del código de verificación (captcha) y restaurar la ventana para que el usuario lo llene
            code_input = page.locator(
                'input[placeholder*="código" i], input[placeholder*="codigo" i], input[id*="captcha" i], input[name*="captcha" i]'
            ).first
            if await code_input.count() > 0 and await code_input.is_visible():
                await code_input.scroll_into_view_if_needed()
                await code_input.focus()

            await self._set_window_minimized(page, False)

            for _ in range(180):
                if page.is_closed() or downloaded_filename:
                    break
                await page.wait_for_timeout(1000)

            return {
                "success": True,
                "procedure": "Semanas Cotizadas IMSS",
                "pdf_filename": downloaded_filename,
                "message": (
                    f"Tu constancia ({target_label}) fue descargada desde el portal oficial del IMSS."
                    if downloaded_filename
                    else f"Solicitud de {target_label} completada en el portal del IMSS. Revisa tu correo electrónico para descargarla."
                ),
            }
        except Exception as e:
            logger.error(f"Error al seleccionar reporte en Semanas Cotizadas IMSS: {e}")
            return {"success": False, "error": str(e)}
        finally:
            try:
                if page and not page.is_closed():
                    await page.context.browser.close()
            except Exception:
                pass
            await engine.close_browser()

    async def run_nss(self, curp: str, correo: str) -> Dict[str, Any]:
        async def _fill(page: Page):
            curp_el = page.locator('input[id*="curp"], input[name*="curp"]').first
            if await curp_el.count() > 0 and await curp_el.is_visible():
                await curp_el.fill(curp.upper())

            # El portal del IMSS solicita correo electrónico y confirmar correo electrónico
            email_inputs = page.locator(
                'input[id*="correo"], input[name*="correo"], input[id*="email"], input[name*="email"], input[type="email"]'
            )
            count = await email_inputs.count()
            for idx in range(count):
                el = email_inputs.nth(idx)
                if await el.is_visible() and await el.is_enabled():
                    await el.fill(correo)

            # Enfocar la casilla del captcha de letras para que el usuario la complete (HITL)
            captcha_input = page.locator('input[id*="captcha"], input[name*="captcha"], input[placeholder*="captcha" i]').first
            if await captcha_input.count() > 0 and await captcha_input.is_visible():
                await captcha_input.scroll_into_view_if_needed()
                await captcha_input.focus()

        res = await self._run_portal_session(
            self.IMSS_NSS_URL,
            "Número de Seguridad Social (NSS)",
            "imss_nss",
            _fill,
            success_url_fragment="asignacionNSS/valida",
        )
        if res.get("reached_success_url"):
            res["email_verification_required"] = True
            res["message"] = (
                f"¡Validación completada en el IMSS! Hemos cerrado la ventana del portal. "
                f"Revisa tu correo ({correo}) y sigue los pasos en GovAssist para descargar tus 2 documentos."
            )
            return res

        return {
            "success": False,
            "procedure": "Número de Seguridad Social (NSS)",
            "error": (
                "Se agotó el tiempo de espera antes de completar el captcha y hacer clic en Continuar "
                "en el portal del IMSS. Puedes reintentar ahora."
            ),
            "reached_success_url": False,
        }

    async def run_nss_verification_link(self, verification_url: str) -> Dict[str, Any]:
        """
        Abre la liga de verificación enviada por correo del IMSS, intercepta
        los dos archivos PDF oficiales generados y cierra la ventana externa.
        """
        engine = PlaywrightBaseEngine(headless=self.headless)
        page: Optional[Page] = None
        downloaded_files: list[str] = []

        try:
            page = await engine.create_stealth_page()

            async def _on_download(download):
                try:
                    idx = len(downloaded_files) + 1
                    fname = f"imss_nss_doc{idx}_{uuid.uuid4().hex[:5]}.pdf"
                    await download.save_as(str(self.download_dir / fname))
                    downloaded_files.append(fname)
                    logger.info(f"[NSS] Archivo oficial #{idx} descargado: {fname}")
                except Exception as dl_err:
                    logger.warning(f"[NSS] Error guardando archivo oficial: {dl_err}")

            page.on("download", _on_download)
            await page.goto(verification_url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(2000)

            # Intentar hacer clic en los botones/enlaces de descarga visibles (Tarjeta NSS y Comprobante)
            # Incluye íconos de flecha ↓ sin texto en la última columna de la tabla del IMSS
            dl_locators = page.locator(
                'a:has-text("Descargar"), button:has-text("Descargar"), '
                'a[title*="Descargar" i], button[title*="Descargar" i], '
                'a[href*="pdf" i], a[href*="descarga" i], button[id*="descarga" i], '
                'a[onclick*="descarga" i], button[onclick*="descarga" i], '
                'a:has([class*="download" i]), button:has([class*="download" i]), '
                'table tbody tr td:last-child a, table tbody tr td:last-child button'
            )
            total_btns = await dl_locators.count()
            for i in range(total_btns):
                btn = dl_locators.nth(i)
                if await btn.is_visible():
                    try:
                        await btn.click()
                        await page.wait_for_timeout(2000)
                    except Exception:
                        pass

            # Esperar brevemente por descargas en curso o interacción HITL si falta algún botón
            for _ in range(45):
                if page.is_closed() or len(downloaded_files) >= 2:
                    break
                await page.wait_for_timeout(1000)

            return {
                "success": True,
                "procedure": "Número de Seguridad Social (NSS)",
                "pdf_filenames": downloaded_files,
                "message": (
                    f"Se capturaron {len(downloaded_files)} documento(s) oficial(es) de tu NSS."
                    if downloaded_files
                    else "Liga de verificación procesada en el IMSS. Si no se descargaron automáticamente, revisa tu navegador."
                ),
            }
        except Exception as e:
            logger.error(f"Error en run_nss_verification_link: {e}")
            return {"success": False, "error": str(e)}
        finally:
            if page:
                try:
                    await page.context.browser.close()
                except Exception:
                    pass
            await engine.close_browser()

    async def run_pasaporte(self) -> Dict[str, Any]:
        async def _fill(page: Page):
            await page.wait_for_timeout(500)

        return await self._run_portal_session(
            self.SRE_CITAS_URL, "Pasaporte SRE", "sre_pasaporte", _fill
        )

    async def run_cedula(self, nombres: str, primer_apellido: str, segundo_apellido: Optional[str] = None) -> Dict[str, Any]:
        async def _fill(page: Page):
            for selector, val in [
                ('input[id*="nombre"], input[name*="nombre"]', nombres.upper()),
                ('input[id*="paterno"], input[name*="paterno"]', primer_apellido.upper()),
                ('input[id*="materno"], input[name*="materno"]', (segundo_apellido or "").upper()),
            ]:
                if not val:
                    continue
                el = page.locator(selector).first
                if await el.count() > 0 and await el.is_visible():
                    await el.fill(val)

        return await self._run_portal_session(
            self.SEP_CEDULA_URL, "Cédula Profesional SEP", "sep_cedula", _fill
        )


federal_portal_bot = FederalPortalBot(
    headless=os.getenv("RPA_HEADLESS", "false").lower() == "true" or sys.platform != "darwin"
)
