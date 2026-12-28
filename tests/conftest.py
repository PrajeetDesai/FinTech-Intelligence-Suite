"""Every test process gets its own temporary storage, so tests never touch real data and files can run side by side."""
from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
_storage = tempfile.mkdtemp(prefix="fis-test-")
atexit.register(shutil.rmtree, _storage, ignore_errors=True)
os.environ.update(
    FIS_STORAGE_DIR=_storage, FIS_SEED_DEMO="0", FIS_MODULES="upi,aml,recon", FIS_HOST="127.0.0.1", FIS_MAX_UPLOAD_MB="1",
    # Set FIS_TEST_DATABASE_URL to an empty PostgreSQL database to run the same tests there.
    FIS_DATABASE_URL=os.environ.get("FIS_TEST_DATABASE_URL", ""),
)


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from backend.main import create_app

    with TestClient(create_app(), base_url="http://127.0.0.1") as session:
        yield session
