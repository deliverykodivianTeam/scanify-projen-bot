"""Pydantic models for Scenario 2 direct invoice posting."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


def format_progen_date(value: str) -> str:
    """Convert ISO or hyphenated date strings into Progen's DD/MM/YYYY format."""
    cleaned = (value or "").strip()
    if not cleaned:
        return ""
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(cleaned[:10], fmt).strftime("%d/%m/%Y")
        except ValueError:
            continue
    return cleaned


def parse_decimal(value: Any, default: str = "0") -> Decimal:
    """Safely parse numeric strings with currency symbols or thousands commas."""
    if value is None or value == "":
        return Decimal(default)
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    cleaned = re.sub(r"[^0-9.\-]", "", str(value).strip())
    if not cleaned or cleaned in {"-", ".", "-."}:
        return Decimal(default)
    return Decimal(cleaned)


def _first_present(mapping: dict[str, Any], *keys: str, default: Any = "") -> Any:
    for key in keys:
        if "." in key:
            curr: Any = mapping
            found = True
            for part in key.split("."):
                if isinstance(curr, dict) and part in curr:
                    curr = curr[part]
                else:
                    found = False
                    break
            if found and curr not in (None, ""):
                return curr
        elif key in mapping and mapping[key] not in (None, ""):
            return mapping[key]
    return default


def unwrap_scanify_extraction(raw: Any) -> dict[str, Any]:
    """Unwrap nested Scanify extraction formats into a flat-ish invoice dictionary."""
    obj = raw
    if isinstance(obj, str):
        text = obj.strip()
        if "```json" in text:
            text = text.replace("```json", "").replace("```", "").strip()
        elif "```" in text:
            text = text.replace("```", "").strip()
        obj = json.loads(text)

    if isinstance(obj, dict) and isinstance(obj.get("text"), str):
        obj = unwrap_scanify_extraction(obj["text"])

    if isinstance(obj, dict) and isinstance(obj.get("scanify_document"), dict):
        sd = obj["scanify_document"]
        if sd.get("extracted_json"):
            obj = unwrap_scanify_extraction(sd["extracted_json"])
        else:
            obj = sd

    if isinstance(obj, dict) and isinstance(obj.get("documents"), list) and obj["documents"]:
        obj = obj["documents"][0]
    elif isinstance(obj, list) and obj:
        obj = obj[0]

    return obj if isinstance(obj, dict) else {}


class VendorInfo(BaseModel):
    name: str
    gstin: str = ""
    address: str = ""
    progen_vendor_code: str = ""

    @field_validator("name")
    @classmethod
    def _validate_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Vendor name is mandatory for Progen Scenario 2 posting.")
        return cleaned


