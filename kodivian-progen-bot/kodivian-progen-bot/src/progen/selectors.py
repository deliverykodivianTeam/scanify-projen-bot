"""Centralized selector schema and loader for Progen Desktop UI controls."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class SelectorNotConfiguredError(RuntimeError):
    """Raised when live UI automation is invoked before Phase 0 selectors are mapped."""


class ControlSelector(BaseModel):
    """Identifies a single UIA or Win32 control inside Progen Desktop."""

    auto_id: str | None = None
    title: str | None = None
    title_re: str | None = None
    control_type: str | None = None
    class_name: str | None = None
    found_index: int | None = None
    top_min: int | None = None
    top_max: int | None = None
    left_min: int | None = None
    left_max: int | None = None
    optional: bool = False

    def has_region_filter(self) -> bool:
        return any(v is not None for v in (self.top_min, self.top_max, self.left_min, self.left_max))

    def matches_rect(self, left: int, top: int, right: int, bottom: int) -> bool:
        cx = (left + right) // 2
        cy = (top + bottom) // 2
        if self.top_min is not None and cy < self.top_min:
            return False
        if self.top_max is not None and cy > self.top_max:
            return False
        if self.left_min is not None and cx < self.left_min:
            return False
        if self.left_max is not None and cx > self.left_max:
            return False
        return True

    def to_pywinauto_kwargs(self, *, include_found_index: bool = True) -> dict[str, Any]:
        kwargs: dict[str, Any] = {}
        if self.auto_id:
            kwargs["auto_id"] = self.auto_id
        if self.title:
            kwargs["title"] = self.title
        if self.title_re:
            kwargs["title_re"] = self.title_re
        if self.control_type:
            kwargs["control_type"] = self.control_type
        if self.class_name:
            kwargs["class_name"] = self.class_name
        if include_found_index and self.found_index is not None:
            kwargs["found_index"] = self.found_index
        if not kwargs:
            raise ValueError("ControlSelector must define at least one locator attribute.")
        return kwargs


class WindowSelector(BaseModel):
    title_re: str = ".*Progen.*"


class LoginSelectors(BaseModel):
    title_re: str = ".*Progen.*Login.*"
    username: ControlSelector = Field(default_factory=lambda: ControlSelector(auto_id="txtUsername", control_type="Edit"))
    password: ControlSelector = Field(default_factory=lambda: ControlSelector(auto_id="txtPassword", control_type="Edit"))
    company: ControlSelector | None = None
    branch: ControlSelector | None = None
    login_button: ControlSelector = Field(default_factory=lambda: ControlSelector(auto_id="btnLogin", title="Login", control_type="Button"))


class NavigationSelectors(BaseModel):
    home_indicator: ControlSelector = Field(default_factory=lambda: ControlSelector(auto_id="mnuMain", control_type="MenuBar"))
    open_invoice_shortcut: str = "^p"
    open_invoice_menu: ControlSelector | None = None
    duplicate_search_shortcut: str = "^f"
    duplicate_search_menu: ControlSelector | None = None


class DuplicateSearchSelectors(BaseModel):
    enabled: bool = True
    vendor_filter: ControlSelector | None = None
    invoice_no_filter: ControlSelector = Field(default_factory=lambda: ControlSelector(auto_id="txtSearchInvoiceNo", control_type="Edit"))
    search_button: ControlSelector = Field(default_factory=lambda: ControlSelector(auto_id="btnSearch", title="Search", control_type="Button"))
    result_voucher_field: ControlSelector = Field(default_factory=lambda: ControlSelector(auto_id="lblFoundVoucherNo", control_type="Text"))
    close_button: ControlSelector | None = None


class InvoiceScreenSelectors(BaseModel):
    screen_title_re: str = ".*Purchase.*Invoice.*"
    confirm_after_field_key: str = ""
    bill_from_combo: ControlSelector | None = None
    invoice_type_combo: ControlSelector | None = None
    vendor_field: ControlSelector = Field(default_factory=lambda: ControlSelector(auto_id="txtVendor", control_type="Edit"))
    purchase_account_field: ControlSelector | None = None
    invoice_number_field: ControlSelector = Field(default_factory=lambda: ControlSelector(auto_id="txtInvoiceNo", control_type="Edit"))
    invoice_date_field: ControlSelector = Field(default_factory=lambda: ControlSelector(auto_id="dtpInvoiceDate", control_type="Edit"))
    due_date_field: ControlSelector | None = None
    round_off_field: ControlSelector | None = None
    remarks_field: ControlSelector | None = None
    total_amount_field: ControlSelector | None = None
    gen_entries_button: ControlSelector | None = None
    save_button: ControlSelector = Field(default_factory=lambda: ControlSelector(auto_id="btnSave", title="Save", control_type="Button"))
    cancel_button: ControlSelector | None = None


class PurchaseDetailsSelectors(BaseModel):
    """Controls inside Progen Visual FoxPro 'Purchase Details' subform."""

    open_button: ControlSelector = Field(
        default_factory=lambda: ControlSelector(title="Purchase Details", control_type="Button")
    )
    gs_indicator_field: ControlSelector | None = None
    hsn_sac_field: ControlSelector | None = None
    description_field: ControlSelector = Field(
        default_factory=lambda: ControlSelector(title="Text4", control_type="Edit")
    )
    quantity_field: ControlSelector = Field(
        default_factory=lambda: ControlSelector(title="Text5", control_type="Edit")
    )
    uom_field: ControlSelector | None = None
    rate_field: ControlSelector = Field(
        default_factory=lambda: ControlSelector(title="Text7", control_type="Edit")
    )
    taxable_value_field: ControlSelector | None = None
    igst_rate_field: ControlSelector | None = None
    cgst_rate_field: ControlSelector | None = None
    sgst_rate_field: ControlSelector | None = None
    cess_rate_field: ControlSelector | None = None
    itc_eligibility_field: ControlSelector | None = None
    add_row_button: ControlSelector | None = None
    back_button: ControlSelector = Field(
        default_factory=lambda: ControlSelector(title="Back", control_type="Button")
    )


class LineGridSelectors(BaseModel):
    entry_mode: str = "tab_grid"
    grid_container: ControlSelector = Field(default_factory=lambda: ControlSelector(auto_id="dgvLineItems", control_type="Table"))
    add_row_button: ControlSelector | None = None
    row_next_key: str = "{ENTER}"
    cell_next_key: str = "{TAB}"
    columns_order: list[str] = Field(
        default_factory=lambda: ["item_code", "description", "quantity", "unit_price", "tax_rate", "line_total"]
    )


class AttachmentSelectors(BaseModel):
    attach_button: ControlSelector = Field(default_factory=lambda: ControlSelector(auto_id="btnAttachPdf", title="Attach", control_type="Button"))
    add_file_button: ControlSelector | None = None
    save_close_button: ControlSelector | None = None
    dialog_title_re: str = ".*Open.*"
    attached_filename_indicator: ControlSelector | None = None


class ConfirmationSelectors(BaseModel):
    popup_confirm_buttons: list[str] = Field(default_factory=lambda: ["Ok", "OK", "Yes", "Proceed"])
    blocking_dialog_titles: list[str] = Field(
        default_factory=lambda: ["Validation Message", "Application Message"]
    )
    voucher_number_field: ControlSelector = Field(default_factory=lambda: ControlSelector(auto_id="lblVoucherNo", control_type="Text"))
    voucher_regex: str = r"(?:Voucher\s*(?:No|Number|#)?\s*[:\-]?\s*)([A-Z0-9\-/]+)"
    popup_ok_button: ControlSelector | None = None


class ProgenSelectors(BaseModel):
    """Complete selector mapping for Progen Desktop ERP."""

    configured: bool = False
    backend: str = "uia"
    main_window: WindowSelector = Field(default_factory=WindowSelector)
    login_window: LoginSelectors = Field(default_factory=LoginSelectors)
    navigation: NavigationSelectors = Field(default_factory=NavigationSelectors)
    duplicate_search: DuplicateSearchSelectors = Field(default_factory=DuplicateSearchSelectors)
    invoice_screen: InvoiceScreenSelectors = Field(default_factory=InvoiceScreenSelectors)
    purchase_details: PurchaseDetailsSelectors | None = None
    line_grid: LineGridSelectors = Field(default_factory=LineGridSelectors)
    attachment: AttachmentSelectors = Field(default_factory=AttachmentSelectors)
    confirmation: ConfirmationSelectors = Field(default_factory=ConfirmationSelectors)

    @classmethod
    def load(cls, path: Path) -> "ProgenSelectors":
        if not path.exists():
            return cls(configured=False)
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls.model_validate(raw)

    def ensure_configured_for_live(self, selectors_path: Path) -> None:
        if not self.configured:
            raise SelectorNotConfiguredError(
                f"Progen live selectors are not configured yet ({selectors_path}). "
                "Run `python tools/inspect_progen.py --title Progen --backend both` against Progen Desktop, "
                "copy config/progen_selectors.example.json to config/progen_selectors.json, "
                "populate the real AutomationIds/titles, and set \"configured\": true."
            )
