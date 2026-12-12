import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
lazy import shutil
lazy import subprocess
lazy import sys

lazy from playwright.sync_api import Error as PlaywrightError
lazy from playwright.sync_api import sync_playwright

from amdl.config import APPLE_MUSIC_URL
from amdl.storage import delete_value, get_value, set_value

if TYPE_CHECKING:
    from playwright.sync_api import Browser, BrowserContext, Playwright

logger = logging.getLogger(__name__)

_SYSTEM_BROWSER_CHANNELS = ("chrome", "msedge")
_SYSTEM_BROWSER_EXECUTABLES = (
    "chromium",
    "chromium-browser",
    "google-chrome",
    "google-chrome-stable",
)


@dataclass
class AppleMusicCredentials:
    user_token: str
    media_token: str


class LoginCancelledError(Exception):
    pass


class AppleMusicAuthenticator:
    def __init__(self) -> None:
        self.credentials: AppleMusicCredentials | None = None

    def login(self) -> None:
        try:
            if not self._login():
                logger.warning("Authentication failed. Clearing credentials and prompting login.")
                if not self._login():
                    raise SystemExit("Authentication failed.")
        except LoginCancelledError as e:
            raise SystemExit("Login cancelled: browser was closed") from e

    def _login(self) -> bool:
        credentials = self._load_credentials()
        if credentials is not None:
            self.credentials = credentials
            return True
        self._clear_credentials()

        credentials = self._browser_login()
        if credentials is None:
            return False

        self.credentials = credentials
        self._save_credentials(credentials)
        logger.info("Authentication successful")
        return True

    def logout(self) -> None:
        self._clear_credentials()
        logger.info("Logged out")

    def _clear_credentials(self) -> None:
        logger.debug("Deleting stored credentials")
        self.credentials = None
        for key in ("user_token", "media_token"):
            delete_value(key)

    @staticmethod
    def _load_credentials() -> AppleMusicCredentials | None:
        user_token = get_value("user_token")
        media_token = get_value("media_token")
        return AppleMusicCredentials(user_token, media_token) if user_token and media_token else None

    @staticmethod
    def _save_credentials(credentials: AppleMusicCredentials) -> None:
        set_value("user_token", credentials.user_token)
        set_value("media_token", credentials.media_token)

    @staticmethod
    def ensure_chromium() -> None:
        logger.info("Installing Chromium browser for first-time Apple Music login...")
        subprocess.run(
            [sys.executable, "-m", "playwright", "install", "chromium"],
            check=True,
        )

    @staticmethod
    def _try_launch_system_browser(playwright: Playwright) -> Browser | None:
        for channel in _SYSTEM_BROWSER_CHANNELS:
            try:
                return playwright.chromium.launch(headless=False, channel=channel)
            except PlaywrightError:
                logger.debug("System browser channel %r unavailable", channel)

        for binary in _SYSTEM_BROWSER_EXECUTABLES:
            if executable := shutil.which(binary):
                try:
                    return playwright.chromium.launch(headless=False, executable_path=executable)
                except PlaywrightError:
                    logger.debug("System browser executable %r unavailable", executable)

        return None

    def _launch_browser(self, playwright: Playwright) -> Browser:
        if not Path(playwright.chromium.executable_path).exists():
            browser = self._try_launch_system_browser(playwright)
            if browser is not None:
                return browser
            self.ensure_chromium()

        try:
            return playwright.chromium.launch(headless=False)
        except PlaywrightError as e:
            msg = (
                "Failed to launch browser for Apple Music login. "
                "Ensure a graphical display is available, or install Chrome/Chromium "
                f"(or run 'playwright install-deps chromium' on Linux): {e}"
            )
            raise SystemExit(msg) from e

    def _browser_login(self) -> AppleMusicCredentials | None:
        with sync_playwright() as playwright:
            browser = self._launch_browser(playwright)

            try:
                context = browser.new_context()
                page = context.new_page()
                logger.info("Please sign in to Apple Music in the browser window.")
                _ = page.goto(APPLE_MUSIC_URL)

                while True:
                    user_token = self._find_user_token(context)
                    if user_token is not None:
                        media_token = self._acquire_media_token(context)
                        return AppleMusicCredentials(user_token, media_token)

                    if page.is_closed():
                        raise LoginCancelledError("Browser was closed")

                    try:
                        page.wait_for_timeout(500)
                    except PlaywrightError as e:
                        raise LoginCancelledError("Browser was closed") from e

            finally:
                browser.close()

    @staticmethod
    def _find_user_token(context: BrowserContext) -> str | None:
        for cookie in context.cookies():
            if cookie.get("name") == "media-user-token":
                return cookie.get("value")
        return None

    @staticmethod
    def _acquire_media_token(context: BrowserContext) -> str:
        # fetch main page
        response = context.request.get(APPLE_MUSIC_URL)
        html = response.text()

        # find index JS file
        match = re.search(r'/assets/index[^"]*\.js', html)
        if not match:
            raise RuntimeError("Could not find index JS URI")
        index_js_uri = match.group(0)

        # fetch index JS file
        response = context.request.get(f"{APPLE_MUSIC_URL}{index_js_uri}")
        js = response.text()

        # extract the JWT token (starts with eyJ)
        match = re.search(r'"(eyJ[A-Za-z0-9\-_]+\.eyJ[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+)"', js)
        if not match:
            raise RuntimeError("Could not find media token in JS")

        return match.group(1)