class LineItem(BaseModel):
    line_num: int = 1
    item_code: str = ""
    gs_indicator: str = "G"
    description: str
    hsn_sac: str = ""
    quantity: Decimal = Decimal("1")
    unit: str = ""
    unit_price: Decimal = Decimal("0")
    tax_rate: Decimal = Decimal("0")
    cgst_rate: Decimal = Decimal("0")
    sgst_rate: Decimal = Decimal("0")
    igst_rate: Decimal = Decimal("0")
    cgst_amount: Decimal = Decimal("0")
    sgst_amount: Decimal = Decimal("0")
    igst_amount: Decimal = Decimal("0")
    line_total: Decimal = Decimal("0")
    itc_eligibility: str = ""

    @field_validator("description")
    @classmethod
    def _validate_description(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Line item description cannot be empty.")
        return cleaned


class InvoicePayload(BaseModel):
    """Normalized Scenario 2 invoice payload consumed by the Progen posting bot."""

    job_id: str
    org_id: str
    document_id: str
    invoice_number: str
    invoice_date: str
    due_date: str = ""
    tax_type: str = ""
    currency: str = "INR"
    subtotal: Decimal = Decimal("0")
    discount_amount: Decimal = Decimal("0")
    freight_amount: Decimal = Decimal("0")
    cgst_amount: Decimal = Decimal("0")
    sgst_amount: Decimal = Decimal("0")
    igst_amount: Decimal = Decimal("0")
    tax_amount: Decimal = Decimal("0")
    round_off: Decimal = Decimal("0")
    total_amount: Decimal
    remarks: str = ""
    progen_bill_from: str = "Vendor"
    progen_invoice_type: str = "Tax Invoice"
    progen_purchase_account: str = ""
    vendor: VendorInfo
    line_items: list[LineItem] = Field(min_length=1)
    pdf_path: str = ""

    @field_validator("invoice_number", "invoice_date")
    @classmethod
    def _require_non_empty(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Invoice number and invoice date are required.")
        return cleaned

    @classmethod
    def from_scanify_extraction(
        cls,
        raw_extraction: Any,
        *,
        job_id: str,
        org_id: str,
        document_id: str,
        pdf_path: str = "",
        progen_vendor_code: str = "",
    ) -> "InvoicePayload":
        """Normalize raw Scanify extraction JSON into a strict Scenario 2 payload."""
        data = unwrap_scanify_extraction(raw_extraction)

        vendor = VendorInfo(
            name=str(_first_present(data, "vendor_name", "vendorDetails.name", "supplier_name", "vendor.name")),
            gstin=str(_first_present(data, "vendor_gstin", "vendorDetails.taxId", "supplier_gstin", "gstin")),
            address=str(_first_present(data, "vendor_address", "vendorDetails.address", "supplier_address")),
            progen_vendor_code=progen_vendor_code or str(_first_present(data, "progen_vendor_code", "vendor_code")),
        )

        raw_lines = _first_present(data, "line_items", "lineItems", "items", default=[])
        if not isinstance(raw_lines, list) or not raw_lines:
            raise ValueError("Scenario 2 invoice requires at least one line item.")

        line_items: list[LineItem] = []
        for idx, raw_line in enumerate(raw_lines, start=1):
            if not isinstance(raw_line, dict):
                continue
            qty = parse_decimal(_first_present(raw_line, "quantity", "invoiceQuantity", "qty", default="1"), "1")
            unit_price = parse_decimal(_first_present(raw_line, "unit_price", "unitPrice", "price", "rate"), "0")
            line_total = parse_decimal(
                _first_present(raw_line, "line_total", "lineTotal", "amount", "total", "total_amount"),
                str(qty * unit_price),
            )
            cgst = parse_decimal(_first_present(raw_line, "cgst_amount", "cgstAmount"), "0")
            sgst = parse_decimal(_first_present(raw_line, "sgst_amount", "sgstAmount"), "0")
            igst = parse_decimal(_first_present(raw_line, "igst_amount", "igstAmount"), "0")

            sgst_rate = parse_decimal(_first_present(raw_line, "sgst_rate", "sgstRate"), "0")
            cgst_rate = parse_decimal(_first_present(raw_line, "cgst_rate", "cgstRate"), "0")
            igst_rate = parse_decimal(_first_present(raw_line, "igst_rate", "igstRate"), "0")
            tax_rate = parse_decimal(_first_present(raw_line, "tax_rate", "tax_percentage", "gst_rate"), "0")
            if tax_rate == 0:
                tax_rate = igst_rate if igst_rate > 0 else (cgst_rate + sgst_rate)

            desc = str(
                _first_present(
                    raw_line,
                    "description",
                    "product_name",
                    "item_description",
                    "product",
                    "item",
                    "item_code",
                )
            )
            hsn_sac = str(_first_present(raw_line, "hsn_sac", "hsn", "sac", "hsnCode"))
            gs_ind = str(_first_present(raw_line, "gs_indicator", "gs_ind", default="")).strip().upper()
            if not gs_ind:
                gs_ind = "S" if hsn_sac.startswith("99") else "G"

            line_items.append(
                LineItem(
                    line_num=idx,
                    item_code=str(_first_present(raw_line, "item_code", "itemCode", "productCode", "code")),
                    gs_indicator=gs_ind,
                    description=desc,
                    hsn_sac=hsn_sac,
                    quantity=qty,
                    unit=str(_first_present(raw_line, "unit", "uom")),
                    unit_price=unit_price,
                    tax_rate=tax_rate,
                    cgst_rate=cgst_rate,
                    sgst_rate=sgst_rate,
                    igst_rate=igst_rate,
                    cgst_amount=cgst,
                    sgst_amount=sgst,
                    igst_amount=igst,
                    line_total=line_total,
                    itc_eligibility=str(_first_present(raw_line, "itc_eligibility", default="")),
                )
            )

        cgst_total = parse_decimal(_first_present(data, "cgst_amount", "cgstAmount"), "0")
        sgst_total = parse_decimal(_first_present(data, "sgst_amount", "sgstAmount"), "0")
        igst_total = parse_decimal(_first_present(data, "igst_amount", "igstAmount"), "0")
        tax_amount = parse_decimal(
            _first_present(data, "tax_amount", "total_tax", "totalTax"),
            str(cgst_total + sgst_total + igst_total),
        )

        return cls(
            job_id=job_id,
            org_id=org_id,
            document_id=document_id,
            invoice_number=str(
                _first_present(data, "invoice_number", "invoiceNo", "invoice_no", "bill_no", "inv_num")
            ),
            invoice_date=str(_first_present(data, "invoice_date", "invoiceDate", "bill_date")),
            due_date=str(_first_present(data, "due_date", "dueDate")),
            tax_type=str(_first_present(data, "tax_type", "taxType")),
            currency=str(_first_present(data, "currency", default="INR")),
            subtotal=parse_decimal(_first_present(data, "subtotal", "sub_total", "subTotal"), "0"),
            discount_amount=parse_decimal(_first_present(data, "discount_amount", "discountAmount", "discount"), "0"),
            freight_amount=parse_decimal(_first_present(data, "freight_amount", "freightAmount", "freight"), "0"),
            cgst_amount=cgst_total,
            sgst_amount=sgst_total,
            igst_amount=igst_total,
            tax_amount=tax_amount,
            round_off=parse_decimal(_first_present(data, "round_off", "roundOff"), "0"),
            total_amount=parse_decimal(
                _first_present(data, "total_amount", "totalAmount", "grand_total", "net_amount", "total")
            ),
            remarks=str(_first_present(data, "remarks")),
            vendor=vendor,
            line_items=line_items,
            pdf_path=pdf_path,
        )


class QueuedJob(BaseModel):
    """Represents a single claimed posting job along with local workspace metadata."""

    job_id: str
    payload: InvoicePayload
    source_ref: str = ""


class PostingResult(BaseModel):
    """Final outcome reported back to the JobProvider after posting attempt."""

    job_id: str
    document_id: str
    status: Literal["POSTED", "ALREADY_POSTED", "FAILED"]
    voucher_number: str = ""
    failed_step: str = ""
    error_message: str = ""
    screenshot_path: str = ""
    started_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    finished_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
