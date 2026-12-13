import os
import re
import sys
import uuid
import logging
import subprocess
from pathlib import Path
from typing import Dict, Any, Optional
from playwright.async_api import Page, TimeoutError as PlaywrightTimeoutError
from app.services.rpa.base import PlaywrightBaseEngine
from app.core.config import settings

logger = logging.getLogger(__name__)


class CurpClaveBot:
    """
    Agente RPA aislado para la consulta de CURP mediante Clave Alfanumérica.
    
    Arquitectura Definitiva:
    - Sin interrupciones de red (preserva callbacks de reCAPTCHA y PDF).
    - Inyección por portapapeles de hardware (insert_text) para eludir los
      bloqueos reactivos de Ember.js.
    - Extracción automatizada del PDF y despliegue en macOS.
    """

    PORTAL_URL = "https://www.gob.mx/curp/"
    CURP_REGEX = r"^[A-Z]{4}\d{6}[HMX][A-Z]{5}[A-Z0-9]\d$"

    def __init__(self, headless: bool = False):
        self.headless = headless
        # Almacén efímero de PDFs tramitados conforme a la arquitectura del monorepo
        self.download_dir = Path(settings.DOWNLOADS_PATH)
        self.download_dir.mkdir(parents=True, exist_ok=True)

    def _normalize_curp(self, curp: Optional[str]) -> str:
        return curp.strip().upper() if curp else ""

    async def execute_query(self, curp_clave: str) -> Dict[str, Any]:
        clean_curp = self._normalize_curp(curp_clave)
        if not re.match(self.CURP_REGEX, clean_curp):
            return {
                "success": False,
                "error": f"La clave '{clean_curp}' no cumple con el formato de 18 caracteres.",
                "is_simulated": False
            }

        engine = PlaywrightBaseEngine(headless=self.headless)
        page: Optional[Page] = None
        try:
            page = await engine.create_stealth_page()
            logger.info("Navegando a gob.mx/curp/...")
            
            # Navegación esperando DOM para que cargue reCAPTCHA y Ember.js
            try:
                await page.goto(self.PORTAL_URL, wait_until="domcontentloaded", timeout=20000)
            except Exception:
                pass

            # 1. Replicar exactamente el flujo de CurpBot: activar pestaña #tab-01 en Ember/Bootstrap antes de llenar
            tab1_locator = page.locator('a[href*="tab-01"], a:has-text("Clave Única")').first
            await tab1_locator.wait_for(state="attached", timeout=20000)
            await page.wait_for_timeout(300)

            await page.evaluate("""
                () => {
                    const tab1Link = document.querySelector('a[href*="tab-01"]') ||
                                     Array.from(document.querySelectorAll('a')).find(a => a.textContent.includes('Clave Única'));
                    if (tab1Link) {
                        if (window.jQuery && window.jQuery(tab1Link).tab) {
                            window.jQuery(tab1Link).tab('show');
                        }
                        tab1Link.click();
                    }
                }
            """)
            try:
                await tab1_locator.click(force=True, timeout=3000)
            except Exception:
                pass

            curp_input = page.locator(
                '#tab-01 input#curpinput, #tab-01 input#curp, input[placeholder*="Ingresa tu CURP"], #tab-01 input[type="text"], input#curp'
            ).first
            await curp_input.wait_for(state="visible", timeout=15000)

            try:
                await page.wait_for_function(
                    "() => document.querySelectorAll('#tab-02 select option').length > 20 && Boolean(window.grecaptcha)",
                    timeout=10000,
                )
            except Exception:
                await page.wait_for_timeout(1200)

            # 2. Llenado secuencial natural + habilitación del botón Buscar (como en versión original)
            await curp_input.click()
            await curp_input.press_sequentially(clean_curp, delay=40)
            await curp_input.press("Tab")

            search_btn = page.locator(
                '#tab-01 button:has-text("Buscar"), #tab-01 button#searchButton, button:has-text("Buscar"):visible'
            ).first
            await page.evaluate("""
                () => {
                    const btn = document.getElementById('searchButton');
                    if (btn) {
                        btn.removeAttribute('disabled');
                        btn.disabled = false;
                    }
                }
            """)
            try:
                await search_btn.scroll_into_view_if_needed()
            except Exception:
                pass
            try:
                await page.wait_for_load_state("networkidle", timeout=5000)
            except Exception:
                pass
            
            print("\n" + "=" * 65)
            print(">> [MÓDULO CLAVE] INYECCIÓN POR HARDWARE COMPLETADA")
            print(f">> Clave ingresada: {clean_curp}")
            print("-" * 65)
            print(">> FASE HITL (HUMAN-IN-THE-LOOP):")
            print(">> 1. PRIMERO resuelve el reCAPTCHA ('No soy un robot').")
            print(">> 2. DESPUÉS haz clic sobre 'Buscar'.")
            print(">> 3. NO DESCARGUES EL DOCUMENTO MANUALMENTE. Deja que el bot lo intercepte.")
            print("=" * 65 + "\n")

            # 3. Escucha activa de los resultados (mismo patrón que CurpBot)
            found_curp = None
            download_btn = page.locator(
                'button:has-text("Descargar"), a:has-text("Descargar pdf"), #download, a[href*="descargar"]'
            ).first

            for _ in range(150):  # Espera HITL de hasta 2 minutos
                if page.is_closed():
                    return {
                        "success": False,
                        "error": "Se cerró la ventana del portal de la CURP antes de terminar el trámite. Puedes presionar Reintentar conexión para abrirla de nuevo.",
                        "is_simulated": False
                    }
                content = await page.content()

                if "Los datos ingresados no son correctos" in content or "no se encuentra registrada" in content:
                    alert_el = page.locator('.alert-danger, [role="alert"], #error-div').first
                    err_msg = await alert_el.inner_text() if await alert_el.count() > 0 else "La CURP ingresada no coincide con los registros de RENAPO."
                    return {
                        "success": False,
                        "error": f"RENAPO reporta: {err_msg.strip()}",
                        "is_simulated": False
                    }

                if await download_btn.count() > 0 and await download_btn.is_visible():
                    found_curp = clean_curp
                    logger.info(f"Botón de descarga localizado para: {found_curp}")
                    break

                await page.wait_for_timeout(800)

            if not found_curp:
                return {
                    "success": False,
                    "error": "Se agotó el tiempo de espera antes de completar la consulta en el portal de la CURP. Puedes presionar Reintentar conexión para intentarlo de nuevo.",
                    "is_simulated": False
                }

            # 4. Descarga controlada y apertura automática
            pdf_filename = f"curp_{found_curp}_{uuid.uuid4().hex[:4]}.pdf"
            pdf_path = self.download_dir / pdf_filename
            
            try:
                # El bot captura el Blob en red sin fallos
                async with page.expect_download(timeout=15000) as download_info:
                    await download_btn.click()
                
                download = await download_info.value
                await download.save_as(str(pdf_path))
                logger.info(f"Documento oficial de RENAPO guardado en: {pdf_path}")

                if sys.platform == "darwin" and not self.headless:
                    subprocess.Popen(["open", str(pdf_path)])
                print(f"\n>> [SISTEMA] Archivo PDF oficial desplegado en pantalla: {pdf_path.name}")
            except Exception as ex:
                logger.warning(f"Error al interceptar el PDF: {ex}")
                return {
                    "success": False,
                    "error": f"Fallo en la descarga del PDF: {ex}",
                    "is_simulated": False
                }

            return {
                "success": True,
                "curp": found_curp,
                "pdf_filename": pdf_filename,
                "message": "Constancia oficial localizada, descargada y abierta con éxito.",
                "is_simulated": False
            }

        except PlaywrightTimeoutError:
            return {
                "success": False,
                "error": "Se agotó el tiempo de espera al conectar con el portal de la CURP. Puedes presionar Reintentar conexión para intentarlo de nuevo.",
                "is_simulated": False
            }
        except Exception as e:
            logger.error(f"Error en interacción RPA: {e}")
            err_low = str(e).lower()
            if "has been closed" in err_low or "target closed" in err_low or "target page" in err_low:
                friendly = "Se cerró la ventana del portal de la CURP antes de terminar el trámite. Puedes presionar Reintentar conexión para abrirla de nuevo."
            elif "timeout" in err_low:
                friendly = "Se agotó el tiempo de espera en el portal de la CURP. Puedes presionar Reintentar conexión para intentarlo de nuevo."
            else:
                friendly = str(e)
            return {
                "success": False,
                "error": friendly,
                "is_simulated": False
            }
        finally:
            if page:
                try:
                    await page.context.browser.close()
                except Exception:
                    pass
            await engine.close_browser()

    async def consultar_por_clave(self, curp: str) -> Dict[str, Any]:
        """Adaptador compatible con RPAResponse para el endpoint /api/v1/rpa/curp/clave."""
        raw_res = await self.execute_query(curp)
        if not raw_res.get("success"):
            raise RuntimeError(raw_res.get("error", "Error en CurpClaveBot"))

        pdf_filename = raw_res.get("pdf_filename")
        return {
            "success": True,
            "message": raw_res.get("message", "Consulta de CURP por clave completada."),
            "procedure": "CURP",
            "data": {"curp": raw_res.get("curp")},
            "download_url": f"/api/v1/rpa/download/{pdf_filename}" if pdf_filename else None,
            "requires_hitl": False,
        }


curp_clave_bot = CurpClaveBot(headless=os.getenv("RPA_HEADLESS", "false").lower() == "true" or sys.platform != "darwin")
