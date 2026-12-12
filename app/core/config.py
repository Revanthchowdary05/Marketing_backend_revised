"""Settings loaded from the environment. A local .env file fills gaps."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return int(raw)


@dataclass(frozen=True)
class Settings:
    database_path: str
    host: str
    port: int
    token_secret: str
    webhook_secret: str
    access_ttl_seconds: int
    refresh_ttl_seconds: int
    log_level: str
    data_dir: str
    login_rate_per_minute: int
    send_batch_size: int
    send_concurrency: int
    email_per_second: float
    sms_per_second: float
    push_per_second: float
    max_send_attempts: int
    stale_lock_seconds: int
    heartbeat_stale_seconds: int
    min_ab_sample: int
    root_dir: str

    @property
    def channel_rates(self) -> dict[str, float]:
        return {
            "email": self.email_per_second,
            "sms": self.sms_per_second,
            "push": self.push_per_second,
        }


def load_settings(root: Path | None = None) -> Settings:
    root_dir = root or Path(__file__).resolve().parents[2]
    load_dotenv(root_dir / ".env")
    data_dir = os.environ.get("DATA_DIR", "var")
    database_path = os.environ.get("DATABASE_PATH", str(Path(data_dir) / "marketing.db"))
    if not os.path.isabs(database_path):
        database_path = str(root_dir / database_path)
    if not os.path.isabs(data_dir):
        data_dir = str(root_dir / data_dir)
    return Settings(
        database_path=database_path,
        host=os.environ.get("HOST", "127.0.0.1"),
        port=_int("PORT", 8000),
        token_secret=os.environ.get("TOKEN_SECRET", "dev-only-change-me"),
        webhook_secret=os.environ.get("WEBHOOK_SECRET", "dev-webhook-secret"),
        access_ttl_seconds=_int("ACCESS_TTL_SECONDS", 900),
        refresh_ttl_seconds=_int("REFRESH_TTL_SECONDS", 60 * 60 * 24 * 7),
        log_level=os.environ.get("LOG_LEVEL", "INFO"),
        data_dir=data_dir,
        login_rate_per_minute=_int("LOGIN_RATE_PER_MINUTE", 10),
        send_batch_size=_int("SEND_BATCH_SIZE", 25),
        send_concurrency=_int("SEND_CONCURRENCY", 8),
        email_per_second=float(os.environ.get("EMAIL_PER_SECOND", "20")),
        sms_per_second=float(os.environ.get("SMS_PER_SECOND", "10")),
        push_per_second=float(os.environ.get("PUSH_PER_SECOND", "30")),
        max_send_attempts=_int("MAX_SEND_ATTEMPTS", 5),
        stale_lock_seconds=_int("STALE_LOCK_SECONDS", 30),
        heartbeat_stale_seconds=_int("HEARTBEAT_STALE_SECONDS", 15),
        min_ab_sample=_int("MIN_AB_SAMPLE", 100),
        root_dir=str(root_dir),
    )
