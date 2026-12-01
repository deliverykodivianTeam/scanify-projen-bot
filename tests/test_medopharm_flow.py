"""Sprint 1 tests for Medopharm Visual FoxPro Purchase/Expense Voucher (Direct) flow."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from src.config import BotConfig
from src.models import InvoicePayload, format_progen_date
from src.progen import (
    DryRunUiBackend,
    DuplicateGuard,
    ProgenInvoicePoster,
    ProgenSelectors,
    ProgenSessionManager,
)

ROOT_DIR = Path(__file__).resolve().parent.parent


class TestMedopharmFoxProFlow(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_root = Path(tempfile.mkdtemp(prefix="medopharm_test_"))
        self.sample_pdf = self.temp_root / "sample_invoice.pdf"
        shutil.copy2(ROOT_DIR / "samples" / "sample_invoice.pdf", self.sample_pdf)

        self.config = BotConfig(
            base_dir=self.temp_root,
            provider="local",
            mode="dry_run",
            progen_username="erp_user",
            progen_password="erp_password",
            default_purchase_account="PURCHASE-01",
            default_gs_indicator="G",
            default_itc_eligibility="IS",
            error_screenshot_dir=self.temp_root / "errors",
        )
        self.selectors = ProgenSelectors.load(ROOT_DIR / "config" / "progen_medopharm_draft.json")

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_root, ignore_errors=True)

    def _build_poster(self, ui: DryRunUiBackend) -> ProgenInvoicePoster:
        session = ProgenSessionManager(self.config, self.selectors, ui)
        dup_guard = DuplicateGuard(self.config, self.selectors, ui)
        return ProgenInvoicePoster(self.config, self.selectors, ui, session, dup_guard)

    def test_format_progen_date_normalizes_iso_and_hyphen_formats(self) -> None:
        self.assertEqual(format_progen_date("2026-11-28"), "28/11/2026")
        self.assertEqual(format_progen_date("28-11-2026"), "28/11/2026")
        self.assertEqual(format_progen_date("28/11/2026"), "28/11/2026")
        self.assertEqual(format_progen_date(""), "")

    def test_medopharm_intrastate_purchase_details_and_attachment_flow(self) -> None:
        raw = json.loads((ROOT_DIR / "samples" / "sample_invoice.json").read_text(encoding="utf-8"))
        payload = InvoicePayload.from_scanify_extraction(
            raw,
            job_id="medo-job-1",
            org_id="1",
            document_id="1001",
            pdf_path=str(self.sample_pdf),
            progen_vendor_code="100001-MED",
        )

        ui = DryRunUiBackend(simulated_voucher="PRD-2627-0042")
        poster = self._build_poster(ui)
        result = poster.post_invoice(payload, self.sample_pdf)

        self.assertEqual(result.status, "POSTED")
        self.assertEqual(result.voucher_number, "PRD-2627-0042")
        # Header populated in DD/MM/YYYY with {TAB} commit
        self.assertEqual(ui.field_values["Text6@245"], "100001-MED")
        self.assertEqual(ui.field_values["Text23@545"], "PURCHASE-01")
        self.assertEqual(ui.field_values["Text26@280"], "INV-2026-0891")
        self.assertEqual(ui.field_values["Text27@280"], "28/11/2026")
        # Purchase Details subform opened, 2 lines added via Add, CGST+SGST split 9%/9%, Back clicked
        self.assertIn("click:New", ui.actions)
        self.assertIn("click:Purchase Details", ui.actions)
        self.assertIn("click:Add", ui.actions)
        self.assertIn("click:Back", ui.actions)
        self.assertIn("click:Gen. Entries", ui.actions)
        self.assertIn("click:Attachments", ui.actions)
        self.assertIn("click:Save", ui.actions)
        self.assertEqual(ui.field_values["PD:Text4@540"], "9.00")
        self.assertEqual(ui.field_values["PD:Text6@575"], "9.00")
        self.assertEqual(ui.field_values["PD:Text10@710"], "IS")
        self.assertNotIn("PD:Text2@505", ui.field_values)

    def test_medopharm_interstate_sets_igst_rate(self) -> None:
        interstate_raw = {
            "invoice_number": "IGST-2026-10",
            "invoice_date": "2026-11-30",
            "tax_type": "INTERSTATE TAX",
            "vendor_name": "1MG TECHNOLOGIES PVT LTD",
            "igst_amount": 180.0,
            "total_amount": 1180.0,
            "line_items": [
                {
                    "description": "Cloud Diagnostics License",
                    "hsn_sac": "998314",
                    "quantity": 1,
                    "unit": "Nos",
                    "unit_price": 1000.0,
                    "igst_rate": 18,
                    "igst_amount": 180.0,
                    "line_total": 1000.0,
                }
            ],
        }
        payload = InvoicePayload.from_scanify_extraction(
            interstate_raw,
            job_id="medo-job-2",
            org_id="1",
            document_id="1002",
            pdf_path=str(self.sample_pdf),
        )
        self.assertEqual(payload.line_items[0].gs_indicator, "S")

        ui = DryRunUiBackend(simulated_voucher="PRD-2627-0043")
        result = self._build_poster(ui).post_invoice(payload, self.sample_pdf)

        self.assertEqual(result.status, "POSTED")
        self.assertEqual(ui.field_values["PD:Text2@510"], "S")
        self.assertEqual(ui.field_values["PD:Text2@505"], "18.00")
        self.assertNotIn("PD:Text4@540", ui.field_values)

    def test_blocking_validation_dialog_aborts_cleanly_with_screenshot(self) -> None:
        raw = json.loads((ROOT_DIR / "samples" / "sample_invoice.json").read_text(encoding="utf-8"))
        payload = InvoicePayload.from_scanify_extraction(
            raw,
            job_id="medo-job-err",
            org_id="1",
            document_id="1003",
            pdf_path=str(self.sample_pdf),
        )

        ui = DryRunUiBackend(
            blocking_dialog_at_step=("ATTACH_PDF", "Validation Message: Party's Sub-Ledger Code must be specified.")
        )
        result = self._build_poster(ui).post_invoice(payload, self.sample_pdf)

        self.assertEqual(result.status, "FAILED")
        self.assertEqual(result.failed_step, "ATTACH_PDF")
        self.assertIn("Party's Sub-Ledger Code must be specified.", result.error_message)
        self.assertTrue(Path(result.screenshot_path).exists())
        self.assertIn("click: Clear", ui.actions)


if __name__ == "__main__":
    unittest.main()
