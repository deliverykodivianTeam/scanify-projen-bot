"""Phase 3 Scanify Core REST API provider for production Progen bot polling."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

import httpx

from ..models import InvoicePayload, PostingResult, QueuedJob
from .base import JobProvider


class ScanifyApiJobProvider(JobProvider):
    """Polls `scanify-core` `/api/progen/bot/*` endpoints and reports voucher numbers."""

    def __init__(
        self,
        base_url: str,
        bot_token: str,
        org_id: str = "",
        timeout_seconds: float = 20.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.bot_token = bot_token
        self.org_id = org_id
        self.client = client or httpx.Client(timeout=timeout_seconds)

    def _headers(self) -> dict[str, str]:
        headers = {"X-Progen-Bot-Token": self.bot_token}
        if self.org_id:
            headers["X-Org-Id"] = self.org_id
        return headers

    def claim_next(self) -> QueuedJob | None:
        resp = self.client.post(f"{self.base_url}/progen/bot/claim-next", headers=self._headers())
        if resp.status_code == 204:
            return None
        resp.raise_for_status()
        body: dict[str, Any] = resp.json()
        job_data = body.get("job") if "job" in body else body
        if not job_data:
            return None

        job_id = str(job_data["job_id"])
        org_id = str(job_data.get("org_id") or self.org_id or "1")
        document_id = str(job_data["document_id"])

        if "payload" in job_data and isinstance(job_data["payload"], dict):
            raw_payload = job_data["payload"]
            if "vendor" in raw_payload and "line_items" in raw_payload and isinstance(raw_payload["vendor"], dict):
                payload = InvoicePayload.model_validate(
                    {
                        **raw_payload,
                        "job_id": job_id,
                        "org_id": org_id,
                        "document_id": document_id,
                    }
                )
            else:
                payload = InvoicePayload.from_scanify_extraction(
                    raw_payload,
                    job_id=job_id,
                    org_id=org_id,
                    document_id=document_id,
                    progen_vendor_code=str(job_data.get("progen_vendor_code") or ""),
                )
        else:
            payload = InvoicePayload.from_scanify_extraction(
                job_data,
                job_id=job_id,
                org_id=org_id,
                document_id=document_id,
                progen_vendor_code=str(job_data.get("progen_vendor_code") or ""),
            )

        return QueuedJob(
            job_id=job_id,
            payload=payload,
            source_ref=str(job_data.get("pdf_download_url") or f"/progen/bot/jobs/{job_id}/pdf"),
        )

    def prepare_pdf(self, job: QueuedJob, temp_dir: Path) -> Path:
        temp_dir.mkdir(parents=True, exist_ok=True)
        pdf_url = job.source_ref
        if not pdf_url.startswith("http"):
            pdf_url = f"{self.base_url}{pdf_url}"

        resp = self.client.get(pdf_url, headers=self._headers())
        resp.raise_for_status()

        dest = temp_dir / f"{job.job_id}_invoice.pdf"
        dest.write_bytes(resp.content)
        return dest

    def heartbeat(self, job: QueuedJob) -> None:
        resp = self.client.post(
            f"{self.base_url}/progen/bot/jobs/{job.job_id}/heartbeat",
            headers=self._headers(),
        )
        resp.raise_for_status()

    def report_result(self, job: QueuedJob, result: PostingResult) -> None:
        body = result.model_dump()
        if result.screenshot_path and Path(result.screenshot_path).exists():
            raw_bytes = Path(result.screenshot_path).read_bytes()
            body["screenshot_base64"] = base64.b64encode(raw_bytes).decode("ascii")

        resp = self.client.post(
            f"{self.base_url}/progen/bot/jobs/{job.job_id}/complete",
            headers=self._headers(),
            json=body,
        )
        resp.raise_for_status()
