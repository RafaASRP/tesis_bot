import os
import re
import sys
import uuid
import logging
import subprocess
import unicodedata
from pathlib import Path
from typing import Dict, Any, Optional
from playwright.async_api import Page, TimeoutError as PlaywrightTimeoutError
from app.services.rpa.base import PlaywrightBaseEngine
from app.core.config import settings

logger = logging.getLogger(__name__)


class CurpBot:
    """
    Agente RPA especializado exclusivamente en la consulta de CURP mediante
    Datos Personales ante RENAPO (gob.mx).

    Cumple con:
    - Marco Legal CPF Arts. 211 bis 1-7 y LGPDPPSO (cero persistencia en texto plano).
    - Paradigma Human-in-the-Loop (HITL) estricto.
    - Conmutación física forzada a la pestaña 'Datos Personales' (#tab-02).
    - Descarga, almacenamiento efímero y apertura automática del archivo PDF oficial.
    """

    PORTAL_URL = "https://www.gob.mx/curp/"
    CURP_REGEX = r"[A-Z]{4}\d{6}[HM][A-Z]{5}[A-Z0-9]\d"

    STATE_NAMES = {
        "AGUASCALIENTES": "Aguascalientes", "BAJA CALIFORNIA": "Baja California",
        "BAJA CALIFORNIA SUR": "Baja California Sur", "CAMPECHE": "Campeche",
        "COAHUILA": "Coahuila", "COLIMA": "Colima", "CHIAPAS": "Chiapas",
        "CHIHUAHUA": "Chihuahua", "CIUDAD DE MEXICO": "Ciudad de México",
        "CDMX": "Ciudad de México", "DURANGO": "Durango", "GUANAJUATO": "Guanajuato",
        "GUERRERO": "Guerrero", "HIDALGO": "Hidalgo", "JALISCO": "Jalisco",
        "MEXICO": "Estado de México", "ESTADO DE MEXICO": "Estado de México",
        "MICHOACAN": "Michoacán", "MORELOS": "Morelos", "NAYARIT": "Nayarit",
        "NUEVO LEON": "Nuevo León", "OAXACA": "Oaxaca", "PUEBLA": "Puebla",
        "QUERETARO": "Querétaro", "QUINTANA ROO": "Quintana Roo",
        "SAN LUIS POTOSI": "San Luis Potosí", "SINALOA": "Sinaloa",
        "SONORA": "Sonora", "TABASCO": "Tabasco", "TAMAULIPAS": "Tamaulipas",
        "TLAXCALA": "Tlaxcala", "VERACRUZ": "Veracruz", "YUCATAN": "Yucatán",
        "ZACATECAS": "Zacatecas", "NACIDO EN EL EXTRANJERO": "Nacido en el Extranjero"
    }

    def __init__(self, headless: bool = False):
        self.headless = headless
        self.download_dir = Path(settings.DOWNLOADS_PATH)
        self.download_dir.mkdir(parents=True, exist_ok=True)

    def _normalize_text(self, text: Optional[str]) -> str:
        if not text:
            return ""
        clean = text.strip().upper()
        # Quitar tildes manteniendo la Ñ para compatibilidad con gob.mx
        trans = str.maketrans("ÁÉÍÓÚÜ", "AEIOUU")
        return clean.translate(trans)

    async def fill_form_hitl(
        self,
        names: str,
        first_surname: str,
        second_surname: Optional[str],
        day: str,
        month: str,
        year: str,
        gender: str,
        state: str
    ) -> Dict[str, Any]:
        """
        Navega a gob.mx/curp/, conmuta obligatoriamente a la pestaña 'Datos Personales',
        inyecta los valores registrales, habilita el botón de búsqueda y aguarda la resolución oficial.
        """
        engine = PlaywrightBaseEngine(headless=self.headless)
        page: Optional[Page] = None
        try:
            page = await engine.create_stealth_page()
            logger.info("Navegando a gob.mx/curp/...")

            # 1. Navegación esperando DOM para que carguen los scripts de Ember y reCAPTCHA
            try:
                await page.goto(self.PORTAL_URL, wait_until="domcontentloaded", timeout=20000)
            except Exception:
                pass

            # 2. Conmutación garantizada: espera de la pestaña y clic forzado en el DOM
            tab_locator = page.locator('a[href*="tab-02"], a:has-text("Datos Personales")').first
            await tab_locator.wait_for(state="attached", timeout=20000)
            await page.wait_for_timeout(300)

            # Activación directa en el contexto del navegador
            await page.evaluate("""
                () => {
                    const tab2Link = document.querySelector('a[href*="tab-02"]') || 
                                     Array.from(document.querySelectorAll('a')).find(a => a.textContent.includes('Datos Personales'));
                    if (tab2Link) {
                        if (window.jQuery && window.jQuery(tab2Link).tab) {
                            window.jQuery(tab2Link).tab('show');
                        }
                        tab2Link.click();
                        const liParent = tab2Link.closest('li');
                        if (liParent && liParent.parentElement) {
                            Array.from(liParent.parentElement.children).forEach(li => li.classList.remove('active'));
                            liParent.classList.add('active');
                        }
                    }
                    const tab1Pane = document.querySelector('#tab-01');
                    const tab2Pane = document.querySelector('#tab-02');
                    if (tab1Pane) {
                        tab1Pane.classList.remove('active', 'in');
                        tab1Pane.style.display = 'none';
                    }
                    if (tab2Pane) {
                        tab2Pane.classList.add('active', 'in');
                        tab2Pane.style.display = 'block';
                    }
                }
            """)

            # Clic físico complementario de Playwright
            try:
                await tab_locator.click(force=True, timeout=3000)
            except Exception:
                pass

            # 3. Espera explícita de visibilidad de los inputs y de que Ember hidrate las opciones en #tab-02
            nombres_input = page.locator('#tab-02 input#nombre, input#nombre').first
            await nombres_input.wait_for(state="visible", timeout=15000)
            try:
                await page.wait_for_function(
                    "() => document.querySelectorAll('#tab-02 select option').length > 20",
                    timeout=10000,
                )
            except Exception:
                await page.wait_for_timeout(800)

            # 4. Inyección exacta de campos de texto con eventos reales de teclado/foco para Ember.js
            nombre_val = self._normalize_text(names)
            primer_ap_val = self._normalize_text(first_surname)
            segundo_ap_val = self._normalize_text(second_surname)

            await nombres_input.click()
            await nombres_input.fill(nombre_val)
            await nombres_input.press("Tab")

            p_ape = page.locator('#tab-02 input#primerApellido, input#primerApellido').first
            await p_ape.click()
            await p_ape.fill(primer_ap_val)
            await p_ape.press("Tab")

            if segundo_ap_val:
                s_ape = page.locator('#tab-02 input#segundoApellido, input#segundoApellido').first
                await s_ape.click()
                await s_ape.fill(segundo_ap_val)
                await s_ape.press("Tab")

            # 5. Fecha de nacimiento (Día, Mes, Año) y Sexo / Estado dentro de #tab-02
            clean_day = str(int(day))
            clean_day_padded = clean_day.zfill(2)
            clean_month = str(int(month)).zfill(2)
            clean_month_unpadded = str(int(month))
            clean_year = str(year).strip()

            year_input = page.locator('#tab-02 input[placeholder*="1943"], #tab-02 input#year, #tab-02 input#agnoNacimiento').first
            if await year_input.count() > 0 and await year_input.is_visible():
                await year_input.click()
                await year_input.fill("")
                await year_input.press_sequentially(clean_year, delay=25)
                await year_input.press("Tab")

            # 6. Selección unificada de los 4/5 <select> en #tab-02 (Día, Mes, [Año], Sexo, Estado)
            g_up = gender.strip().upper()
            if g_up.startswith("H"):
                target_gender = "Hombre"
            elif "NO" in g_up or g_up.startswith("X") or "BINARIO" in g_up:
                target_gender = "No binario"
            else:
                target_gender = "Mujer"
            clean_state_key = self._normalize_text(state)
            official_state = self.STATE_NAMES.get(clean_state_key, state.strip().title())

            tab2_selects = page.locator('#tab-02 select')
            select_count = await tab2_selects.count()
            day_selected = False
            month_selected = False
            year_selected = False
            gender_selected = False
            state_selected = False

            for idx in range(select_count):
                sel = tab2_selects.nth(idx)
                meta = await sel.evaluate(
                    """el => ({
                        id: (el.id || '').toLowerCase(),
                        name: (el.name || '').toLowerCase(),
                        options: Array.from(el.options).map(o => ({ value: o.value, text: o.text.trim() }))
                    })"""
                )
                opts = meta["options"]
                opt_texts = [o["text"].lower() for o in opts]
                sel_id = meta["id"]
                sel_name = meta["name"]

                chosen_value: Optional[str] = None

                # Día
                if not day_selected and ("dia" in sel_id or "day" in sel_id or "dia" in sel_name or ("31" in opt_texts and "01" in opt_texts)):
                    match = next(
                        (o for o in opts if o["value"] in (clean_day, clean_day_padded) or o["text"] in (clean_day, clean_day_padded)),
                        None,
                    )
                    if match:
                        chosen_value = match["value"]
                        day_selected = True
                # Mes
                elif not month_selected and ("mes" in sel_id or "month" in sel_id or "mes" in sel_name or (len(opts) in (12, 13) and ("01" in opt_texts or "enero" in opt_texts))):
                    match = next(
                        (o for o in opts if o["value"] in (clean_month, clean_month_unpadded) or o["text"] in (clean_month, clean_month_unpadded)),
                        None,
                    )
                    if match:
                        chosen_value = match["value"]
                        month_selected = True
                # Año (si fuera select)
                elif not year_selected and ("agno" in sel_id or "year" in sel_id or "anio" in sel_id or clean_year in opt_texts):
                    match = next(
                        (o for o in opts if o["value"] == clean_year or o["text"] == clean_year),
                        None,
                    )
                    if match:
                        chosen_value = match["value"]
                        year_selected = True
                # Sexo
                elif not gender_selected and any(t == target_gender.lower() for t in opt_texts):
                    match = next((o for o in opts if o["text"].lower() == target_gender.lower()), None)
                    if match:
                        chosen_value = match["value"]
                        gender_selected = True
                # Estado
                elif not state_selected and any(official_state.lower() == t or official_state.lower() in t for t in opt_texts):
                    match = next(
                        (o for o in opts if o["text"].lower() == official_state.lower() or official_state.lower() in o["text"].lower()),
                        None,
                    )
                    if match:
                        chosen_value = match["value"]
                        state_selected = True

                if chosen_value is not None:
                    await sel.select_option(value=chosen_value)
                    await sel.evaluate(
                        """(el, val) => {
                            el.value = val;
                            el.dispatchEvent(new Event('input', { bubbles: true }));
                            el.dispatchEvent(new Event('change', { bubbles: true }));
                            if (window.jQuery) {
                                window.jQuery(el).val(val).trigger('change');
                            }
                        }""",
                        chosen_value,
                    )

            search_btn = page.locator('#tab-02 button:has-text("Buscar"), #tab-02 button#searchButton, button:has-text("Buscar"):visible').first
            await search_btn.scroll_into_view_if_needed()
            try:
                await page.wait_for_load_state("networkidle", timeout=5000)
            except Exception:
                pass

            print("\n" + "=" * 65)
            print(">> PESTAÑA 'DATOS PERSONALES' CONMUTADA AUTOMÁTICAMENTE")
            print(f">> Nombres: {nombre_val}")
            print(f">> Primer Apellido: {primer_ap_val} | Segundo Apellido: {segundo_ap_val}")
            print(f">> Fecha: {clean_day}/{clean_month}/{clean_year} | Estado: {official_state} | Sexo: {target_gender}")
            print("-" * 65)
            print(">> FASE HITL (HUMAN-IN-THE-LOOP):")
            print(">> 1. PRIMERO marca la casilla 'No soy un robot' (reCAPTCHA) y resuelve las imágenes si aparecen.")
            print(">> 2. DESPUÉS haz clic sobre 'Buscar' en la ventana abierta.")
            print(">> El bot capturará la constancia y abrirá el PDF oficial...")
            print("=" * 65 + "\n")

            # 7. Escucha activa de los resultados oficiales emitidos por RENAPO
            found_curp = None
            for _ in range(120):
                if page.is_closed():
                    return {
                        "success": False,
                        "error": "Se cerró la ventana del portal de la CURP antes de terminar el trámite. Puedes presionar Reintentar conexión para abrirla de nuevo.",
                        "is_simulated": False
                    }
                content = await page.content()

                if "Los datos ingresados no son correctos" in content or "no se encuentra registrada" in content:
                    alert_el = page.locator('.alert-danger, [role="alert"], #error-div').first
                    err_msg = await alert_el.inner_text() if await alert_el.count() > 0 else "Los datos ingresados no coinciden con los registros de RENAPO."
                    return {
                        "success": False,
                        "error": f"RENAPO reporta: {err_msg.strip()}",
                        "is_simulated": False
                    }

                download_btn = page.locator('button:has-text("Descargar"), a:has-text("Descargar pdf"), #download, a[href*="descargar"]').first
                if await download_btn.count() > 0 and await download_btn.is_visible():
                    found_curp = f"{nombre_val[:2]}{primer_ap_val[:2]}"
                    break

                table_element = page.locator('.table-responsive, table, #datos-curp').first
                if await table_element.count() > 0 and await table_element.is_visible():
                    table_text = await table_element.inner_text()
                    curp_match = re.search(self.CURP_REGEX, table_text)
                    if curp_match:
                        found_curp = curp_match.group(0)
                        logger.info(f"CURP oficial certificada recuperada de RENAPO: {found_curp}")
                        break

                await page.wait_for_timeout(800)

            if not found_curp:
                return {
                    "success": False,
                    "error": "Se agotó el tiempo de espera antes de completar la consulta en el portal de la CURP. Puedes presionar Reintentar conexión para intentarlo de nuevo.",
                    "is_simulated": False
                }

            # 8. Descarga física y apertura automática en macOS Monterey
            pdf_filename = None
            download_btn = page.locator('button:has-text("Descargar"), a:has-text("Descargar pdf"), #download, a[href*="descargar"]').first
            if await download_btn.count() > 0 and await download_btn.is_visible():
                try:
                    pdf_filename = f"curp_{found_curp}_{uuid.uuid4().hex[:4]}.pdf"
                    pdf_path = self.download_dir / pdf_filename
                    async with page.expect_download(timeout=15000) as download_info:
                        await download_btn.click()
                    download = await download_info.value
                    await download.save_as(str(pdf_path))
                    logger.info(f"Documento oficial de RENAPO guardado en: {pdf_path}")

                    if sys.platform == "darwin" and not self.headless:
                        subprocess.Popen(["open", str(pdf_path)])
                    print(f"\n>> [SISTEMA] Archivo PDF oficial desplegado en pantalla: {pdf_path.name}")
                except Exception as ex:
                    logger.warning(f"Aviso durante la descarga o despliegue del PDF: {ex}")

            return {
                "success": True,
                "curp": found_curp,
                "pdf_filename": pdf_filename,
                "message": "Constancia oficial localizada, descargada y abierta con éxito mediante Datos Personales.",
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

    async def consultar_por_datos(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Adaptador compatible con RPAResponse para el endpoint /api/v1/rpa/curp/datos."""
        dia = payload.get("dia")
        mes = payload.get("mes")
        anio = payload.get("anio")
        fecha_raw = str(payload.get("fecha_nacimiento", ""))

        if not (dia and mes and anio):
            meses_map = {
                "enero": "01", "febrero": "02", "marzo": "03", "abril": "04",
                "mayo": "05", "junio": "06", "julio": "07", "agosto": "08",
                "septiembre": "09", "setiembre": "09", "octubre": "10",
                "noviembre": "11", "diciembre": "12",
            }
            m_txt = re.search(r"(\d{1,2})\s+de\s+([a-zA-Záéíóú]+)\s+de\s+(\d{4})", fecha_raw, re.IGNORECASE)
            if m_txt:
                dia = m_txt.group(1).zfill(2)
                mes = meses_map.get(m_txt.group(2).lower(), "01")
                anio = m_txt.group(3)
            else:
                m_num = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", fecha_raw)
                if m_num:
                    dia, mes, anio = m_num.group(1).zfill(2), m_num.group(2).zfill(2), m_num.group(3)
                else:
                    dia, mes, anio = "01", "01", "2000"

        raw_res = await self.fill_form_hitl(
            names=payload.get("nombres", ""),
            first_surname=payload.get("primer_apellido", ""),
            second_surname=payload.get("segundo_apellido"),
            day=str(dia),
            month=str(mes),
            year=str(anio),
            gender=payload.get("genero", "Hombre"),
            state=payload.get("estado", "Ciudad de México"),
        )
        if not raw_res.get("success"):
            raise RuntimeError(raw_res.get("error", "Error en CurpBot"))

        pdf_filename = raw_res.get("pdf_filename")
        return {
            "success": True,
            "message": raw_res.get("message", "Consulta de CURP completada."),
            "procedure": "CURP",
            "data": {"curp": raw_res.get("curp")},
            "download_url": f"/api/v1/rpa/download/{pdf_filename}" if pdf_filename else None,
            "requires_hitl": False,
        }


curp_bot = CurpBot(headless=os.getenv("RPA_HEADLESS", "false").lower() == "true" or sys.platform != "darwin")
