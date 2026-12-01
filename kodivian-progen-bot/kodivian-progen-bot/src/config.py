"""Configuration loader and Fernet secret decryption for Kodivian Progen Bot."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from dotenv import load_dotenv


def _decrypt_optional_secret(plaintext: str, encrypted: str, fernet_key: str, field_name: str) -> str:
    if encrypted:
        if not fernet_key:
            raise ValueError(f"{field_name}_ENC is set, but BOT_FERNET_KEY is missing.")
        try:
            return Fernet(fernet_key.encode("utf-8")).decrypt(encrypted.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError(f"Failed to decrypt {field_name}_ENC with BOT_FERNET_KEY.") from exc
    return plaintext


@dataclass(frozen=True)
class BotConfig:
    """Runtime settings for the desktop posting bot."""

    base_dir: Path
    provider: str = "local"
    mode: str = "dry_run"

    # Progen Desktop settings
    progen_exe_path: str = r"C:\Program Files (x86)\Progen\Progen.exe"
    progen_window_title: str = "Progen"
    progen_username: str = ""
    progen_password: str = field(default="", repr=False)
    progen_company: str = ""
    progen_branch: str = ""
    default_purchase_account: str = ""
    default_gs_indicator: str = "G"
    default_itc_eligibility: str = ""
    selectors_path: Path = Path("config/progen_selectors.json")

    # Local provider paths
    local_inbox_dir: Path = Path("samples/inbox")
    local_archive_dir: Path = Path("artifacts/archive")

    # Scanify API provider settings
    scanify_api_url: str = "http://localhost:3000"
    scanify_bot_token: str = field(default="", repr=False)
    scanify_org_id: str = ""

    # Operational parameters
    poll_interval_seconds: int = 5
    step_timeout_seconds: int = 15
    save_timeout_seconds: int = 30
    temp_pdf_dir: Path = Path("artifacts/temp_pdfs")
    error_screenshot_dir: Path = Path("artifacts/errors")
    lock_file_path: Path = Path("artifacts/kodivian_progen_bot.lock")
    log_level: str = "INFO"

    def resolve_path(self, path: Path) -> Path:
        return path if path.is_absolute() else (self.base_dir / path).resolve()

    @classmethod
    def from_env(cls, env_path: Path | None = None, base_dir: Path | None = None) -> "BotConfig":
        root = (base_dir or Path(__file__).resolve().parent.parent).resolve()
        target_env = env_path or (root / ".env")
        if target_env.exists():
            load_dotenv(target_env, override=False)

        fernet_key = os.getenv("BOT_FERNET_KEY", "").strip()
        progen_password = _decrypt_optional_secret(
            os.getenv("PROGEN_PASSWORD", ""),
            os.getenv("PROGEN_PASSWORD_ENC", "").strip(),
            fernet_key,
            "PROGEN_PASSWORD",
        )
        scanify_token = _decrypt_optional_secret(
            os.getenv("SCANIFY_BOT_TOKEN", ""),
            os.getenv("SCANIFY_BOT_TOKEN_ENC", "").strip(),
            fernet_key,
            "SCANIFY_BOT_TOKEN",
        )

        return cls(
            base_dir=root,
            provider=os.getenv("BOT_PROVIDER", "local").strip().lower(),
            mode=os.getenv("BOT_MODE", "dry_run").strip().lower(),
            progen_exe_path=os.getenv("PROGEN_EXE_PATH", r"C:\Program Files (x86)\Progen\Progen.exe").strip(),
            progen_window_title=os.getenv("PROGEN_WINDOW_TITLE", "Progen").strip(),
            progen_username=os.getenv("PROGEN_USERNAME", "").strip(),
            progen_password=progen_password,
            progen_company=os.getenv("PROGEN_COMPANY", "").strip(),
            progen_branch=os.getenv("PROGEN_BRANCH", "").strip(),
            default_purchase_account=os.getenv("PROGEN_DEFAULT_PURCHASE_ACCOUNT", "").strip(),
            default_gs_indicator=os.getenv("PROGEN_DEFAULT_GS_IND", "G").strip().upper() or "G",
            default_itc_eligibility=os.getenv("PROGEN_DEFAULT_ITC_ELIGIBILITY", "").strip().upper(),
            selectors_path=Path(os.getenv("PROGEN_SELECTORS_PATH", "config/progen_selectors.json")),
            local_inbox_dir=Path(os.getenv("LOCAL_INBOX_DIR", "samples/inbox")),
            local_archive_dir=Path(os.getenv("LOCAL_ARCHIVE_DIR", "artifacts/archive")),
            scanify_api_url=os.getenv("SCANIFY_API_URL", "http://localhost:3000").rstrip("/"),
            scanify_bot_token=scanify_token,
            scanify_org_id=os.getenv("SCANIFY_ORG_ID", "").strip(),
            poll_interval_seconds=max(1, int(os.getenv("POLL_INTERVAL_SECONDS", "5"))),
            step_timeout_seconds=max(2, int(os.getenv("STEP_TIMEOUT_SECONDS", "15"))),
            save_timeout_seconds=max(5, int(os.getenv("SAVE_TIMEOUT_SECONDS", "30"))),
            temp_pdf_dir=Path(os.getenv("TEMP_PDF_DIR", "artifacts/temp_pdfs")),
            error_screenshot_dir=Path(os.getenv("ERROR_SCREENSHOT_DIR", "artifacts/errors")),
            lock_file_path=Path(os.getenv("BOT_LOCK_FILE", "artifacts/kodivian_progen_bot.lock")),
            log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper(),
        )
