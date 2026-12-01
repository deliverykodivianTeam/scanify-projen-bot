"""Abstract job provider contract decoupling Progen UI automation from transport."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from ..models import PostingResult, QueuedJob


class JobProvider(ABC):
    """Interface implemented by LocalFileJobProvider (Phase 1) and ScanifyApiJobProvider (Phase 3)."""

    @abstractmethod
    def claim_next(self) -> QueuedJob | None:
        """Return the next pending invoice job, or None if the queue is empty."""

    @abstractmethod
    def prepare_pdf(self, job: QueuedJob, temp_dir: Path) -> Path:
        """Ensure the original invoice PDF exists locally on disk and return its path."""

    def heartbeat(self, job: QueuedJob) -> None:
        """Optional lease extension hook while a long posting job is executing."""
        return None

    @abstractmethod
    def report_result(self, job: QueuedJob, result: PostingResult) -> None:
        """Persist or report final posting status, voucher number, and diagnostics."""
