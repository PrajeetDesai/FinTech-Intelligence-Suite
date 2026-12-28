"""Application settings, read once from the environment (and an optional .env file)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_NAME = "FinTech Intelligence Suite"
MODULE_TITLES = {"upi": "UPI Transaction Intelligence", "aml": "AML Graph Intelligence", "recon": "Automated Financial Reconciliation"}
APP_VERSION = "1.0.0"
ALL_MODULES = ("upi", "aml", "recon")


def _read_env_file(path: Path) -> dict[str, str]:
    """Parse KEY=VALUE lines. Real environment variables take precedence over these."""
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():  # Notepad may add a byte order mark
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip("'\"")
    return values


@dataclass(frozen=True)
class Settings:
    storage_dir: Path
    database_url: str
    modules: tuple[str, ...]
    seed_demo: bool
    host: str
    port: int
    max_upload_bytes: int
    max_rows: int
    model_threads: int

    @property
    def upload_dir(self) -> Path:
        return self.storage_dir / "uploads"

    @property
    def model_dir(self) -> Path:
        return self.storage_dir / "models"

    @property
    def report_dir(self) -> Path:
        return self.storage_dir / "reports"

    @property
    def frontend_dir(self) -> Path:
        return ROOT / "frontend"

    @property
    def sample_dir(self) -> Path:
        return ROOT / "datasets" / "samples"

    def ensure_directories(self) -> None:
        for folder in (self.storage_dir, self.upload_dir, self.model_dir, self.report_dir):
            folder.mkdir(parents=True, exist_ok=True)


def _parse_modules(raw: str) -> tuple[str, ...]:
    wanted = [part.strip().lower() for part in raw.split(",") if part.strip()]
    unknown = [name for name in wanted if name not in ALL_MODULES]
    if unknown:
        raise ValueError(
            f"Unknown module(s) in FIS_MODULES: {', '.join(unknown)}. "
            f"Choose from: {', '.join(ALL_MODULES)}."
        )
    return tuple(name for name in ALL_MODULES if name in wanted) or ALL_MODULES


def _with_driver(url: str) -> str:
    """Hosting services often write postgres://, which SQLAlchemy does not know."""
    for start in ("postgres://", "postgresql://"):
        if url.startswith(start):
            return "postgresql+psycopg://" + url[len(start):]
    return url


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    env = {**_read_env_file(ROOT / ".env"), **os.environ}
    storage = (ROOT / (env.get("FIS_STORAGE_DIR") or "storage")).resolve()  # a full path replaces ROOT
    database_url = env.get("FIS_DATABASE_URL") or f"sqlite:///{(storage / 'fintech_suite.db').as_posix()}"
    return Settings(
        storage_dir=storage,
        database_url=_with_driver(database_url),
        modules=_parse_modules(env.get("FIS_MODULES") or ",".join(ALL_MODULES)),
        seed_demo=(env.get("FIS_SEED_DEMO") or "1").strip().lower() not in {"0", "false", "no", "off"},
        host=env.get("FIS_HOST") or "127.0.0.1",
        port=int(env.get("FIS_PORT") or 8000),
        max_upload_bytes=int(float(env.get("FIS_MAX_UPLOAD_MB") or 25) * 1024 * 1024),
        max_rows=int(env.get("FIS_MAX_ROWS") or 200_000),
        model_threads=max(1, int(env.get("FIS_MODEL_THREADS") or min(2, os.cpu_count() or 1))),
    )
