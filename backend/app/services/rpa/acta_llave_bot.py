import logging
import os
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from playwright.async_api import Page
from app.core.config import settings
from app.services.rpa.base import PlaywrightBaseEngine, REMOTE_SESSION_VAR, set_remote_view_hidden

logger = logging.getLogger(__name__)

# Sesiones autenticadas vivas en RAM para continuar entre etapas de miregistrocivil.gob.mx
ACTIVE_ACTA_SESSIONS: Dict[str, Tuple[PlaywrightBaseEngine, Page]] = {}

MIREGISTROCIVIL_INDEX_URL = "https://www.miregistrocivil.gob.mx/index.xhtml"
ACTA_BUSQUEDA_URL = (
    "https://www.miregistrocivil.gob.mx/protected/actas/nacimiento/BusquedaActaNacimiento.xhtml?faces-redirect=true"
)
LLAVE_REGISTRO_URL = "https://www.llave.gob.mx/Registro.xhtml"


class ActaLlaveBot:
    """
    Agente RPA multi-etapa con Human-in-the-Loop (HITL) para Acta de Nacimiento
    en miregistrocivil.gob.mx vía Llave MX, y creación de Cuenta Llave MX.
    """

    def __init__(self, headless: bool = False):
        self.headless = headless
        self.download_dir = Path(getattr(settings, "DOWNLOADS_PATH", "backend/data/downloads"))
        self.download_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    async def _set_window_minimized(page: Page, minimized: bool) -> None:
        """Minimiza o restaura únicamente la ventana de esta sesión vía CDP sin afectar otras ventanas."""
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
                await page.wait_for_timeout(150)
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

    async def login_and_open_acta(
        self,
        usuario: Optional[str],
        password: Optional[str],
        metodo_pago: str = "ventanilla",
        poblacion: Optional[str] = None,
        rfc: Optional[str] = None,
        session_id: str = "default_session",
    ) -> Dict[str, Any]:
        """
        Etapa 1: OAuth Llave MX (Captcha #1 HITL + credenciales).
        Al completar el inicio de sesión, conserva la sesión viva para el Aviso de Privacidad.
        """
        # Limpiar sesión previa si existía
        prev = ACTIVE_ACTA_SESSIONS.pop(session_id, None)
        if prev:
            try:
                await prev[0].close_browser()
            except Exception:
                pass

        engine = PlaywrightBaseEngine(headless=self.headless)
        page: Optional[Page] = None
        downloaded_filename: Optional[str] = None
        keep_session_alive = False

        try:
            page = await engine.create_stealth_page()

            async def _on_download(download):
                nonlocal downloaded_filename
                try:
                    fname = f"acta_{uuid.uuid4().hex[:6]}.pdf"
                    await download.save_as(str(self.download_dir / fname))
                    downloaded_filename = fname
                    logger.info(f"Documento oficial descargado desde miregistrocivil.gob.mx: {fname}")
                except Exception as dl_err:
                    logger.warning(f"Error guardando descarga oficial: {dl_err}")

            page.on("download", _on_download)
            # 1. Entrar primero a index.xhtml, hacer clic en "Ver detalle" de "Acta de nacimiento en línea"
            await page.goto(MIREGISTROCIVIL_INDEX_URL, wait_until="domcontentloaded", timeout=25000)
            await page.wait_for_timeout(1500)

            ver_detalle_btn = page.locator(
                ':has-text("Acta de nacimiento en línea") >> a:has-text("Ver detalle"), '
                ':has-text("Acta de nacimiento en línea") >> button:has-text("Ver detalle"), '
                'a:has-text("Ver detalle"), button:has-text("Ver detalle")'
            ).first
            if await ver_detalle_btn.count() > 0 and await ver_detalle_btn.is_visible():
                await ver_detalle_btn.scroll_into_view_if_needed()
                await ver_detalle_btn.click()
                await page.wait_for_timeout(2000)

            # 2. En la pantalla de detalle, hacer clic en "Iniciar trámite"
            iniciar_btn = page.locator(
                'button:has-text("Iniciar trámite"), a:has-text("Iniciar trámite"), '
                'button:has-text("Iniciar tramite"), a:has-text("Iniciar tramite"), input[value*="Iniciar" i]'
            ).first
            if await iniciar_btn.count() > 0 and await iniciar_btn.is_visible():
                await iniciar_btn.scroll_into_view_if_needed()
                await iniciar_btn.click()
                await page.wait_for_timeout(2000)

            # 3. Si aún no redirigió a llave.gob.mx, buscar y pulsar el botón de Llave MX / Iniciar sesión
            if "llave.gob.mx" not in page.url:
                llave_btn = page.locator(
                    'a[href*="llave.gob.mx"], button:has-text("Llave"), a:has-text("Llave"), '
                    'button:has-text("Iniciar sesión"), a:has-text("Iniciar sesión"), input[value*="Llave" i]'
                ).first
                if await llave_btn.count() > 0 and await llave_btn.is_visible():
                    await llave_btn.click()
                    await page.wait_for_timeout(1500)

            # Verificar si se abrió una nueva pestaña hacia llave.gob.mx
            for _ in range(30):
                for p in page.context.pages:
                    if "llave.gob.mx" in p.url:
                        page = p
                        page.on("download", _on_download)
                        break
                if page.is_closed() or "llave.gob.mx" in page.url:
                    break
                await page.wait_for_timeout(500)

            # Etapa 1: Buscar frmLogin en todas las pestañas/frames de llave.gob.mx
            if usuario and password:
                filled_login = False
                for _ in range(180):
                    if page.is_closed():
                        break
                    # Actualizar referencia si Llave MX abrió en otra pestaña
                    for p in page.context.pages:
                        if "llave.gob.mx" in p.url or "BusquedaActaNacimiento" in p.url or "callbackLlave" in p.url:
                            if p != page:
                                page = p
                                page.on("download", _on_download)
                            break

                    base_url = page.url.split("?")[0]
                    if "BusquedaActaNacimiento" in base_url or "callbackLlave" in base_url or "miregistrocivil.gob.mx/protected" in base_url:
                        break

                    # Buscar únicamente inputs VISIBLES (evitando inputs dummy ocultos de PrimeFaces)
                    for frame in [page.main_frame, *page.frames]:
                        try:
                            pass_input = frame.locator(
                                '[id="frmLogin:txtPassword"]:visible, input[placeholder="Contraseña"]:visible, input[type="password"]:visible'
                            ).first
                            user_input = frame.locator(
                                'input[placeholder*="Número de celular" i]:visible, '
                                'input[placeholder*="celular o correo" i]:visible, '
                                '[id="frmLogin:txtUsuario"]:visible, '
                                'input[type="email"]:visible, input[type="tel"]:visible'
                            ).first

                            p_cnt = await pass_input.count()
                            u_cnt = await user_input.count()
                            if p_cnt == 0 or u_cnt == 0:
                                continue

                            print(f">> [Llave MX] Login visible detectado ({frame.url}). Llenando usuario/contraseña...")
                            logger.info(f"[Llave MX] Login visible detectado en {frame.url}. Llenando credenciales...")

                            await user_input.click()
                            await user_input.fill("")
                            await user_input.press_sequentially(usuario, delay=20)
                            await user_input.dispatch_event("input")
                            await user_input.dispatch_event("change")
                            await user_input.press("Tab")
                            await page.wait_for_timeout(300)

                            await pass_input.click()
                            await pass_input.fill("")
                            await pass_input.press_sequentially(password, delay=20)
                            await pass_input.dispatch_event("input")
                            await pass_input.dispatch_event("change")
                            await pass_input.press("Tab")
                            await page.wait_for_timeout(400)

                            submit_btn = frame.locator(
                                'form button:has-text("Iniciar sesión"):visible, '
                                '[id="frmLogin"] button[type="submit"]:visible, '
                                'button[type="submit"]:has-text("Iniciar sesión"):visible, '
                                'button:has-text("Iniciar sesión"):visible, '
                                'button:has-text("Ingresar"):visible'
                            ).first
                            if await submit_btn.count() > 0:
                                # Esperar a que los validadores de Llave MX habiliten el botón antes de hacer clic
                                for _ in range(20):
                                    try:
                                        if await submit_btn.is_enabled():
                                            break
                                    except Exception:
                                        pass
                                    await page.wait_for_timeout(200)
                                try:
                                    await submit_btn.click(timeout=5000)
                                except Exception:
                                    await pass_input.press("Enter")
                            else:
                                await pass_input.press("Enter")
                            filled_login = True
                            break
                        except Exception as frame_err:
                            print(f">> [Llave MX] Error en frame: {frame_err}")
                            logger.info(f"[Llave MX] Reintentando detección en frame: {frame_err}")

                    if filled_login:
                        break
                    await page.wait_for_timeout(1000)

            # Esperar a que el usuario resuelva el captcha o Llave MX muestre error / redirija
            logged_in = False
            login_error_msg: Optional[str] = None
            for _ in range(180):
                if page.is_closed():
                    break
                base_url = page.url.split("?")[0]
                if "BusquedaActaNacimiento" in base_url or "callbackLlave" in base_url or (
                    "miregistrocivil.gob.mx/protected" in base_url
                ):
                    logged_in = True
                    break

                # Detectar de inmediato si Llave MX mostró error de credenciales o bloqueo
                for frame in [page.main_frame, *page.frames]:
                    try:
                        err_locator = frame.locator(
                            ':text("Inicio de sesión incorrecto"):visible, '
                            ':text("verifique su usuario y contraseña"):visible, '
                            ':text("Usuario o contraseña incorrectos"):visible, '
                            '.ui-messages-error:visible, .alert-danger:visible'
                        ).first
                        if await err_locator.count() > 0:
                            err_txt = (await err_locator.inner_text()).strip()
                            if err_txt and len(err_txt) > 5:
                                login_error_msg = err_txt
                                break
                    except Exception:
                        pass

                if login_error_msg:
                    logger.warning(f"[Llave MX] Error de inicio de sesión detectado: {login_error_msg}")
                    break

                await page.wait_for_timeout(1000)

            if login_error_msg:
                return {
                    "success": False,
                    "error": f"Llave MX reporta: {login_error_msg}",
                    "procedure": "Acta de Nacimiento",
                    "requires_hitl": False,
                }

            if logged_in and not page.is_closed():
                await self._set_window_minimized(page, True)
                ACTIVE_ACTA_SESSIONS[session_id] = (engine, page)
                keep_session_alive = True
                return {
                    "success": True,
                    "message": "Inicio de sesión en Llave MX completado. Regresamos a GovAssist para el Aviso de Privacidad.",
                    "procedure": "Acta de Nacimiento",
                    "next_step": "aviso_privacidad",
                    "pdf_filename": downloaded_filename,
                    "requires_hitl": False,
                }

            return {
                "success": False,
                "error": "No se completó el inicio de sesión en Llave MX (la ventana se cerró o agotó el tiempo de espera).",
                "procedure": "Acta de Nacimiento",
                "requires_hitl": False,
            }
        except Exception as e:
            logger.error(f"Error en ActaLlaveBot.login_and_open_acta: {e}")
            return {"success": False, "error": str(e)}
        finally:
            if not keep_session_alive:
                if page:
                    try:
                        await page.context.browser.close()
                    except Exception:
                        pass
                await engine.close_browser()

    async def accept_privacy_and_wait_captcha(self, session_id: str = "default_session") -> Dict[str, Any]:
        """
        Etapa 2: En BusquedaActaNacimiento.xhtml, activa el checkbox del Aviso de Privacidad
        Integral y espera a que el usuario resuelva el captcha para llegar a ConfirmarDatos.xhtml.
        """
        sess = ACTIVE_ACTA_SESSIONS.get(session_id)
        if not sess:
            return {
                "success": False,
                "error": "No hay una sesión activa de Llave MX. Inicia el trámite nuevamente.",
            }

        engine, page = sess
        keep_session_alive = True
        try:
            if page.is_closed():
                ACTIVE_ACTA_SESSIONS.pop(session_id, None)
                keep_session_alive = False
                return {"success": False, "error": "La ventana del navegador fue cerrada."}

            await self._set_window_minimized(page, False)
            await page.bring_to_front()
            if "BusquedaActaNacimiento" not in page.url:
                await page.goto(ACTA_BUSQUEDA_URL, wait_until="domcontentloaded", timeout=20000)
                await page.wait_for_timeout(1000)

            # Activar checkbox: "Estoy de acuerdo con el Aviso de Privacidad Integral" (compatible con PrimeFaces .ui-chkbox-box)
            chk_box = page.locator('.ui-chkbox-box').first
            privacy_chk = page.locator('input[type="checkbox"]').first
            if await privacy_chk.count() > 0 and not await privacy_chk.is_checked():
                if await chk_box.count() > 0 and await chk_box.is_visible():
                    await chk_box.scroll_into_view_if_needed()
                    await chk_box.click(force=True)
                else:
                    await privacy_chk.scroll_into_view_if_needed()
                    await privacy_chk.check(force=True)

            # Esperar HITL a que el usuario resuelva el captcha y avance a ConfirmarDatos.xhtml
            confirmed_page = False
            acta_datos: Dict[str, str] = {}
            for _ in range(180):
                if page.is_closed():
                    keep_session_alive = False
                    ACTIVE_ACTA_SESSIONS.pop(session_id, None)
                    break
                if "ConfirmarDatos" in page.url or "MetodoPago" in page.url:
                    confirmed_page = True
                    try:
                        await page.wait_for_load_state("domcontentloaded", timeout=10000)
                        await page.locator('text=Datos del acta de nacimiento').first.wait_for(timeout=8000)
                    except Exception:
                        await page.wait_for_timeout(1200)
                    acta_datos = await self._extract_confirmar_datos(page)
                    print(f">> [Acta] ConfirmarDatos detectado. Campos extraídos: {len(acta_datos)}")
                    await self._set_window_minimized(page, True)
                    break
                await page.wait_for_timeout(1000)

            return {
                "success": True,
                "procedure": "Acta de Nacimiento",
                "next_step": "confirmar_datos" if confirmed_page else None,
                "acta_datos": acta_datos,
                "message": (
                    "Datos del acta localizados. Verifica tu información aquí en GovAssist antes de continuar."
                    if confirmed_page
                    else "Ventana cerrada."
                ),
            }
        except Exception as e:
            logger.error(f"Error en accept_privacy_and_wait_captcha: {e}")
            return {"success": False, "error": str(e)}
        finally:
            if not keep_session_alive:
                await engine.close_browser()

    @staticmethod
    async def _extract_confirmar_datos(page: Page) -> Dict[str, str]:
        """Extrae los campos mostrados en ConfirmarDatos.xhtml para validarlos dentro de GovAssist."""
        labels = [
            "CURP:",
            "Entidad de Registro:",
            "Municipio de Registro:",
            "Fecha de registro:",
            "Libro:",
            "Número de acta:",
            "Nombre (s):",
            "Primer apellido:",
            "Segundo apellido:",
            "Sexo:",
            "Fecha de nacimiento:",
            "Lugar de Nacimiento:",
            "Nacionalidad:",
        ]
        extracted: Dict[str, str] = {}
        try:
            raw_text = await page.evaluate("() => document.body ? document.body.innerText : ''")
            lines = [ln.strip() for ln in str(raw_text).splitlines() if ln.strip()]
            for i, ln in enumerate(lines):
                for lbl in labels:
                    if ln.rstrip(":").lower() == lbl.rstrip(":").lower() and i + 1 < len(lines):
                        key = lbl.rstrip(":")
                        if key in extracted:
                            key = f"{key} (Filiación)"
                        extracted[key] = lines[i + 1]
                        break
        except Exception as e:
            logger.warning(f"No se pudieron extraer campos de ConfirmarDatos: {e}")
        return extracted

    async def close_active_session(self, session_id: str = "default_session") -> None:
        """Cierra una sesión viva de Acta de Nacimiento."""
        sess = ACTIVE_ACTA_SESSIONS.pop(session_id, None)
        if sess:
            try:
                await sess[0].close_browser()
            except Exception:
                pass

    async def confirm_and_prepare_payment(
        self,
        session_id: str,
        metodo_pago: str,
        poblacion: str,
        rfc: str,
    ) -> Dict[str, Any]:
        """
        Etapa 3 y 4: En ConfirmarDatos.xhtml pulsa 'Confirmar y continuar',
        luego en MetodoPago.xhtml llena con datos de Llave MX, selecciona método de pago,
        ingresa Población y RFC y muestra la ventana al usuario para 'Realizar pago'.
        """
        sess = ACTIVE_ACTA_SESSIONS.get(session_id)
        if not sess:
            return {"success": False, "error": "No hay una sesión activa de Acta de Nacimiento."}

        engine, page = sess
        downloaded_filename: Optional[str] = None
        try:
            if page.is_closed():
                ACTIVE_ACTA_SESSIONS.pop(session_id, None)
                return {"success": False, "error": "La ventana del navegador fue cerrada."}

            async def _on_dl(download):
                nonlocal downloaded_filename
                try:
                    fname = f"acta_{uuid.uuid4().hex[:6]}.pdf"
                    await download.save_as(str(self.download_dir / fname))
                    downloaded_filename = fname
                except Exception:
                    pass

            page.on("download", _on_dl)

            # Etapa 3: Pulsar "Confirmar y continuar" visible en ConfirmarDatos.xhtml (evitando inputs hidden de JSF)
            if "ConfirmarDatos" in page.url:
                confirm_btn = page.locator(
                    'button:has-text("Confirmar y continuar"):visible, '
                    'a:has-text("Confirmar y continuar"):visible, '
                    'input[type="submit"][value*="Confirmar" i]:visible, '
                    'input[type="button"][value*="Confirmar" i]:visible'
                ).first
                if await confirm_btn.count() > 0:
                    await confirm_btn.scroll_into_view_if_needed()
                    await confirm_btn.click(force=True)

            # Esperar llegada y renderizado de MetodoPago.xhtml
            for _ in range(30):
                if page.is_closed() or "MetodoPago" in page.url:
                    break
                await page.wait_for_timeout(500)

            # Etapa 4: 1) Seleccionar método de pago -> 2) Marcar checkbox "Llenar con los datos de mi cuenta Llave MX" -> 3) Llenar Población y RFC
            if not page.is_closed() and "MetodoPago" in page.url:
                try:
                    await page.locator('text=Elige tu método de pago').first.wait_for(timeout=10000)
                except Exception:
                    await page.wait_for_timeout(1200)

                # 4.1 Seleccionar el radio button con clic real de Playwright
                radio_clicked = False
                if metodo_pago == "en_linea":
                    opt_loc = page.locator('label:has-text("Pago en línea"), td:has-text("Pago en línea")').first
                else:
                    opt_loc = page.locator('label:has-text("formato de pago del estado"), td:has-text("formato de pago del estado")').first

                if await opt_loc.count() > 0:
                    try:
                        await opt_loc.scroll_into_view_if_needed()
                        await opt_loc.click()
                        radio_clicked = True
                    except Exception:
                        pass

                if not radio_clicked:
                    radios = page.locator('.ui-radiobutton-box:visible')
                    if await radios.count() >= 2:
                        idx = 0 if metodo_pago == "en_linea" else 1
                        await radios.nth(idx).click()

                # 4.2 Esperar a que PrimeFaces AJAX muestre la casilla "Llenar con los datos de mi cuenta Llave MX" y marcarla
                try:
                    llenar_lbl = page.locator('text=Llenar con los datos de mi cuenta Llave MX').first
                    await llenar_lbl.wait_for(state="visible", timeout=8000)
                    llenar_chk = page.locator('.ui-chkbox-box:visible, input[type="checkbox"]:visible').first
                    if await llenar_chk.count() > 0:
                        await llenar_chk.scroll_into_view_if_needed()
                        await llenar_chk.click()
                    else:
                        await llenar_lbl.click()
                    await page.wait_for_timeout(1500)
                except Exception as chk_err:
                    logger.warning(f"[MetodoPago] No se pudo marcar casilla Llave MX: {chk_err}")

                # 4.3 Llenar Población y RFC obligatorios (usando placeholders exactos del portal)
                if poblacion:
                    pob_input = page.locator(
                        'input[placeholder="Población"]:visible, input[placeholder*="Población" i]:visible, '
                        'input[id*="poblacion" i]:visible, input[name*="poblacion" i]:visible'
                    ).first
                    if await pob_input.count() > 0:
                        await pob_input.scroll_into_view_if_needed()
                        await pob_input.click()
                        await pob_input.fill(poblacion)
                        await pob_input.dispatch_event("change")
                    else:
                        pob_select = page.locator('select[id*="poblacion" i]:visible, select[name*="poblacion" i]:visible').first
                        if await pob_select.count() > 0:
                            try:
                                await pob_select.select_option(label=poblacion)
                            except Exception:
                                pass

                if rfc:
                    rfc_input = page.locator(
                        'input[placeholder="Ingresa el RFC"]:visible, input[placeholder*="RFC" i]:visible, '
                        'input[id*="rfc" i]:visible, input[name*="rfc" i]:visible'
                    ).first
                    if await rfc_input.count() > 0:
                        await rfc_input.scroll_into_view_if_needed()
                        await rfc_input.click()
                        await rfc_input.fill(rfc.upper())
                        await rfc_input.dispatch_event("change")

            # Mostrar ventana al usuario para resolver el captcha y pulsar "Realizar pago" / "Generar formato"
            await self._set_window_minimized(page, False)
            await page.bring_to_front()
            try:
                pay_btn = page.locator(
                    'button:has-text("Realizar pago"):visible, button:has-text("Generar formato"):visible, input[value*="Realizar pago" i]:visible'
                ).first
                if await pay_btn.count() > 0:
                    await pay_btn.scroll_into_view_if_needed()
            except Exception:
                pass

            pago_datos: Dict[str, str] = {}
            confirmacion_visible = False
            keep_session_alive = False
            last_action_click = -10

            for sec in range(240):
                if page.is_closed() or downloaded_filename:
                    break
                # Detectar el modal "Confirmación de pago" o "Confirma los datos de tu solicitud"
                conf_modal = page.locator(
                    'text=Confirmación de pago, '
                    'text=Confirma los datos de tu solicitud, '
                    'button:has-text("Confirmar y generar formato de pago"):visible, '
                    'button:has-text("Confirmar y continuar al pago"):visible'
                ).first
                if await conf_modal.count() > 0 and await conf_modal.is_visible():
                    await page.wait_for_timeout(600)
                    pago_datos = await self._extract_confirmacion_pago(page)
                    if not pago_datos:
                        pago_datos = {"Método de pago": "Con formato de pago"}
                    confirmacion_visible = True
                    await self._set_window_minimized(page, True)
                    keep_session_alive = True
                    break

                # Detectar si el reCAPTCHA ya fue resuelto para hacer clic automático en Descargar / Realizar pago
                captcha_state = await page.evaluate("""
                    () => {
                        const resp = document.querySelector('textarea[name="g-recaptcha-response"]');
                        if (!resp) return 'none';
                        return (resp.value && resp.value.trim().length > 0) ? 'solved' : 'pending';
                    }
                """)
                if captcha_state == "solved" and (sec - last_action_click >= 4):
                    action_btn = page.locator(
                        'a:has-text("Descargar documento"):visible, button:has-text("Descargar documento"):visible, '
                        'a:has-text("Descargar comprobante"):visible, button:has-text("Descargar comprobante"):visible, '
                        'a:has-text("Descargar formato"):visible, button:has-text("Descargar formato"):visible, '
                        'a:has-text("Descargar"):visible, button:has-text("Descargar"):visible, '
                        'button:has-text("Generar formato"):visible, button:has-text("Realizar pago"):visible, '
                        'input[value*="Realizar pago" i]:visible'
                    ).first
                    if await action_btn.count() > 0 and await action_btn.is_enabled():
                        last_action_click = sec
                        try:
                            await action_btn.scroll_into_view_if_needed()
                            await action_btn.click()
                        except Exception:
                            pass

                await page.wait_for_timeout(1000)

            if confirmacion_visible and not page.is_closed():
                return {
                    "success": True,
                    "procedure": "Acta de Nacimiento",
                    "next_step": "confirmar_pago",
                    "pago_datos": pago_datos,
                    "message": "Revisa tu resumen de pago y folio de seguimiento aquí en GovAssist para obtener tu comprobante.",
                }

            ACTIVE_ACTA_SESSIONS.pop(session_id, None)
            return {
                "success": True,
                "procedure": "Acta de Nacimiento",
                "pdf_filename": downloaded_filename,
                "message": (
                    "Documento oficial descargado con éxito."
                    if downloaded_filename
                    else "Proceso de pago atendido en el portal oficial."
                ),
            }
        except Exception as e:
            logger.error(f"Error en confirm_and_prepare_payment: {e}")
            ACTIVE_ACTA_SESSIONS.pop(session_id, None)
            return {"success": False, "error": str(e)}
        finally:
            if not keep_session_alive:
                if page:
                    try:
                        await page.context.browser.close()
                    except Exception:
                        pass
                await engine.close_browser()

    @staticmethod
    async def _extract_confirmacion_pago(page: Page) -> Dict[str, str]:
        """Extrae Método de pago, Concepto, Folio y Monto total del modal 'Confirmación de pago'."""
        labels = [
            "Método de pago:",
            "Concepto:",
            "Folio de seguimiento:",
            "Folio:",
            "Monto total a pagar (MXN):",
        ]
        extracted: Dict[str, str] = {}
        try:
            raw_text = await page.evaluate("() => document.body ? document.body.innerText : ''")
            lines = [ln.strip() for ln in str(raw_text).splitlines() if ln.strip()]
            for i, ln in enumerate(lines):
                for lbl in labels:
                    if ln.rstrip(":").lower() == lbl.rstrip(":").lower() and i + 1 < len(lines):
                        extracted[lbl.rstrip(":")] = lines[i + 1]
                        break
        except Exception as e:
            logger.warning(f"No se pudieron extraer campos de Confirmación de pago: {e}")
        return extracted

    async def confirm_final_payment_and_download(self, session_id: str = "default_session") -> Dict[str, Any]:
        """
        Etapa 5: Pulsa 'Confirmar' en el modal 'Confirmación de pago' de MetodoPago.xhtml
        e intercepta el comprobante PDF de pago en ventanilla / documento oficial.
        """
        sess = ACTIVE_ACTA_SESSIONS.pop(session_id, None)
        if not sess:
            return {"success": False, "error": "No hay una sesión activa de pago."}

        engine, page = sess
        downloaded_filename: Optional[str] = None
        keep_session_alive = False
        try:
            if page.is_closed():
                return {"success": False, "error": "La ventana del navegador fue cerrada."}

            async def _on_dl(download):
                nonlocal downloaded_filename
                if downloaded_filename:
                    return
                try:
                    fname = f"comprobante_acta_{uuid.uuid4().hex[:6]}.pdf"
                    await download.save_as(str(self.download_dir / fname))
                    downloaded_filename = fname
                    logger.info(f"[Acta] Comprobante oficial descargado: {fname}")
                except Exception as dl_err:
                    logger.warning(f"[Acta] Error guardando comprobante PDF: {dl_err}")

            async def _on_response(response):
                nonlocal downloaded_filename
                if downloaded_filename:
                    return
                try:
                    ct = (response.headers.get("content-type") or "").lower()
                    if "application/pdf" in ct and response.status == 200:
                        body = await response.body()
                        if body and body.startswith(b"%PDF"):
                            fname = f"comprobante_acta_{uuid.uuid4().hex[:6]}.pdf"
                            (self.download_dir / fname).write_bytes(body)
                            downloaded_filename = fname
                            logger.info(f"[Acta] Comprobante PDF capturado de respuesta HTTP: {fname}")
                except Exception:
                    pass

            def _attach_listeners(target_page: Page):
                target_page.on("download", _on_dl)
                target_page.on("response", _on_response)

            _attach_listeners(page)
            page.context.on("page", _attach_listeners)

            # Pulsar "Confirmar y generar formato de pago" (ventanilla) o "Confirmar y continuar al pago" (en línea)
            online_btn = page.locator(
                'button:has-text("Confirmar y continuar al pago"):visible, '
                'a:has-text("Confirmar y continuar al pago"):visible, '
                'input[value*="Confirmar y continuar al pago" i]:visible'
            ).first
            is_online_payment = await online_btn.count() > 0

            confirm_selector = (
                'button:has-text("Confirmar y continuar al pago"):visible, '
                'a:has-text("Confirmar y continuar al pago"):visible, '
                'input[value*="Confirmar y continuar al pago" i]:visible, '
                'button:has-text("Confirmar y generar formato de pago"):visible, '
                'a:has-text("Confirmar y generar formato de pago"):visible, '
                'input[value*="Confirmar y generar formato de pago" i]:visible, '
                '[role="button"]:has-text("Confirmar y generar formato de pago"):visible, '
                'button:has-text("Confirmar"):visible, '
                'input[type="submit"][value*="Confirmar" i]:visible, '
                'a:has-text("Confirmar"):visible'
            )

            async def _click_confirm_modal_btn() -> bool:
                btn = page.locator(confirm_selector).first
                if await btn.count() > 0:
                    try:
                        await btn.scroll_into_view_if_needed()
                        await btn.click()
                        return True
                    except Exception:
                        try:
                            await btn.evaluate("el => el.click()")
                            return True
                        except Exception:
                            pass
                # Respaldo DOM directo por si el texto está dentro de un span/div hijo
                return bool(await page.evaluate("""
                    () => {
                        const els = Array.from(document.querySelectorAll('button, a, input[type="submit"], input[type="button"], [role="button"]'));
                        const target = els.find(el => {
                            const txt = (el.innerText || el.value || el.textContent || '').trim().toLowerCase();
                            return (txt.includes('confirmar y generar formato de pago') || txt.includes('confirmar y continuar al pago')) && el.offsetParent !== null;
                        });
                        if (target) {
                            target.click();
                            return true;
                        }
                        return false;
                    }
                """))

            await _click_confirm_modal_btn()
            await page.wait_for_timeout(1000)
            if not is_online_payment and not downloaded_filename:
                # Si el recuadro emergente sigue visible tras el primer clic, reintentar una vez más
                still_open = await page.locator(confirm_selector).count() > 0
                if still_open:
                    await _click_confirm_modal_btn()

            # Si es pago en línea (BSD Wallet/Afirme): pulsar botón verde "Proceder al pago",
            # esperar el formulario de tarjeta, minimizar ventana y pedir datos en GovAssist.
            if is_online_payment:
                clicked_proceed = False
                for _ in range(45):
                    if page.is_closed():
                        break
                    if not clicked_proceed:
                        proceed_btn = page.locator(
                            'button:has-text("Proceder al pago"):visible, '
                            'a:has-text("Proceder al pago"):visible, '
                            'input[value*="Proceder al pago" i]:visible'
                        ).first
                        if await proceed_btn.count() > 0 and await proceed_btn.is_enabled():
                            clicked_proceed = True
                            await proceed_btn.scroll_into_view_if_needed()
                            await proceed_btn.click()
                    # Verificar si ya cargó el formulario de tarjeta
                    card_input = page.locator(
                        'input[placeholder*="1234" i]:visible, input[placeholder*="CVV" i]:visible'
                    ).first
                    if await card_input.count() > 0:
                        await self._set_window_minimized(page, True)
                        ACTIVE_ACTA_SESSIONS[session_id] = (engine, page)
                        keep_session_alive = True
                        return {
                            "success": True,
                            "procedure": "Acta de Nacimiento",
                            "next_step": "datos_tarjeta",
                            "message": "Portal de pago listo. Ingresa los datos de tu tarjeta aquí en GovAssist de forma segura.",
                        }
                    await page.wait_for_timeout(800)

                return {
                    "success": False,
                    "procedure": "Acta de Nacimiento",
                    "error": "No se pudo abrir el formulario de pago con tarjeta en el portal.",
                }

            # Flujo ventanilla: esperar hasta 120s (HITL captcha) y pulsar Descargar comprobante
            last_dl_attempt = -10
            for sec in range(120):
                if page.is_closed() or downloaded_filename:
                    break

                captcha_pending = await page.evaluate("""
                    () => {
                        const resp = document.querySelector('textarea[name="g-recaptcha-response"]');
                        if (resp && (!resp.value || resp.value.trim().length === 0)) {
                            const widget = document.querySelector('.g-recaptcha, iframe[src*="recaptcha"]');
                            if (widget && widget.offsetParent !== null) return true;
                        }
                        return false;
                    }
                """)

                if not captcha_pending and (sec - last_dl_attempt >= 4):
                    dl_btn = page.locator(
                        'a:has-text("Descargar comprobante"):visible, button:has-text("Descargar comprobante"):visible, '
                        'a:has-text("Descargar formato"):visible, button:has-text("Descargar formato"):visible, '
                        'a:has-text("Descargar"):visible, button:has-text("Descargar"):visible'
                    ).first
                    if await dl_btn.count() > 0 and await dl_btn.is_enabled():
                        last_dl_attempt = sec
                        try:
                            await dl_btn.scroll_into_view_if_needed()
                            await dl_btn.click()
                        except Exception:
                            pass
                await page.wait_for_timeout(1000)

            if not downloaded_filename:
                return {
                    "success": False,
                    "procedure": "Acta de Nacimiento",
                    "error": "No se completó la descarga del comprobante en el tiempo esperado.",
                }

            return {
                "success": True,
                "procedure": "Acta de Nacimiento",
                "pdf_filename": downloaded_filename,
                "message": "¡Comprobante generado y descargado! Ya puedes guardarlo desde GovAssist.",
            }
        except Exception as e:
            logger.error(f"Error en confirm_final_payment_and_download: {e}")
            return {"success": False, "error": str(e)}
        finally:
            if not keep_session_alive and page:
                try:
                    await page.context.browser.close()
                except Exception:
                    pass

    async def submit_card_and_wait_payment(
        self,
        session_id: str,
        numero_tarjeta: str,
        mes_exp: str,
        anio_exp: str,
        cvv: str,
        titular: str,
    ) -> Dict[str, Any]:
        """
        Etapa 6 (Pago en línea): Inyecta los datos de tarjeta en RAM (sin persistencia),
        trae la ventana al frente para que el usuario resuelva el captcha de letras y pulse 'Pagar'.
        """
        sess = ACTIVE_ACTA_SESSIONS.pop(session_id, None)
        if not sess:
            return {"success": False, "error": "No hay una sesión activa de pago con tarjeta."}

        engine, page = sess
        downloaded_filename: Optional[str] = None
        try:
            if page.is_closed():
                return {"success": False, "error": "La ventana de pago fue cerrada."}

            async def _on_dl(download):
                nonlocal downloaded_filename
                if downloaded_filename:
                    return
                try:
                    fname = f"comprobante_pago_acta_{uuid.uuid4().hex[:6]}.pdf"
                    await download.save_as(str(self.download_dir / fname))
                    downloaded_filename = fname
                except Exception:
                    pass

            page.on("download", _on_dl)

            clean_card = "".join(ch for ch in numero_tarjeta if ch.isdigit())
            clean_mes = mes_exp.strip().zfill(2)
            clean_anio = anio_exp.strip()
            clean_cvv = "".join(ch for ch in cvv if ch.isdigit())
            clean_titular = titular.strip()

            card_input = page.locator('input[placeholder*="1234" i]:visible').first
            if await card_input.count() > 0:
                await card_input.click()
                await card_input.fill(clean_card)
                await card_input.dispatch_event("change")

            # Selects de Mes y Año
            selects = page.locator('select:visible')
            sel_count = await selects.count()
            for idx in range(sel_count):
                sel = selects.nth(idx)
                opts = await sel.evaluate(
                    "el => Array.from(el.options).map(o => ({ value: o.value, text: o.text.trim() }))"
                )
                opt_texts = [o["text"].lower() for o in opts]
                if any("mes" in t for t in opt_texts) or any(t == "12" for t in opt_texts):
                    m_match = next(
                        (o for o in opts if o["value"] in (clean_mes, str(int(clean_mes))) or o["text"] in (clean_mes, str(int(clean_mes)))),
                        None,
                    )
                    if m_match:
                        await sel.select_option(value=m_match["value"])
                        await sel.dispatch_event("change")
                elif any("año" in t or "anio" in t for t in opt_texts) or any(len(t) == 4 and t.startswith("20") for t in opt_texts):
                    short_year = clean_anio[-2:]
                    full_year = f"20{short_year}" if len(clean_anio) == 2 else clean_anio
                    y_match = next(
                        (o for o in opts if o["value"] in (full_year, short_year) or o["text"] in (full_year, short_year)),
                        None,
                    )
                    if y_match:
                        await sel.select_option(value=y_match["value"])
                        await sel.dispatch_event("change")

            cvv_input = page.locator('input[placeholder*="CVV" i]:visible').first
            if await cvv_input.count() > 0:
                await cvv_input.click()
                await cvv_input.fill(clean_cvv)
                await cvv_input.dispatch_event("change")

            titular_input = page.locator('input[placeholder*="Como aparece en la tarjeta" i]:visible').first
            if await titular_input.count() > 0:
                await titular_input.click()
                await titular_input.fill(clean_titular)
                await titular_input.dispatch_event("change")

            # Traer la ventana al frente y hacer scroll al captcha de letras y botón "Pagar"
            await self._set_window_minimized(page, False)
            await page.bring_to_front()
            captcha_input = page.locator('input[placeholder*="Escribe el texto mostrado" i]:visible').first
            if await captcha_input.count() > 0:
                await captcha_input.scroll_into_view_if_needed()

            # Esperar HITL a que el usuario resuelva el captcha de letras ("Enviar respuesta") y presione "Pagar"
            for _ in range(180):
                if page.is_closed() or downloaded_filename:
                    break
                url_low = page.url.lower()
                if "recibo" in url_low or "comprobante" in url_low or "exitoso" in url_low:
                    await page.wait_for_timeout(1500)
                    break
                await page.wait_for_timeout(1000)

            return {
                "success": True,
                "procedure": "Acta de Nacimiento",
                "pdf_filename": downloaded_filename,
                "message": "Pago en línea atendido en el portal oficial.",
            }
        except Exception as e:
            logger.error(f"Error en submit_card_and_wait_payment: {e}")
            return {"success": False, "error": str(e)}
        finally:
            if page:
                try:
                    await page.context.browser.close()
                except Exception:
                    pass
            await engine.close_browser()
            await engine.close_browser()

    async def start_llave_registro_flow(self, session_id: str = "default_session") -> Dict[str, Any]:
        """
        Paso 1 (sin Llave MX): Abre miregistrocivil -> Iniciar trámite -> en llave.gob.mx/oauth.xhtml
        hace clic en 'Crear cuenta', espera RegistroCiudadano.xhtml y minimiza la ventana para pedir la CURP en GovAssist.
        """
        prev = ACTIVE_ACTA_SESSIONS.pop(session_id, None)
        if prev:
            try:
                await prev[0].close_browser()
            except Exception:
                pass

        engine = PlaywrightBaseEngine(headless=self.headless)
        page: Optional[Page] = None
        keep_session_alive = False
        try:
            page = await engine.create_stealth_page()
            await page.goto(MIREGISTROCIVIL_INDEX_URL, wait_until="domcontentloaded", timeout=25000)
            await page.wait_for_timeout(1200)

            ver_detalle_btn = page.locator(
                ':has-text("Acta de nacimiento en línea") >> a:has-text("Ver detalle"), '
                ':has-text("Acta de nacimiento en línea") >> button:has-text("Ver detalle"), '
                'a:has-text("Ver detalle"), button:has-text("Ver detalle")'
            ).first
            if await ver_detalle_btn.count() > 0 and await ver_detalle_btn.is_visible():
                await ver_detalle_btn.scroll_into_view_if_needed()
                await ver_detalle_btn.click()
                await page.wait_for_timeout(1500)

            iniciar_btn = page.locator(
                'button:has-text("Iniciar trámite"), a:has-text("Iniciar trámite"), '
                'button:has-text("Iniciar tramite"), a:has-text("Iniciar tramite"), input[value*="Iniciar" i]'
            ).first
            if await iniciar_btn.count() > 0 and await iniciar_btn.is_visible():
                await iniciar_btn.scroll_into_view_if_needed()
                await iniciar_btn.click()
                await page.wait_for_timeout(1500)

            if "llave.gob.mx" not in page.url:
                llave_btn = page.locator(
                    'a[href*="llave.gob.mx"], button:has-text("Llave"), a:has-text("Llave"), '
                    'button:has-text("Iniciar sesión"), a:has-text("Iniciar sesión")'
                ).first
                if await llave_btn.count() > 0 and await llave_btn.is_visible():
                    await llave_btn.click()
                    await page.wait_for_timeout(1500)

            for _ in range(30):
                for p in page.context.pages:
                    if "llave.gob.mx" in p.url:
                        page = p
                        break
                if page.is_closed() or "llave.gob.mx" in page.url:
                    break
                await page.wait_for_timeout(500)

            # En oauth.xhtml, pulsar "Crear cuenta" (puede abrir una nueva pestaña RegistroCiudadano.xhtml)
            crear_btn = page.locator(
                'button:has-text("Crear cuenta"):visible, a:has-text("Crear cuenta"):visible, '
                'input[value*="Crear cuenta" i]:visible'
            ).first
            await crear_btn.wait_for(state="visible", timeout=15000)
            await crear_btn.scroll_into_view_if_needed()
            old_page = page
            await crear_btn.click()

            # Detectar si "Crear cuenta" abrió RegistroCiudadano.xhtml en una nueva pestaña y cambiar a ella
            for _ in range(30):
                found_reg = False
                for p in page.context.pages:
                    if "RegistroCiudadano" in p.url:
                        if p != page:
                            page = p
                        found_reg = True
                        break
                if found_reg:
                    break
                await page.wait_for_timeout(500)

            if page != old_page and not old_page.is_closed():
                try:
                    await old_page.close()
                except Exception:
                    pass

            # Esperar RegistroCiudadano.xhtml con el campo "Ingresa tu CURP"
            curp_input = page.locator('input[placeholder*="Ingresa tu CURP" i]:visible, input[id*="curp" i]:visible').first
            await curp_input.wait_for(state="visible", timeout=20000)
            await page.wait_for_timeout(300)

            # Esconder la ventana mientras GovAssist solicita y confirma la CURP
            await self._set_window_minimized(page, True)
            ACTIVE_ACTA_SESSIONS[session_id] = (engine, page)
            keep_session_alive = True
            return {
                "success": True,
                "procedure": "Creación de Cuenta Llave MX",
                "next_step": "llave_pedir_curp",
                "message": "Portal listo para crear tu Cuenta Llave MX. Dicta o escribe tu CURP aquí en GovAssist.",
            }
        except Exception as e:
            logger.error(f"Error en start_llave_registro_flow: {e}")
            return {"success": False, "error": str(e)}
        finally:
            if not keep_session_alive:
                if page:
                    try:
                        await page.context.browser.close()
                    except Exception:
                        pass
                await engine.close_browser()

    async def fill_llave_curp_and_wait_captcha(self, session_id: str, curp: str) -> Dict[str, Any]:
        """
        Paso 2 (sin Llave MX): Inyecta la CURP en RegistroCiudadano.xhtml, marca el checkbox de Aviso de Privacidad
        y Términos y Condiciones, y muestra la ventana para que el usuario resuelva el reCAPTCHA y valide sus datos.
        """
        sess = ACTIVE_ACTA_SESSIONS.get(session_id)
        if not sess:
            return {"success": False, "error": "No hay una sesión activa de registro Llave MX."}

        engine, page = sess
        keep_session_alive = True
        try:
            if page.is_closed():
                ACTIVE_ACTA_SESSIONS.pop(session_id, None)
                keep_session_alive = False
                return {"success": False, "error": "La ventana del navegador fue cerrada."}

            curp_clean = curp.strip().upper()
            curp_input = page.locator('input[placeholder*="Ingresa tu CURP" i]:visible, input[id*="curp" i]:visible').first
            await curp_input.wait_for(state="visible", timeout=15000)
            await curp_input.click()
            await curp_input.fill("")
            await curp_input.press_sequentially(curp_clean, delay=20)
            await curp_input.dispatch_event("input")
            await curp_input.dispatch_event("change")
            await curp_input.press("Tab")

            # Marcar el checkbox de Aviso de Privacidad y Términos y Condiciones
            chk_box = page.locator('.ui-chkbox-box:visible, input[type="checkbox"]:visible').first
            if await chk_box.count() > 0:
                await chk_box.scroll_into_view_if_needed()
                await chk_box.click(force=True)

            # Mostrar la ventana al usuario con su CURP llena para resolver reCAPTCHA y validar datos
            await self._set_window_minimized(page, False)
            await page.bring_to_front()

            # Esperar a que el usuario resuelva el reCAPTCHA, pulsar "Validar CURP" en automático
            # y detectar error de CURP o paso "Ingresa tu domicilio."
            curp_error_msg: Optional[str] = None
            domicilio_ready = False
            clicked_validate = False
            for _ in range(180):
                if page.is_closed():
                    ACTIVE_ACTA_SESSIONS.pop(session_id, None)
                    keep_session_alive = False
                    break

                # Detectar error de RENAPO / CURP ya registrada / sin uso
                err_loc = page.locator(
                    ':text("De acuerdo a la situación que reporta el RENAPO"):visible, '
                    ':text("ya se encuentra registrada"):visible, '
                    ':text("ya existe"):visible, '
                    ':text("no está activa"):visible, '
                    '.ui-messages-error:visible, .alert-danger:visible'
                ).first
                if await err_loc.count() > 0:
                    txt = (await err_loc.inner_text()).strip()
                    if txt and len(txt) > 10:
                        curp_error_msg = txt
                        keep_session_alive = False
                        ACTIVE_ACTA_SESSIONS.pop(session_id, None)
                        break

                # Detectar sección "Ingresa tu domicilio."
                cp_input = page.locator('input[placeholder*="Ingresa tu código postal" i]:visible').first
                if await cp_input.count() > 0:
                    domicilio_ready = True
                    await self._set_window_minimized(page, True)
                    break

                # Si el usuario ya resolvió el reCAPTCHA, hacer clic automático en "Validar CURP"
                if not clicked_validate:
                    captcha_solved = await page.evaluate("""
                        () => {
                            const resp = document.querySelector('textarea[name="g-recaptcha-response"]');
                            return Boolean(resp && resp.value && resp.value.trim().length > 0);
                        }
                    """)
                    if captcha_solved:
                        validar_btn = page.locator(
                            'button:has-text("Validar CURP"):visible, '
                            'a:has-text("Validar CURP"):visible, '
                            'input[value*="Validar CURP" i]:visible'
                        ).first
                        if await validar_btn.count() > 0 and await validar_btn.is_enabled():
                            clicked_validate = True
                            await validar_btn.scroll_into_view_if_needed()
                            await validar_btn.click()

                await page.wait_for_timeout(1000)

            if curp_error_msg:
                return {
                    "success": False,
                    "error": f"Llave MX reporta: {curp_error_msg}",
                }

            if domicilio_ready:
                return {
                    "success": True,
                    "procedure": "Creación de Cuenta Llave MX",
                    "next_step": "llave_domicilio",
                    "message": "CURP validada correctamente. Ahora indica tu domicilio aquí en GovAssist.",
                }

            return {
                "success": False,
                "error": "No se completó la validación de CURP en el tiempo esperado.",
            }
        except Exception as e:
            logger.error(f"Error en fill_llave_curp_and_wait_captcha: {e}")
            return {"success": False, "error": str(e)}
        finally:
            if not keep_session_alive:
                if page:
                    try:
                        await page.context.browser.close()
                    except Exception:
                        pass
                await engine.close_browser()

    async def fill_llave_domicilio_and_next(
        self,
        session_id: str,
        pais: str,
        codigo_postal: str,
        calle: str,
        num_exterior: str,
        num_interior: str = "",
    ) -> Dict[str, Any]:
        """
        Paso 3 (sin Llave MX): Inyecta País, Código Postal (esperando autocompletado de Estado/Alcaldía/Colonia),
        Calle, Número exterior y Número interior (opcional) y pulsa 'Siguiente ->'.
        """
        sess = ACTIVE_ACTA_SESSIONS.get(session_id)
        if not sess:
            return {"success": False, "error": "No hay una sesión activa de registro Llave MX."}

        engine, page = sess
        keep_session_alive = True
        try:
            if page.is_closed():
                ACTIVE_ACTA_SESSIONS.pop(session_id, None)
                keep_session_alive = False
                return {"success": False, "error": "La ventana del navegador fue cerrada."}

            # País de residencia (si es distinto de México)
            pais_clean = pais.strip() or "México"
            if pais_clean.lower() not in ("mexico", "méxico"):
                pais_select = page.locator('select:visible').first
                if await pais_select.count() > 0:
                    try:
                        await pais_select.select_option(label=pais_clean)
                        await pais_select.dispatch_event("change")
                    except Exception:
                        pass

            # Código Postal (dispara autocompletado de Estado, Alcaldía/Municipio y Colonia)
            cp_input = page.locator('input[placeholder*="Ingresa tu código postal" i]:visible').first
            await cp_input.wait_for(state="visible", timeout=10000)
            await cp_input.click()
            await cp_input.fill("")
            await cp_input.press_sequentially(codigo_postal.strip(), delay=25)
            await cp_input.dispatch_event("input")
            await cp_input.dispatch_event("change")
            await cp_input.press("Tab")
            await page.wait_for_timeout(1500)

            calle_input = page.locator('input[placeholder*="Ingresa una calle" i]:visible').first
            if await calle_input.count() > 0:
                await calle_input.click()
                await calle_input.fill(calle.strip())
                await calle_input.dispatch_event("change")

            ext_input = page.locator('input[placeholder*="número exterior" i]:visible').first
            if await ext_input.count() > 0:
                await ext_input.click()
                await ext_input.fill(num_exterior.strip())
                await ext_input.dispatch_event("change")

            if num_interior.strip():
                int_input = page.locator('input[placeholder*="número interior" i]:visible').first
                if await int_input.count() > 0:
                    await int_input.click()
                    await int_input.fill(num_interior.strip())
                    await int_input.dispatch_event("change")

            # Clic automático en "Siguiente ->"
            next_btn = page.locator('button:has-text("Siguiente"):visible, a:has-text("Siguiente"):visible').first
            if await next_btn.count() > 0:
                await next_btn.scroll_into_view_if_needed()
                await next_btn.click()
                await page.wait_for_timeout(1500)

            # Mantener minimizada la ventana mientras GovAssist pide celular y correo
            await self._set_window_minimized(page, True)
            return {
                "success": True,
                "procedure": "Creación de Cuenta Llave MX",
                "next_step": "llave_contacto",
                "message": "Domicilio registrado. Ahora indica tu número de celular y correo aquí en GovAssist.",
            }
        except Exception as e:
            logger.error(f"Error en fill_llave_domicilio_and_next: {e}")
            return {"success": False, "error": str(e)}
        finally:
            if not keep_session_alive:
                if page:
                    try:
                        await page.context.browser.close()
                    except Exception:
                        pass
                await engine.close_browser()

    async def fill_llave_contacto_and_next(
        self,
        session_id: str,
        telefono: str,
        correo: str = "",
    ) -> Dict[str, Any]:
        """
        Paso 4 (sin Llave MX): Inyecta celular (y confirmación) y correo (y confirmación),
        pulsa 'Siguiente ->' y mantiene minimizada la ventana para pedir la contraseña en GovAssist.
        """
        sess = ACTIVE_ACTA_SESSIONS.get(session_id)
        if not sess:
            return {"success": False, "error": "No hay una sesión activa de registro Llave MX."}

        engine, page = sess
        keep_session_alive = True
        try:
            if page.is_closed():
                ACTIVE_ACTA_SESSIONS.pop(session_id, None)
                keep_session_alive = False
                return {"success": False, "error": "La ventana del navegador fue cerrada."}

            tel_clean = "".join(ch for ch in telefono if ch.isdigit())[-10:]
            tel_inputs = page.locator('input[placeholder*="222" i]:visible, input[type="tel"]:visible')
            await tel_inputs.first.wait_for(state="visible", timeout=15000)
            t_count = await tel_inputs.count()
            for idx in range(min(t_count, 2)):
                inp = tel_inputs.nth(idx)
                await inp.click()
                await inp.fill("")
                await inp.press_sequentially(tel_clean, delay=20)
                await inp.dispatch_event("input")
                await inp.dispatch_event("change")
                await inp.press("Tab")

            correo_clean = correo.strip()
            email_inputs = page.locator(
                'input[placeholder*="correo" i]:visible, input[type="email"]:visible'
            )
            e_count = await email_inputs.count()
            for idx in range(min(e_count, 2)):
                inp = email_inputs.nth(idx)
                await inp.click()
                await inp.fill("")
                if correo_clean:
                    await inp.press_sequentially(correo_clean, delay=15)
                await inp.dispatch_event("input")
                await inp.dispatch_event("change")
                await inp.press("Tab")

            await page.wait_for_timeout(400)
            next_btn = page.locator('button:has-text("Siguiente"):visible, a:has-text("Siguiente"):visible').first
            if await next_btn.count() > 0:
                await next_btn.scroll_into_view_if_needed()
                await next_btn.click()

            # Esperar avance a Contraseña o detectar error de correo/celular (manteniendo la sesión viva)
            contact_error: Optional[str] = None
            password_ready = False
            for _ in range(15):
                if page.is_closed():
                    ACTIVE_ACTA_SESSIONS.pop(session_id, None)
                    keep_session_alive = False
                    return {"success": False, "error": "La ventana del navegador fue cerrada."}

                pwd_field = page.locator('input[type="password"]:visible').first
                if await pwd_field.count() > 0:
                    password_ready = True
                    break

                err_loc = page.locator(
                    ':text("ya está registrado"):visible, '
                    ':text("ya está registrada"):visible, '
                    ':text("ya se encuentra registrado"):visible, '
                    ':text("Intenta con uno distinto"):visible, '
                    '.ui-messages-error:visible, .alert-danger:visible'
                ).first
                if await err_loc.count() > 0:
                    txt = (await err_loc.inner_text()).strip()
                    if txt and len(txt) > 5:
                        contact_error = txt
                        break

                await page.wait_for_timeout(1000)

            await self._set_window_minimized(page, True)

            if contact_error:
                return {
                    "success": True,
                    "procedure": "Creación de Cuenta Llave MX",
                    "next_step": "llave_contacto",
                    "contact_error": contact_error,
                    "message": f"Llave MX reporta: {contact_error}",
                }

            if not password_ready:
                return {
                    "success": True,
                    "procedure": "Creación de Cuenta Llave MX",
                    "next_step": "llave_contacto",
                    "contact_error": "Verifica que tu número de celular o correo electrónico sean válidos y no estén registrados.",
                    "message": "Por favor verifica o corrige tu celular y correo para continuar.",
                }

            return {
                "success": True,
                "procedure": "Creación de Cuenta Llave MX",
                "next_step": "llave_password",
                "message": "Contacto registrado. Ahora genera tu contraseña aquí en GovAssist.",
            }
        except Exception as e:
            logger.error(f"Error en fill_llave_contacto_and_next: {e}")
            return {"success": False, "error": str(e)}
        finally:
            if not keep_session_alive:
                if page:
                    try:
                        await page.context.browser.close()
                    except Exception:
                        pass
                await engine.close_browser()

    async def fill_llave_password_and_create(self, session_id: str, password: str) -> Dict[str, Any]:
        """
        Paso 5 (sin Llave MX): Inyecta contraseña y confirmación en RAM, muestra la ventana para el reCAPTCHA,
        detecta que fue resuelto y pulsa automáticamente 'Crear cuenta'.
        """
        sess = ACTIVE_ACTA_SESSIONS.pop(session_id, None)
        if not sess:
            return {"success": False, "error": "No hay una sesión activa de registro Llave MX."}

        engine, page = sess
        try:
            if page.is_closed():
                return {"success": False, "error": "La ventana del navegador fue cerrada."}

            pwd_inputs = page.locator('input[type="password"]:visible')
            await pwd_inputs.first.wait_for(state="visible", timeout=15000)
            p_count = await pwd_inputs.count()
            for idx in range(min(p_count, 2)):
                inp = pwd_inputs.nth(idx)
                await inp.click()
                await inp.fill("")
                await inp.press_sequentially(password, delay=15)
                await inp.dispatch_event("input")
                await inp.dispatch_event("change")
                await inp.press("Tab")

            # Mostrar la ventana al usuario para que resuelva "No soy un robot"
            await self._set_window_minimized(page, False)
            await page.bring_to_front()

            clicked_create = False
            for sec in range(180):
                if page.is_closed():
                    break
                if clicked_create:
                    # Esperar breve confirmación/redirección tras pulsar Crear cuenta
                    await page.wait_for_timeout(2500)
                    break

                captcha_solved = await page.evaluate("""
                    () => {
                        const resp = document.querySelector('textarea[name="g-recaptcha-response"]');
                        return Boolean(resp && resp.value && resp.value.trim().length > 0);
                    }
                """)
                if captcha_solved:
                    create_btn = page.locator(
                        'button:has-text("Crear cuenta"):visible, a:has-text("Crear cuenta"):visible, '
                        'input[value*="Crear cuenta" i]:visible'
                    ).last
                    if await create_btn.count() > 0 and await create_btn.is_enabled():
                        clicked_create = True
                        await create_btn.scroll_into_view_if_needed()
                        await create_btn.click()
                        continue

                await page.wait_for_timeout(1000)

            return {
                "success": True,
                "procedure": "Creación de Cuenta Llave MX",
                "next_step": "llave_creada",
                "message": "¡Cuenta Llave MX creada! Ahora regresaremos al inicio del trámite para iniciar sesión con tu nueva cuenta.",
            }
        except Exception as e:
            logger.error(f"Error en fill_llave_password_and_create: {e}")
            return {"success": False, "error": str(e)}
        finally:
            if page:
                try:
                    await page.context.browser.close()
                except Exception:
                    pass
            await engine.close_browser()

    async def open_llave_registro(self, curp: str, codigo_postal: str, correo: str, telefono: str) -> Dict[str, Any]:
        """Abre el formulario oficial de creación de Cuenta Llave MX y precarga CURP y contacto."""
        engine = PlaywrightBaseEngine(headless=self.headless)
        page: Optional[Page] = None
        try:
            page = await engine.create_stealth_page()
            await page.goto(LLAVE_REGISTRO_URL, wait_until="domcontentloaded", timeout=25000)

            curp_input = page.locator('input[id*="curp"], input[name*="curp"]').first
            if await curp_input.count() > 0 and await curp_input.is_visible():
                await curp_input.fill(curp)

            cp_input = page.locator('input[id*="cp"], input[id*="codigoPostal"], input[name*="codigoPostal"]').first
            if await cp_input.count() > 0 and await cp_input.is_visible():
                await cp_input.fill(codigo_postal)

            await page.wait_for_timeout(5000)
            return {
                "success": True,
                "message": "Formulario de creación de Cuenta Llave MX abierto y prellenado con tus datos.",
                "procedure": "Creación de Cuenta Llave MX",
                "requires_hitl": True,
            }
        except Exception as e:
            logger.error(f"Error en ActaLlaveBot.open_llave_registro: {e}")
            return {"success": False, "error": str(e)}
        finally:
            if page:
                try:
                    await page.context.browser.close()
                except Exception:
                    pass
            await engine.close_browser()


acta_llave_bot = ActaLlaveBot(
    headless=os.getenv("RPA_HEADLESS", "false").lower() == "true" or sys.platform != "darwin"
)
