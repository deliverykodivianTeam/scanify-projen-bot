"""Phase 1 local folder queue provider for testing Progen desktop posting without backend."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from ..models import InvoicePayload, PostingResult, QueuedJob
from .base import JobProvider


class LocalFileJobProvider(JobProvider):
    """Reads `.json` invoice jobs from `inbox_dir` and moves finished jobs to `archive_dir`."""

    def __init__(self, inbox_dir: Path, archive_dir: Path) -> None:
        self.inbox_dir = inbox_dir
        self.archive_dir = archive_dir
        self.inbox_dir.mkdir(parents=True, exist_ok=True)
        (self.archive_dir / "posted").mkdir(parents=True, exist_ok=True)
        (self.archive_dir / "failed").mkdir(parents=True, exist_ok=True)

    def claim_next(self) -> QueuedJob | None:
        json_files = sorted(self.inbox_dir.glob("*.json"))
        if not json_files:
            return None

        job_file = json_files[0]
        raw = json.loads(job_file.read_text(encoding="utf-8"))
        job_id = str(raw.get("job_id") or job_file.stem)
        org_id = str(raw.get("org_id") or "1")
        document_id = str(raw.get("document_id") or job_file.stem)

        pdf_value = str(raw.get("pdf_path") or f"{job_file.stem}.pdf")
        pdf_candidate = Path(pdf_value)
        if not pdf_candidate.is_absolute():
            for base in (job_file.parent, self.inbox_dir.parent, self.inbox_dir.parent.parent):
                candidate = (base / pdf_candidate).resolve()
                if candidate.exists():
                    pdf_candidate = candidate
                    break
            else:
                pdf_candidate = (self.inbox_dir.parent.parent / pdf_candidate).resolve()

        if "vendor" in raw and "line_items" in raw and isinstance(raw.get("vendor"), dict):
            raw["job_id"] = job_id
            raw["org_id"] = org_id
            raw["document_id"] = document_id
            raw["pdf_path"] = str(pdf_candidate)
            payload = InvoicePayload.model_validate(raw)
        else:
            payload = InvoicePayload.from_scanify_extraction(
                raw,
                job_id=job_id,
                org_id=org_id,
                document_id=document_id,
                pdf_path=str(pdf_candidate),
            )

        return QueuedJob(job_id=job_id, payload=payload, source_ref=str(job_file))

    def prepare_pdf(self, job: QueuedJob, temp_dir: Path) -> Path:
        source_pdf = Path(job.payload.pdf_path)
        if not source_pdf.exists():
            raise FileNotFoundError(f"Invoice PDF not found for job [{job.job_id}]: {source_pdf}")

        temp_dir.mkdir(parents=True, exist_ok=True)
        dest = temp_dir / f"{job.job_id}_{source_pdf.name}"
        shutil.copy2(source_pdf, dest)
        return dest

    def report_result(self, job: QueuedJob, result: PostingResult) -> None:
        bucket = "posted" if result.status in {"POSTED", "ALREADY_POSTED"} else "failed"
        target_dir = self.archive_dir / bucket
        target_dir.mkdir(parents=True, exist_ok=True)

        source_file = Path(job.source_ref)
        if source_file.exists():
            shutil.move(str(source_file), str(target_dir / source_file.name))

        result_path = target_dir / f"{job.job_id}.result.json"
        result_path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
