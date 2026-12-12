import contextlib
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
from amdl.errors import UserError
from amdl.storage import delete_value, get_value, set_value

if TYPE_CHECKING:
    from playwright.sync_api import Browser, BrowserContext, Page, Playwright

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
                logger.warning("Apple Music sign-in did not complete. Opening the sign-in window again.")
                if not self._login():
                    raise UserError("Apple Music sign-in failed. Run amdl again and finish signing in in the browser.")
        except LoginCancelledError as exc:
            raise UserError(
                "The sign-in window was closed. Run amdl again and leave it open until sign-in finishes."
            ) from exc
        except PlaywrightError as exc:
            raise UserError(
                "Could not complete Apple Music sign-in in the browser. Open music.apple.com and try again."
            ) from exc
        except OSError as exc:
            raise UserError(
                "Could not access saved Apple Music credentials. Check your amdl settings or keyring."
            ) from exc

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
        try:
            self._clear_credentials()
        except OSError as exc:
            raise UserError(
                "Could not clear saved Apple Music credentials. Check your amdl settings or keyring."
            ) from exc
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
        try:
            subprocess.run(
                [sys.executable, "-m", "playwright", "install", "chromium"],
                capture_output=True,
                text=True,
                check=True,
            )
        except subprocess.CalledProcessError as exc:
            logger.debug("Chromium installer output: %s", exc.stderr)
            raise UserError(
                "Could not install Chromium for Apple Music sign-in. "
                "Check your connection or install Chrome or Chromium."
            ) from exc
        except OSError as exc:
            raise UserError("Could not start the Chromium installer. Reinstall amdl and try again.") from exc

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
        except PlaywrightError as exc:
            raise UserError(
                "Could not open the Apple Music sign-in window. Run amdl from a graphical desktop. "
                "On Linux, check that Chromium's system dependencies are installed."
            ) from exc

    def _browser_login(self) -> AppleMusicCredentials | None:
        with sync_playwright() as playwright:
            browser = self._launch_browser(playwright)
            page = None

            try:
                context = browser.new_context()
                page = context.new_page()
                return self._sign_in(page, context)
            except PlaywrightError as exc:
                if not browser.is_connected() or (page is not None and page.is_closed()):
                    raise LoginCancelledError("Browser was closed") from exc
                raise
            finally:
                with contextlib.suppress(PlaywrightError):
                    browser.close()

    def _sign_in(self, page: Page, context: BrowserContext) -> AppleMusicCredentials:
        logger.info("Please sign in to Apple Music in the browser window.")
        response = page.goto(APPLE_MUSIC_URL)
        if response is not None and not response.ok:
            msg = f"Apple Music sign-in returned HTTP {response.status}. Try again in a few minutes."
            raise UserError(msg)

        while not page.is_closed():
            user_token = self._find_user_token(context)
            if user_token is not None:
                return AppleMusicCredentials(user_token, self._acquire_media_token(context))
            page.wait_for_timeout(500)
        raise LoginCancelledError("Browser was closed")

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
        if not response.ok:
            msg = f"Apple Music sign-in returned HTTP {response.status}. Try again in a few minutes."
            raise UserError(msg)
        html = response.text()

        # find index JS file
        match = re.search(r'/assets/index[^"]*\.js', html)
        if not match:
            raise UserError("Could not find the Apple Music sign-in script. Try again or check for an amdl update.")
        index_js_uri = match.group(0)

        # fetch index JS file
        response = context.request.get(f"{APPLE_MUSIC_URL}{index_js_uri}")
        if not response.ok:
            msg = f"Apple Music sign-in script returned HTTP {response.status}. Try again in a few minutes."
            raise UserError(msg)
        js = response.text()

        # extract the JWT token (starts with eyJ)
        match = re.search(r'"(eyJ[A-Za-z0-9\-_]+\.eyJ[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+)"', js)
        if not match:
            raise UserError("Could not read the Apple Music sign-in token. Try again or check for an amdl update.")

        return match.group(1)
