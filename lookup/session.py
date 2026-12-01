"""Browser session manager: headful Chromium under Xvfb + Cloudflare/Terms.

Why headful: the site's Cloudflare Turnstile rejects headless fingerprints.
A real (headed) browser on a virtual display passes after one checkbox click.
Challenges fire on NAVIGATIONS only, so this session is started ONCE per run
and all data extraction happens through in-page fetch() (see search.py).
"""
from __future__ import annotations

import time
from pathlib import Path

from .config import Config
from .cancellation import LookupPaused


class BrowserSession:
    def __init__(self, cfg: Config, should_stop=None):
        self.cfg = cfg
        self._pw = None
        self._browser = None
        self._context = None
        self._page = None
        self.should_stop = should_stop or (lambda: False)

    # -- lifecycle -----------------------------------------------------------

    def start(self) -> None:
        from playwright.sync_api import sync_playwright  # lazy import

        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(
            headless=bool(self.cfg.headless),
            args=[
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-blink-features=AutomationControlled",
            ],
        )
        self._context = self._browser.new_context(
            viewport={"width": self.cfg.viewport_w, "height": self.cfg.viewport_h},
            locale="en-US",
        )
        self._context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
        )
        self._context.set_default_timeout(15000)
        self._page = self._context.new_page()
        self._page.goto(self.cfg.search_url, wait_until="domcontentloaded",
                        timeout=self.cfg.request_timeout_s * 1000)
        self.wait_until_ready()
        self.accept_terms()

    def close(self, on_error: bool = False) -> None:
        if on_error:
            self._save_debug_screenshot()
        for attr in ("_page", "_context", "_browser"):
            obj = getattr(self, attr, None)
            try:
                if obj:
                    (obj.close() if attr != "_page" else obj.close())
            except Exception:
                pass
            setattr(self, attr, None)
        try:
            if self._pw:
                self._pw.stop()
        except Exception:
            pass
        self._pw = None

    # -- health / challenges ---------------------------------------------------

    def title(self) -> str:
        try:
            return self._page.title() if self._page else ""
        except Exception:
            return ""

    def is_challenged(self) -> bool:
        return "just a moment" in self.title().lower()

    def wait_until_ready(self, timeout_s: int | None = None) -> bool:
        """Poll the title; on a challenge, try to clear the Turnstile widget."""
        timeout_s = timeout_s or self.cfg.challenge_timeout_s
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if self.should_stop():
                raise LookupPaused()
            if not self.is_challenged():
                return True
            self._try_clear_turnstile()
            time.sleep(3)
        self._save_debug_screenshot()
        raise RuntimeError(
            "Cloudflare challenge not cleared within "
            f"{timeout_s}s (see debug screenshot in the out directory)"
        )

    def ensure_ready(self) -> None:
        """Call before any in-page fetch; re-clears a challenge if one appeared."""
        if self.should_stop():
            raise LookupPaused()
        if self.is_challenged():
            self.wait_until_ready()
        self.accept_terms()

    def _try_clear_turnstile(self) -> None:
        page = self._page
        # 1) try the checkbox inside the challenge iframe
        for f in page.frames:
            if "challenges.cloudflare.com" not in (f.url or ""):
                continue
            for sel in ("input[type='checkbox']", "label.ctp-checkbox-label",
                        "#challenge-stage"):
                try:
                    loc = f.locator(sel).first
                    if loc.count() and loc.is_visible():
                        loc.click(timeout=3000)
                        time.sleep(2.5)
                        if not self.is_challenged():
                            return
                except Exception:
                    continue
        # 2) fallback: trusted mouse click at the widget's checkbox position
        try:
            iframes = page.locator(
                "iframe[src*='challenges.cloudflare.com'], "
                "iframe[title*='Cloudflare']"
            )
            for i in range(iframes.count()):
                box = iframes.nth(i).bounding_box()
                if not box:
                    continue
                for dx, dy in ((30, box["height"] / 2),
                               (box["width"] / 2, box["height"] / 2)):
                    page.mouse.move(box["x"] + dx, box["y"] + dy)
                    time.sleep(0.15)
                    page.mouse.down()
                    page.mouse.up()
                    time.sleep(2.5)
                    if not self.is_challenged():
                        return
        except Exception:
            pass

    # -- terms modal -----------------------------------------------------------

    def accept_terms(self) -> None:
        try:
            btn = self._page.locator("button:has-text('Agree'), a:has-text('Agree')").first
            if btn.count():
                btn.click(timeout=5000)
                self._page.wait_for_selector(".modal.in", state="detached",
                                             timeout=4000)
        except Exception:
            pass  # modal absent or already dismissed

    # -- JS bridge -------------------------------------------------------------

    def eval(self, script: str, arg=None):
        if self.should_stop():
            raise LookupPaused()
        return self._page.evaluate(script, arg)

    # -- debugging -------------------------------------------------------------

    def _save_debug_screenshot(self) -> None:
        try:
            out = Path(self.cfg.out_dir) / "debug"
            out.mkdir(parents=True, exist_ok=True)
            path = out / f"challenge_{int(time.time())}.png"
            self._page.screenshot(path=str(path))
        except Exception:
            pass
