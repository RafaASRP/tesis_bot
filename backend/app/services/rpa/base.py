import contextvars
import logging
import os
import sys
from typing import Dict, Optional
from playwright.async_api import async_playwright, Browser, BrowserContext, Page, Playwright

logger = logging.getLogger(__name__)

# Registro de páginas activas para vista remota interactiva en producción (Render/Docker sin monitor)
REMOTE_SESSION_VAR: contextvars.ContextVar[str] = contextvars.ContextVar("remote_session_id", default="")
REMOTE_VIEW_PAGES: Dict[str, Page] = {}
REMOTE_VIEW_HIDDEN: Dict[str, bool] = {}


def set_remote_session_id(session_id: str) -> None:
    REMOTE_SESSION_VAR.set(session_id or "default_session")


def set_remote_view_hidden(session_id: str, hidden: bool) -> None:
    if session_id:
        REMOTE_VIEW_HIDDEN[session_id] = hidden


def is_server_headless_env() -> bool:
    return sys.platform.startswith("linux") and not os.environ.get("DISPLAY")


class PlaywrightBaseEngine:
    """
    Motor base para agentes RPA optimizado para macOS Monterey y contenedores Linux en producción.
    Utiliza instancias efímeras de Chromium.
    """

    def __init__(self, headless: bool = False):
        self.headless = True if is_server_headless_env() else headless
        self._playwright: Optional[Playwright] = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None
        self._remote_sid: str = REMOTE_SESSION_VAR.get("") or "default_session"

    async def init_browser(self) -> Browser:
        """Inicializa Google Chrome / Chromium según el entorno."""
        if not self._playwright:
            self._playwright = await async_playwright().start()

        if not self._browser:
            launch_args = [
                "--disable-blink-features=AutomationControlled",
                "--window-position=0,0",
                "--no-first-run",
                "--no-default-browser-check",
            ]
            if is_server_headless_env():
                launch_args.extend([
                    "--no-sandbox",
                    "--disable-dev-shm-usage",
                    "--disable-gpu",
                ])
            try:
                if is_server_headless_env():
                    raise RuntimeError("Use bundled chromium on headless Linux")
                self._browser = await self._playwright.chromium.launch(
                    channel="chrome",
                    headless=self.headless,
                    args=launch_args
                )
            except Exception:
                self._browser = await self._playwright.chromium.launch(
                    headless=self.headless,
                    args=launch_args
                )

        return self._browser

    async def create_stealth_page(self) -> Page:
        """Crea un contexto aislado con huella nativa."""
        browser = await self.init_browser()
        self._context = await browser.new_context(
            viewport={"width": 1280, "height": 800},
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
            locale="es-MX",
            timezone_id="America/Mexico_City"
        )

        await self._context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            window.chrome = { runtime: {} };
            Object.defineProperty(navigator, 'languages', { get: () => ['es-MX', 'es', 'en'] });
            Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
        """)

        page = await self._context.new_page()
        if self._remote_sid:
            REMOTE_VIEW_PAGES[self._remote_sid] = page
            REMOTE_VIEW_HIDDEN[self._remote_sid] = False
        return page

    async def close_browser(self):
        """Cierre ordenado de recursos de Playwright."""
        if self._remote_sid:
            REMOTE_VIEW_PAGES.pop(self._remote_sid, None)
            REMOTE_VIEW_HIDDEN.pop(self._remote_sid, None)
        if self._context:
            try:
                await self._context.close()
            except Exception:
                pass
            self._context = None

        if self._browser:
            try:
                await self._browser.close()
            except Exception:
                pass
            self._browser = None

        if self._playwright:
            try:
                await self._playwright.stop()
            except Exception:
                pass
            self._playwright = None
