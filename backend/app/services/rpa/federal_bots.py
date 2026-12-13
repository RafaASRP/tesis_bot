import logging
import os
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, Optional
from playwright.async_api import Page
from app.core.config import settings
from app.services.rpa.base import PlaywrightBaseEngine

logger = logging.getLogger(__name__)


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

    async def _run_portal_session(
        self,
        url: str,
        procedure_name: str,
        prefix: str,
        fill_fn,
        timeout_seconds: int = 180,
        success_url_fragment: Optional[str] = None,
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

    async def run_semanas_imss(self, curp: str, nss: str, correo: str) -> Dict[str, Any]:
        async def _fill(page: Page):
            for selector, val in [
                ('input[id*="curp"], input[name*="curp"]', curp.upper()),
                ('input[id*="nss"], input[name*="nss"]', nss),
                ('input[id*="correo"], input[name*="correo"], input[type="email"]', correo),
            ]:
                el = page.locator(selector).first
                if await el.count() > 0 and await el.is_visible():
                    await el.fill(val)

        return await self._run_portal_session(
            self.IMSS_SEMANAS_URL, "Semanas Cotizadas IMSS", "imss_semanas", _fill
        )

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
                f"Revisa tu correo ({correo}), copia la liga de verificación del IMSS y pégala aquí para descargar tus 2 documentos."
            )
        return res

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
