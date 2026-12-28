"""Short names for what most API tests do: upload a file, wait for a job, read an answer."""
from __future__ import annotations

import io
import time
from typing import Any

import pandas as pd


def ok(reply, status: int = 200) -> Any:
    assert reply.status_code == status, f"{reply.status_code}: {reply.text[:400]}"
    return reply.json()


def refused(reply, status: int = 400) -> str:
    """The message shown to the user when a request is refused."""
    return ok(reply, status)["error"]


def finish(client, reply, seconds: float = 120) -> dict[str, Any]:
    """Wait for a background job and return the finished job."""
    job = ok(reply, 202)["job_id"]
    limit = time.monotonic() + seconds
    while time.monotonic() < limit:
        state = ok(client.get(f"/api/jobs/{job}"))
        if state["status"] in ("done", "failed"):
            return state
        time.sleep(0.05)
    raise AssertionError(f"Job {job} did not finish in {seconds} seconds")


def result_of(client, reply) -> dict[str, Any]:
    state = finish(client, reply)
    assert state["status"] == "done", state["error"]
    return state["result"]


def as_csv(frame: pd.DataFrame | list[dict]) -> bytes:
    return pd.DataFrame(frame).to_csv(index=False).encode()


def as_excel(**sheets: pd.DataFrame) -> bytes:
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer) as book:
        for name, frame in sheets.items():
            frame.to_excel(book, sheet_name=name, index=False)
    return buffer.getvalue()


def send(client, module: str, name: str, content: bytes | str):
    content = content.encode() if isinstance(content, str) else content
    return client.post(f"/api/{module}/uploads", files={"file": (name, content)}, data={"confirmed": "true"})


def bring_in(client, module: str, name: str, content: bytes | str, **options) -> dict[str, Any]:
    """Upload a file and import it with the suggested mapping."""
    upload = ok(send(client, module, name, content), 201)
    body = {"mapping": upload["mapping"], **options}
    return ok(client.post(f"/api/{module}/uploads/{upload['upload_id']}/import", json=body), 201)
