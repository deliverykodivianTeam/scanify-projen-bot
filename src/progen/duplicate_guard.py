"""Pre-post idempotency guard inside Progen Desktop to prevent duplicate vouchers."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from ..config import BotConfig
from ..models import InvoicePayload
from .selectors import ProgenSelectors
from .ui_backend import UiAutomationBackend

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DuplicateCheckResult:
    exists: bool
    voucher_number: str = ""


class DuplicateGuard:
    """Checks Progen's invoice search/register screen by Vendor + Invoice No prior to entry."""

    def __init__(self, config: BotConfig, selectors: ProgenSelectors, ui: UiAutomationBackend) -> None:
        self.config = config
        self.selectors = selectors
        self.ui = ui

    def check_existing_invoice(self, payload: InvoicePayload) -> DuplicateCheckResult:
        main_win = self.selectors.main_window.title_re
        nav = self.selectors.navigation
        search_sel = self.selectors.duplicate_search
        if not search_sel.enabled:
            logger.debug("Pre-post UI duplicate search disabled in selectors config; skipping.")
            return DuplicateCheckResult(exists=False)

        if nav.duplicate_search_menu and self.ui.control_exists(main_win, nav.duplicate_search_menu, timeout=1.5):
            self.ui.click(main_win, nav.duplicate_search_menu, timeout=self.config.step_timeout_seconds)
        else:
            self.ui.send_keys(main_win, nav.duplicate_search_shortcut, timeout=self.config.step_timeout_seconds)

        if search_sel.vendor_filter:
            vendor_key = payload.vendor.progen_vendor_code or payload.vendor.name
            self.ui.set_text(main_win, search_sel.vendor_filter, vendor_key, timeout=self.config.step_timeout_seconds)

        self.ui.set_text(
            main_win,
            search_sel.invoice_no_filter,
            payload.invoice_number,
            timeout=self.config.step_timeout_seconds,
        )
        self.ui.click(main_win, search_sel.search_button, timeout=self.config.step_timeout_seconds)

        found_voucher = self.ui.get_text(
            main_win,
            search_sel.result_voucher_field,
            timeout=self.config.step_timeout_seconds,
        ).strip()

        if search_sel.close_button and self.ui.control_exists(main_win, search_sel.close_button, timeout=1.0):
            self.ui.click(main_win, search_sel.close_button, timeout=self.config.step_timeout_seconds)
        else:
            self.ui.send_keys(main_win, "{ESC}", timeout=self.config.step_timeout_seconds)

        if found_voucher:
            logger.warning(
                "Invoice [%s] for vendor [%s] already exists in Progen as voucher [%s].",
                payload.invoice_number,
                payload.vendor.name,
                found_voucher,
            )
            return DuplicateCheckResult(exists=True, voucher_number=found_voucher)

        return DuplicateCheckResult(exists=False)
