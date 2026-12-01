"""Unit tests for Scanify extraction normalization and Scenario 2 payload validation."""

from __future__ import annotations

import json
import unittest
from decimal import Decimal
from pathlib import Path

from cryptography.fernet import Fernet

from src.config import BotConfig
from src.models import InvoicePayload
from src.progen import ControlSelector, ProgenSelectors

ROOT_DIR = Path(__file__).resolve().parent.parent


class TestInvoiceModels(unittest.TestCase):
    def test_from_scanify_extraction_sample(self) -> None:
        raw = json.loads((ROOT_DIR / "samples" / "sample_invoice.json").read_text(encoding="utf-8"))
        payload = InvoicePayload.from_scanify_extraction(
            raw,
            job_id=raw["job_id"],
            org_id=raw["org_id"],
            document_id=raw["document_id"],
            pdf_path=raw["pdf_path"],
            progen_vendor_code="V-APEX-01",
        )

        self.assertEqual(payload.invoice_number, "INV-2026-0891")
        self.assertEqual(payload.vendor.name, "Apex Office Supplies Pvt Ltd")
        self.assertEqual(payload.vendor.gstin, "29AABCA1234E1Z5")
        self.assertEqual(payload.vendor.progen_vendor_code, "V-APEX-01")
        self.assertEqual(payload.subtotal, Decimal("10000.00"))
        self.assertEqual(payload.tax_amount, Decimal("1800.00"))
        self.assertEqual(payload.total_amount, Decimal("11800.00"))
        self.assertEqual(len(payload.line_items), 2)
        self.assertEqual(payload.line_items[0].tax_rate, Decimal("18"))
        self.assertEqual(payload.line_items[0].unit_price, Decimal("3500.00"))

    def test_unwraps_markdown_json_text_wrapper(self) -> None:
        wrapped = {
            "text": '```json\n{"invoice_number": "INV-42", "invoice_date": "2026-11-30", "vendor_name": "Test Vendor", "total_amount": "500.00", "line_items": [{"description": "Consultancy", "quantity": 1, "unit_price": 500, "line_total": 500}]}\n```'
        }
        payload = InvoicePayload.from_scanify_extraction(
            wrapped,
            job_id="job-42",
            org_id="1",
            document_id="42",
        )
        self.assertEqual(payload.invoice_number, "INV-42")
        self.assertEqual(payload.total_amount, Decimal("500.00"))

    def test_missing_line_items_raises_validation_error(self) -> None:
        bad = {
            "invoice_number": "INV-99",
            "invoice_date": "2026-11-30",
            "vendor_name": "Test Vendor",
            "total_amount": "100.00",
            "line_items": [],
        }
        with self.assertRaises(ValueError):
            InvoicePayload.from_scanify_extraction(
                bad,
                job_id="job-99",
                org_id="1",
                document_id="99",
            )

    def test_bot_config_decrypts_fernet_secrets(self) -> None:
        key = Fernet.generate_key().decode("utf-8")
        enc_pw = Fernet(key.encode("utf-8")).encrypt(b"progen-secret-123").decode("utf-8")

        import os
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                f"BOT_FERNET_KEY={key}\nPROGEN_PASSWORD_ENC={enc_pw}\nPROGEN_USERNAME=erp_bot\n",
                encoding="utf-8",
            )
            old_env = {k: os.environ.pop(k, None) for k in ("BOT_FERNET_KEY", "PROGEN_PASSWORD_ENC", "PROGEN_PASSWORD", "PROGEN_USERNAME")}
            try:
                cfg = BotConfig.from_env(env_path=env_file, base_dir=Path(tmp))
                self.assertEqual(cfg.progen_username, "erp_bot")
                self.assertEqual(cfg.progen_password, "progen-secret-123")
            finally:
                for k, v in old_env.items():
                    if v is not None:
                        os.environ[k] = v
                    else:
                        os.environ.pop(k, None)

    def test_control_selector_region_matching_and_medopharm_draft_loads(self) -> None:
        sel = ControlSelector(
            title="Text26",
            control_type="Edit",
            top_min=280,
            top_max=340,
            left_min=1100,
            left_max=1450,
        )
        self.assertTrue(sel.has_region_filter())
        self.assertTrue(sel.matches_rect(1118, 305, 1432, 331))
        self.assertFalse(sel.matches_rect(87, 222, 230, 248))

        draft_path = ROOT_DIR / "config" / "progen_medopharm_draft.json"
        loaded = ProgenSelectors.load(draft_path)
        self.assertFalse(loaded.configured)
        self.assertEqual(loaded.invoice_screen.invoice_number_field.title, "Text26")


if __name__ == "__main__":
    unittest.main()
