"""Main CLI runner and polling orchestrator for Kodivian Progen Desktop Bot."""

from __future__ import annotations

import argparse
import logging
import os
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .config import BotConfig
from .models import PostingResult
from .progen import (
    DryRunUiBackend,
    DuplicateGuard,
    ProgenInvoicePoster,
    ProgenSelectors,
    ProgenSessionManager,
    PywinautoBackend,
    UiAutomationBackend,
)
from .providers import JobProvider, LocalFileJobProvider, ScanifyApiJobProvider

logger = logging.getLogger("kodivian_progen_bot")


@contextmanager
def single_instance_lock(lock_path: Path) -> Iterator[None]:
    """Acquire a non-blocking exclusive Windows lock so two bots never share one Progen window."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+", encoding="utf-8")
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        yield
    except OSError as exc:
        raise RuntimeError(f"Another Kodivian Progen Bot instance is already running (lock: {lock_path}).") from exc
    finally:
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        handle.close()


def build_provider(config: BotConfig) -> JobProvider:
    if config.provider == "local":
        return LocalFileJobProvider(
            inbox_dir=config.resolve_path(config.local_inbox_dir),
            archive_dir=config.resolve_path(config.local_archive_dir),
        )
    if config.provider == "scanify":
        if not config.scanify_bot_token:
            raise ValueError("SCANIFY_BOT_TOKEN is required when BOT_PROVIDER=scanify.")
        return ScanifyApiJobProvider(
            base_url=config.scanify_api_url,
            bot_token=config.scanify_bot_token,
            org_id=config.scanify_org_id,
        )
    raise ValueError(f"Unsupported BOT_PROVIDER '{config.provider}'. Use 'local' or 'scanify'.")


def build_ui_backend(config: BotConfig, selectors: ProgenSelectors) -> UiAutomationBackend:
    if config.mode == "dry_run":
        return DryRunUiBackend()
    if config.mode == "live":
        selectors.ensure_configured_for_live(config.resolve_path(config.selectors_path))
        return PywinautoBackend(backend=selectors.backend)
    raise ValueError(f"Unsupported BOT_MODE '{config.mode}'. Use 'dry_run' or 'live'.")


class BotRunner:
    """Claims queued invoice jobs, executes Progen posting, and guarantees temp PDF cleanup."""

    def __init__(
        self,
        config: BotConfig,
        provider: JobProvider,
        poster: ProgenInvoicePoster,
    ) -> None:
        self.config = config
        self.provider = provider
        self.poster = poster

    def run_single_job(self) -> PostingResult | None:
        job = self.provider.claim_next()
        if job is None:
            return None

        temp_pdf: Path | None = None
        try:
            logger.info(
                "Claimed job [%s] for document [%s] (Invoice #%s, Vendor=%s).",
                job.job_id,
                job.payload.document_id,
                job.payload.invoice_number,
                job.payload.vendor.name,
            )
            self.provider.heartbeat(job)
            temp_pdf = self.provider.prepare_pdf(job, self.config.resolve_path(self.config.temp_pdf_dir))
            result = self.poster.post_invoice(job.payload, temp_pdf)
            self.provider.report_result(job, result)
            logger.info(
                "Completed job [%s] -> status=%s voucher=%s failed_step=%s",
                job.job_id,
                result.status,
                result.voucher_number or "-",
                result.failed_step or "-",
            )
            return result
        finally:
            if temp_pdf and temp_pdf.exists():
                try:
                    temp_pdf.unlink()
                except OSError as exc:
                    logger.warning("Could not delete temp PDF [%s]: %s", temp_pdf, exc)

    def run_loop(self, *, once: bool = False, drain: bool = False) -> list[PostingResult]:
        results: list[PostingResult] = []
        with single_instance_lock(self.config.resolve_path(self.config.lock_file_path)):
            while True:
                res = self.run_single_job()
                if res is not None:
                    results.append(res)
                    if once and not drain:
                        break
                    continue

                if once or drain:
                    break
                time.sleep(self.config.poll_interval_seconds)
        return results


def create_runner(config: BotConfig) -> BotRunner:
    selectors = ProgenSelectors.load(config.resolve_path(config.selectors_path))
    ui = build_ui_backend(config, selectors)
    session = ProgenSessionManager(config, selectors, ui)
    duplicate_guard = DuplicateGuard(config, selectors, ui)
    poster = ProgenInvoicePoster(config, selectors, ui, session, duplicate_guard)
    provider = build_provider(config)
    return BotRunner(config, provider, poster)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Kodivian Progen Desktop Posting Bot.")
    parser.add_argument("--provider", choices=["local", "scanify"], help="Override BOT_PROVIDER.")
    parser.add_argument("--mode", choices=["dry_run", "live"], help="Override BOT_MODE.")
    parser.add_argument("--once", action="store_true", help="Process at most one job and exit.")
    parser.add_argument("--drain", action="store_true", help="Process all queued jobs and exit.")
    args = parser.parse_args()

    cfg = BotConfig.from_env()
    updates = {}
    if args.provider:
        updates["provider"] = args.provider
    if args.mode:
        updates["mode"] = args.mode
    if updates:
        cfg = BotConfig(**{**cfg.__dict__, **updates})

    logging.basicConfig(
        level=getattr(logging, cfg.log_level, logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    runner = create_runner(cfg)
    results = runner.run_loop(once=args.once, drain=args.drain)
    logger.info("Bot exited after processing %d job(s).", len(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
