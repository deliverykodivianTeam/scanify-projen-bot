"""Dry-run end-to-end tests for LocalFileJobProvider, BotRunner, DuplicateGuard, and ScanifyApiJobProvider."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

import httpx

from src.config import BotConfig
from src.progen import (
    DryRunUiBackend,
    DuplicateGuard,
    ProgenInvoicePoster,
    ProgenSelectors,
    ProgenSessionManager,
    SelectorNotConfiguredError,
)
from src.providers import LocalFileJobProvider, ScanifyApiJobProvider
from src.runner import BotRunner

ROOT_DIR = Path(__file__).resolve().parent.parent


class TestDesktopBotDryRun(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_root = Path(tempfile.mkdtemp(prefix="progen_bot_test_"))
        self.inbox = self.temp_root / "inbox"
        self.archive = self.temp_root / "archive"
        self.temp_pdfs = self.temp_root / "temp_pdfs"
        self.errors = self.temp_root / "errors"
        self.inbox.mkdir(parents=True, exist_ok=True)

        # Copy sample PDF & JSON into isolated temp workspace
        self.sample_pdf = self.temp_root / "sample_invoice.pdf"
        shutil.copy2(ROOT_DIR / "samples" / "sample_invoice.pdf", self.sample_pdf)

        sample_json = json.loads((ROOT_DIR / "samples" / "sample_invoice.json").read_text(encoding="utf-8"))
        sample_json["pdf_path"] = str(self.sample_pdf)
        (self.inbox / "sample_invoice.json").write_text(json.dumps(sample_json), encoding="utf-8")

        self.config = BotConfig(
            base_dir=self.temp_root,
            provider="local",
            mode="dry_run",
            progen_username="bot_user",
            progen_password="bot_password",
            local_inbox_dir=self.inbox,
            local_archive_dir=self.archive,
            temp_pdf_dir=self.temp_pdfs,
            error_screenshot_dir=self.errors,
            lock_file_path=self.temp_root / "bot.lock",
        )
        self.selectors = ProgenSelectors()

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_root, ignore_errors=True)

    def _make_runner(self, ui: DryRunUiBackend) -> BotRunner:
        provider = LocalFileJobProvider(self.inbox, self.archive)
        session = ProgenSessionManager(self.config, self.selectors, ui)
        dup_guard = DuplicateGuard(self.config, self.selectors, ui)
        poster = ProgenInvoicePoster(self.config, self.selectors, ui, session, dup_guard)
        return BotRunner(self.config, provider, poster)

    def test_happy_path_posts_invoice_attaches_pdf_and_returns_voucher(self) -> None:
        ui = DryRunUiBackend(simulated_voucher="PV-2026-7788")
        runner = self._make_runner(ui)

        results = runner.run_loop(once=True)
        self.assertEqual(len(results), 1)
        res = results[0]
        self.assertEqual(res.status, "POSTED")
        self.assertEqual(res.voucher_number, "PV-2026-7788")
        self.assertEqual(len(ui.attached_files), 1)
        self.assertTrue((self.archive / "posted" / "sample-job-1001.result.json").exists())
        self.assertFalse((self.inbox / "sample_invoice.json").exists())
        # Temp PDF must be cleaned up after completion
        self.assertEqual(list(self.temp_pdfs.glob("*.pdf")), [])

    def test_duplicate_guard_skips_recreation_and_returns_existing_voucher(self) -> None:
        ui = DryRunUiBackend(
            existing_vouchers={("APEX OFFICE SUPPLIES PVT LTD", "INV-2026-0891"): "PV-EXISTING-99"}
        )
        runner = self._make_runner(ui)

        results = runner.run_loop(once=True)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].status, "ALREADY_POSTED")
        self.assertEqual(results[0].voucher_number, "PV-EXISTING-99")
        self.assertNotIn("click:btnSave", ui.actions)
        self.assertEqual(ui.attached_files, [])

    def test_failure_captures_screenshot_records_step_and_cleans_temp_pdf(self) -> None:
        ui = DryRunUiBackend(fail_at_step="ATTACH_PDF")
        runner = self._make_runner(ui)

        results = runner.run_loop(once=True)
        self.assertEqual(len(results), 1)
        res = results[0]
        self.assertEqual(res.status, "FAILED")
        self.assertEqual(res.failed_step, "ATTACH_PDF")
        self.assertTrue(Path(res.screenshot_path).exists())
        self.assertTrue((self.archive / "failed" / "sample-job-1001.result.json").exists())
        self.assertEqual(list(self.temp_pdfs.glob("*.pdf")), [])

    def test_live_mode_blocks_when_selectors_unconfigured(self) -> None:
        selectors = ProgenSelectors(configured=False)
        with self.assertRaises(SelectorNotConfiguredError):
            selectors.ensure_configured_for_live(Path("config/progen_selectors.json"))

    def test_scanify_api_provider_round_trip(self) -> None:
        pdf_bytes = self.sample_pdf.read_bytes()
        recorded_complete: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/progen/bot/claim-next":
                return httpx.Response(
                    200,
                    json={
                        "job_id": "api-job-55",
                        "org_id": "org-1",
                        "document_id": "55",
                        "progen_vendor_code": "V-101",
                        "pdf_download_url": "/progen/bot/jobs/api-job-55/pdf",
                        "payload": json.loads((ROOT_DIR / "samples" / "sample_invoice.json").read_text(encoding="utf-8"))[
                            "scanify_document"
                        ]["extracted_json"],
                    },
                )
            if request.url.path == "/progen/bot/jobs/api-job-55/pdf":
                return httpx.Response(200, content=pdf_bytes, headers={"Content-Type": "application/pdf"})
            if request.url.path == "/progen/bot/jobs/api-job-55/heartbeat":
                return httpx.Response(200, json={"ok": True})
            if request.url.path == "/progen/bot/jobs/api-job-55/complete":
                recorded_complete.update(json.loads(request.content.decode("utf-8")))
                return httpx.Response(200, json={"ok": True})
            return httpx.Response(404)

        mock_client = httpx.Client(transport=httpx.MockTransport(handler))
        provider = ScanifyApiJobProvider(
            base_url="http://scanify.local",
            bot_token="secret-bot-token",
            org_id="org-1",
            client=mock_client,
        )
        ui = DryRunUiBackend(simulated_voucher="PV-API-5501")
        session = ProgenSessionManager(self.config, self.selectors, ui)
        dup_guard = DuplicateGuard(self.config, self.selectors, ui)
        poster = ProgenInvoicePoster(self.config, self.selectors, ui, session, dup_guard)
        runner = BotRunner(self.config, provider, poster)

        results = runner.run_loop(once=True)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].status, "POSTED")
        self.assertEqual(recorded_complete["voucher_number"], "PV-API-5501")
        self.assertEqual(recorded_complete["document_id"], "55")


if __name__ == "__main__":
    unittest.main()
