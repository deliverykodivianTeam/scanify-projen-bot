"""Deterministic Scenario 2 invoice posting state machine for Progen Desktop ERP."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from ..config import BotConfig
from ..models import InvoicePayload, LineItem, PostingResult, format_progen_date
from .duplicate_guard import DuplicateGuard
from .selectors import ControlSelector, ProgenSelectors
from .session import ProgenSessionManager
from .ui_backend import UiAutomationBackend

logger = logging.getLogger(__name__)


class ProgenInvoicePoster:
    """Executes Scenario 2 invoice creation, PDF attachment, and Voucher Number capture."""

    def __init__(
        self,
        config: BotConfig,
        selectors: ProgenSelectors,
        ui: UiAutomationBackend,
        session: ProgenSessionManager,
        duplicate_guard: DuplicateGuard,
    ) -> None:
        self.config = config
        self.selectors = selectors
        self.ui = ui
        self.session = session
        self.duplicate_guard = duplicate_guard

    def post_invoice(self, payload: InvoicePayload, local_pdf_path: Path) -> PostingResult:
        started_at = datetime.now(timezone.utc).isoformat()
        current_step = "INIT"
        main_win = self.selectors.main_window.title_re

        try:
            if not local_pdf_path.exists():
                raise FileNotFoundError(f"Original invoice PDF missing: {local_pdf_path}")

            # 1. Ensure Progen Desktop is open and authenticated
            current_step = "LOGIN"
            self.session.ensure_authenticated()

            # 2. Idempotency / duplicate guard inside Progen
            current_step = "DUPLICATE_CHECK"
            dup = self.duplicate_guard.check_existing_invoice(payload)
            if dup.exists:
                return PostingResult(
                    job_id=payload.job_id,
                    document_id=payload.document_id,
                    status="ALREADY_POSTED",
                    voucher_number=dup.voucher_number,
                    started_at=started_at,
                )

            # 3. Open Direct / Purchase Invoice entry screen (or click New)
            current_step = "OPEN_INVOICE_SCREEN"
            self._open_invoice_screen()
            self._raise_if_blocking_popup()

            # 4. Fill header fields and verify critical invoice number read-back
            current_step = "FILL_HEADER"
            self._fill_header(payload)
            self._raise_if_blocking_popup()

            # 5. Populate line items (Purchase Details subform or tab-grid)
            current_step = "FILL_LINE_ITEMS"
            if (
                self.selectors.line_grid.entry_mode == "purchase_details_subform"
                and self.selectors.purchase_details is not None
            ):
                self._fill_purchase_details(payload)
            else:
                self._fill_line_items(payload.line_items)
            self._raise_if_blocking_popup()

            # 5b. Optionally trigger Gen. Entries on FoxPro main screen
            if self.selectors.invoice_screen.gen_entries_button:
                current_step = "GEN_ENTRIES"
                self.ui.click(
                    main_win,
                    self.selectors.invoice_screen.gen_entries_button,
                    timeout=self.config.step_timeout_seconds,
                )
                self._raise_if_blocking_popup()

            # 6. Attach original PDF
            current_step = "ATTACH_PDF"
            self._attach_pdf(local_pdf_path)
            self._raise_if_blocking_popup()

            # 7. Save invoice and check for validation errors or confirmation popups
            current_step = "SAVE_INVOICE"
            self.ui.click(
                main_win,
                self.selectors.invoice_screen.save_button,
                timeout=self.config.save_timeout_seconds,
            )
            self._raise_if_blocking_popup()
            dismissed_msgs = self.ui.dismiss_optional_popups(
                self.selectors.confirmation.popup_confirm_buttons,
                timeout=3.0,
            )

            # 8. Capture generated Voucher Number
            current_step = "READ_VOUCHER"
            voucher_no = self._capture_voucher_number(dismissed_msgs)
            if not voucher_no:
                raise RuntimeError("Invoice saved, but Voucher Number could not be extracted from Progen UI.")

            self.session.reset_to_home()
            return PostingResult(
                job_id=payload.job_id,
                document_id=payload.document_id,
                status="POSTED",
                voucher_number=voucher_no,
                started_at=started_at,
            )

        except Exception as exc:
            logger.exception("Posting failed for job [%s] at step [%s]: %s", payload.job_id, current_step, exc)
            screenshot_path = (
                self.config.resolve_path(self.config.error_screenshot_dir)
                / f"{payload.job_id}_{current_step}.png"
            )
            saved_shot = ""
            try:
                self.ui.capture_screenshot(screenshot_path, title_re=main_win)
                saved_shot = str(screenshot_path)
            except Exception as shot_exc:
                logger.warning("Failed to capture failure screenshot: %s", shot_exc)

            self.session.reset_to_home()
            return PostingResult(
                job_id=payload.job_id,
                document_id=payload.document_id,
                status="FAILED",
                failed_step=current_step,
                error_message=str(exc),
                screenshot_path=saved_shot,
                started_at=started_at,
            )

    def _raise_if_blocking_popup(self) -> None:
        conf = self.selectors.confirmation
        msg = self.ui.check_blocking_dialog(
            conf.blocking_dialog_titles,
            conf.popup_confirm_buttons,
            timeout=0.8,
        )
        if msg:
            raise RuntimeError(f"Progen dialog blocked posting: {msg}")

    def _set_optional_field(
        self,
        title_re: str,
        selector: ControlSelector | None,
        value: str,
        *,
        commit_key: str = "",
    ) -> None:
        if selector is None or not value:
            return
        self.ui.set_text(
            title_re,
            selector,
            value,
            timeout=self.config.step_timeout_seconds,
            commit_key=commit_key,
        )

    def _open_invoice_screen(self) -> None:
        main_win = self.selectors.main_window.title_re
        nav = self.selectors.navigation
        if nav.open_invoice_menu and self.ui.control_exists(main_win, nav.open_invoice_menu, timeout=1.5):
            self.ui.click(main_win, nav.open_invoice_menu, timeout=self.config.step_timeout_seconds)
        elif nav.open_invoice_shortcut:
            self.ui.send_keys(main_win, nav.open_invoice_shortcut, timeout=self.config.step_timeout_seconds)

    def _fill_header(self, payload: InvoicePayload) -> None:
        main_win = self.selectors.main_window.title_re
        inv_sel = self.selectors.invoice_screen
        timeout = self.config.step_timeout_seconds
        commit_key = inv_sel.confirm_after_field_key

        if inv_sel.bill_from_combo and payload.progen_bill_from:
            self.ui.select_dropdown(main_win, inv_sel.bill_from_combo, payload.progen_bill_from, timeout=timeout)
        if inv_sel.invoice_type_combo and payload.progen_invoice_type:
            self.ui.select_dropdown(main_win, inv_sel.invoice_type_combo, payload.progen_invoice_type, timeout=timeout)

        vendor_value = payload.vendor.progen_vendor_code or payload.vendor.name
        self.ui.set_text(main_win, inv_sel.vendor_field, vendor_value, timeout=timeout, commit_key=commit_key)

        purchase_ac = payload.progen_purchase_account or self.config.default_purchase_account
        self._set_optional_field(main_win, inv_sel.purchase_account_field, purchase_ac, commit_key=commit_key)

        self.ui.set_text(
            main_win,
            inv_sel.invoice_number_field,
            payload.invoice_number,
            timeout=timeout,
            commit_key=commit_key,
        )

        formatted_inv_date = format_progen_date(payload.invoice_date)
        self.ui.set_text(
            main_win,
            inv_sel.invoice_date_field,
            formatted_inv_date,
            timeout=timeout,
            commit_key=commit_key,
        )

        if inv_sel.due_date_field and payload.due_date:
            self.ui.set_text(
                main_win,
                inv_sel.due_date_field,
                format_progen_date(payload.due_date),
                timeout=timeout,
                commit_key=commit_key,
            )
        if inv_sel.round_off_field and payload.round_off != Decimal("0"):
            self.ui.set_text(
                main_win,
                inv_sel.round_off_field,
                f"{payload.round_off:.2f}",
                timeout=timeout,
                commit_key=commit_key,
            )
        if inv_sel.remarks_field and payload.remarks:
            self.ui.set_text(main_win, inv_sel.remarks_field, payload.remarks, timeout=timeout, commit_key=commit_key)
        if inv_sel.total_amount_field:
            self.ui.set_text(
                main_win,
                inv_sel.total_amount_field,
                f"{payload.total_amount:.2f}",
                timeout=timeout,
                commit_key=commit_key,
            )

        # Read-back sanity check on critical Invoice Number field
        read_back = self.ui.get_text(main_win, inv_sel.invoice_number_field, timeout=timeout).strip()
        if read_back and read_back != payload.invoice_number:
            raise ValueError(
                f"Header verification failed: expected invoice_number='{payload.invoice_number}', read back='{read_back}'."
            )

    def _resolve_tax_rates(self, payload: InvoicePayload, item: LineItem) -> tuple[Decimal, Decimal, Decimal]:
        """Return (igst_rate, cgst_rate, sgst_rate) matching FoxPro Purchase Details."""
        is_interstate = (
            item.igst_rate > 0
            or item.igst_amount > 0
            or payload.igst_amount > 0
            or "INTERSTATE" in payload.tax_type.upper()
        )
        if is_interstate:
            igst = item.igst_rate if item.igst_rate > 0 else item.tax_rate
            return igst, Decimal("0"), Decimal("0")

        if item.cgst_rate > 0 or item.sgst_rate > 0:
            return Decimal("0"), item.cgst_rate, item.sgst_rate

        if item.tax_rate > 0:
            half = item.tax_rate / Decimal("2")
            return Decimal("0"), half, half

        return Decimal("0"), Decimal("0"), Decimal("0")

    def _fill_purchase_details(self, payload: InvoicePayload) -> None:
        main_win = self.selectors.main_window.title_re
        pd_sel = self.selectors.purchase_details
        if pd_sel is None:
            raise RuntimeError("purchase_details selectors must be set when entry_mode='purchase_details_subform'.")

        timeout = self.config.step_timeout_seconds
        commit_key = self.selectors.invoice_screen.confirm_after_field_key

        self.ui.click(main_win, pd_sel.open_button, timeout=timeout)
        self._raise_if_blocking_popup()

        for index, item in enumerate(payload.line_items):
            if index > 0 and pd_sel.add_row_button:
                self.ui.click(main_win, pd_sel.add_row_button, timeout=timeout)

            gs_val = item.gs_indicator or self.config.default_gs_indicator
            self._set_optional_field(main_win, pd_sel.gs_indicator_field, gs_val, commit_key=commit_key)
            self._set_optional_field(main_win, pd_sel.hsn_sac_field, item.hsn_sac, commit_key=commit_key)

            self.ui.set_text(main_win, pd_sel.description_field, item.description, timeout=timeout, commit_key=commit_key)
            self.ui.set_text(main_win, pd_sel.quantity_field, str(item.quantity), timeout=timeout, commit_key=commit_key)
            self._set_optional_field(main_win, pd_sel.uom_field, item.unit, commit_key=commit_key)
            self.ui.set_text(
                main_win,
                pd_sel.rate_field,
                f"{item.unit_price:.2f}",
                timeout=timeout,
                commit_key=commit_key,
            )
            if pd_sel.taxable_value_field and item.line_total > 0:
                self.ui.set_text(
                    main_win,
                    pd_sel.taxable_value_field,
                    f"{item.line_total:.2f}",
                    timeout=timeout,
                    commit_key=commit_key,
                )

            igst_rate, cgst_rate, sgst_rate = self._resolve_tax_rates(payload, item)
            if igst_rate > 0:
                self._set_optional_field(main_win, pd_sel.igst_rate_field, f"{igst_rate:.2f}", commit_key=commit_key)
            else:
                if cgst_rate > 0:
                    self._set_optional_field(
                        main_win, pd_sel.cgst_rate_field, f"{cgst_rate:.2f}", commit_key=commit_key
                    )
                if sgst_rate > 0:
                    self._set_optional_field(
                        main_win, pd_sel.sgst_rate_field, f"{sgst_rate:.2f}", commit_key=commit_key
                    )

            itc_val = item.itc_eligibility or self.config.default_itc_eligibility
            self._set_optional_field(main_win, pd_sel.itc_eligibility_field, itc_val, commit_key=commit_key)

        self.ui.click(main_win, pd_sel.back_button, timeout=timeout)

    def _fill_line_items(self, line_items: list[LineItem]) -> None:
        main_win = self.selectors.main_window.title_re
        grid_sel = self.selectors.line_grid
        timeout = self.config.step_timeout_seconds

        self.ui.click(main_win, grid_sel.grid_container, timeout=timeout)
        for index, item in enumerate(line_items):
            if index > 0 and grid_sel.add_row_button and self.ui.control_exists(main_win, grid_sel.add_row_button, timeout=1.0):
                self.ui.click(main_win, grid_sel.add_row_button, timeout=timeout)

            row_map = {
                "item_code": item.item_code or item.description[:20],
                "description": item.description,
                "hsn_sac": item.hsn_sac,
                "quantity": str(item.quantity),
                "unit_price": f"{item.unit_price:.2f}",
                "tax_rate": f"{item.tax_rate:.2f}",
                "line_total": f"{item.line_total:.2f}",
            }
            for col_idx, col_name in enumerate(grid_sel.columns_order):
                cell_val = row_map.get(col_name, "")
                if cell_val:
                    self.ui.send_keys(main_win, cell_val, timeout=timeout)
                if col_idx < len(grid_sel.columns_order) - 1:
                    self.ui.send_keys(main_win, grid_sel.cell_next_key, timeout=timeout)
            self.ui.send_keys(main_win, grid_sel.row_next_key, timeout=timeout)

    def _attach_pdf(self, local_pdf_path: Path) -> None:
        main_win = self.selectors.main_window.title_re
        att_sel = self.selectors.attachment
        timeout = self.config.step_timeout_seconds

        self.ui.click(main_win, att_sel.attach_button, timeout=timeout)
        self._raise_if_blocking_popup()

        if att_sel.add_file_button:
            self.ui.click(main_win, att_sel.add_file_button, timeout=timeout)

        self.ui.handle_open_file_dialog(att_sel.dialog_title_re, local_pdf_path, timeout=timeout)

        if att_sel.save_close_button:
            self.ui.click(main_win, att_sel.save_close_button, timeout=timeout)

        if att_sel.attached_filename_indicator:
            attached_text = self.ui.get_text(main_win, att_sel.attached_filename_indicator, timeout=timeout)
            if attached_text and local_pdf_path.name not in attached_text:
                raise RuntimeError(
                    f"PDF attachment verification failed: expected '{local_pdf_path.name}' in '{attached_text}'."
                )

    def _capture_voucher_number(self, dismissed_msgs: list[str]) -> str:
        main_win = self.selectors.main_window.title_re
        conf_sel = self.selectors.confirmation
        raw_text = self.ui.get_text(
            main_win, conf_sel.voucher_number_field, timeout=self.config.save_timeout_seconds
        ).strip()

        candidates = [raw_text, *dismissed_msgs]
        pattern = re.compile(conf_sel.voucher_regex, re.IGNORECASE)
        for text in candidates:
            if not text:
                continue
            match = pattern.search(text)
            if match:
                groups = [g for g in match.groups() if g]
                if groups:
                    return groups[0].strip()

        if raw_text and " " not in raw_text:
            return raw_text
        return ""
