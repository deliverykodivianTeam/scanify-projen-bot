"""Manages Progen Desktop process attachment, authentication, and home-screen recovery."""

from __future__ import annotations

import logging

from ..config import BotConfig
from .selectors import ProgenSelectors
from .ui_backend import UiAutomationBackend

logger = logging.getLogger(__name__)


class ProgenSessionManager:
    """Keeps Progen Desktop authenticated and on a clean state between invoices."""

    def __init__(self, config: BotConfig, selectors: ProgenSelectors, ui: UiAutomationBackend) -> None:
        self.config = config
        self.selectors = selectors
        self.ui = ui

    def ensure_authenticated(self) -> None:
        """Attach/launch Progen and log in whenever the login window is active."""
        self.ui.connect_or_launch(
            self.config.progen_exe_path,
            self.selectors.main_window.title_re,
            timeout=self.config.step_timeout_seconds,
        )

        login_title = self.selectors.login_window.title_re
        if not self.ui.window_exists(login_title, timeout=2.0):
            self.ui.focus_window(self.selectors.main_window.title_re, timeout=self.config.step_timeout_seconds)
            return

        username = self.config.progen_username
        password = self.config.progen_password
        if not username or not password:
            if self.config.mode == "dry_run":
                username = username or "dry_run_user"
                password = password or "dry_run_pass"
            else:
                raise ValueError("PROGEN_USERNAME and PROGEN_PASSWORD are required to authenticate Progen Desktop.")

        logger.info("Authenticating Progen Desktop user '%s'...", username)
        sel = self.selectors.login_window
        self.ui.set_text(login_title, sel.username, username, timeout=self.config.step_timeout_seconds)
        self.ui.set_text(login_title, sel.password, password, timeout=self.config.step_timeout_seconds)

        if sel.company and self.config.progen_company:
            self.ui.select_dropdown(login_title, sel.company, self.config.progen_company, timeout=self.config.step_timeout_seconds)
        if sel.branch and self.config.progen_branch:
            self.ui.select_dropdown(login_title, sel.branch, self.config.progen_branch, timeout=self.config.step_timeout_seconds)

        self.ui.click(login_title, sel.login_button, timeout=self.config.step_timeout_seconds)

        if not self.ui.window_exists(self.selectors.main_window.title_re, timeout=self.config.step_timeout_seconds):
            raise RuntimeError("Login submitted, but Progen main window did not appear.")

    def reset_to_home(self) -> None:
        """Dismiss stray modals/tabs so the next invoice job starts from a clean state."""
        try:
            self.ui.dismiss_optional_popups(self.selectors.confirmation.popup_confirm_buttons, timeout=1.0)
            if self.selectors.invoice_screen.cancel_button and self.ui.control_exists(
                self.selectors.main_window.title_re,
                self.selectors.invoice_screen.cancel_button,
                timeout=1.0,
            ):
                self.ui.click(
                    self.selectors.main_window.title_re,
                    self.selectors.invoice_screen.cancel_button,
                    timeout=3,
                )
            self.ui.send_keys(self.selectors.main_window.title_re, "{ESC}", timeout=3)
        except Exception as exc:
            logger.warning("Best-effort Progen reset encountered notice: %s", exc)
