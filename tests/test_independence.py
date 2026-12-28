"""Each project must run without the other two, also as separate programs, and Ctrl+C must end each program quietly."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from contextlib import closing
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MODULES = ("upi", "aml", "recon")
# Folder and file names that belong to one project only.
OWN = {"upi": r"\bupi", "aml": r"\baml|graph_analytics", "recon": r"\brecon"}

_LOAD_ONE = """
import json, os, sys
from backend.main import create_app
app = create_app()
routes = set()
def collect(items):
    for item in items:
        routes.add(getattr(item, "path", ""))
        collect(getattr(item, "routes", None) or [])
collect(app.routes)
print(json.dumps([sorted(name for name in sys.modules if name.startswith(("backend", "datasets"))), sorted(app.openapi()["paths"])]))
"""

# Starts run.py with a keyboard. Each new file, <key>1 and then <key>2, is one long press of Ctrl+C, which a terminal repeats.
_WITH_KEYBOARD = """
import _thread, os, runpy, signal, sys, threading, time
key = sys.argv.pop(1)
def keyboard():
    for number in (1, 2):
        while not os.path.exists(f"{key}{number}"):
            time.sleep(0.05)
        for _ in range(8):
            _thread.interrupt_main()
            time.sleep(0.05)
signal.signal(signal.SIGINT, signal.default_int_handler)
threading.Thread(target=keyboard, daemon=True).start()
sys.argv[0] = "run.py"
runpy.run_path("run.py", run_name="__main__")
"""


def environment(storage: Path, modules: str) -> dict[str, str]:
    return {**os.environ, "FIS_MODULES": modules, "FIS_STORAGE_DIR": str(storage), "FIS_SEED_DEMO": "0", "FIS_DATABASE_URL": "",
            "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}


def test_each_project_loads_none_of_the_others(tmp_path):
    started = {name: subprocess.Popen([sys.executable, "-c", _LOAD_ONE], cwd=ROOT, env=environment(tmp_path / name, name),
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for name in MODULES}
    for name, process in started.items():
        out, errors = process.communicate(timeout=120)
        assert process.returncode == 0, errors
        loaded, paths = json.loads(out.strip().splitlines()[-1])
        for other in set(MODULES) - {name}:
            assert [item for item in loaded if re.search(OWN[other], item.replace("_", " ").replace(".", " "))] == [], f"{name} loads {other}"
            assert not any(path.startswith(f"/api/{other}/") for path in paths)
        assert any(path.startswith(f"/api/{name}/") for path in paths)


def answer(address: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(address, timeout=5) as reply:
            return reply.status, reply.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()


@pytest.fixture
def launch(tmp_path):
    """Start ``run.py`` the way a user does, and stop it afterwards."""
    running = []

    def start(modules: str, port: int, *program: str) -> subprocess.Popen:
        process = subprocess.Popen([sys.executable, "-u", *(program or ["run.py"]), "--no-browser", "--modules", modules, "--port", str(port)],
                                   cwd=ROOT, env=environment(tmp_path / "shared", ""), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True)
        running.append(process)
        return process

    yield start
    for process in running:
        stop(process)


def stop(process: subprocess.Popen) -> None:
    if process.poll() is None:
        if sys.platform == "win32":  # a virtual environment's python.exe starts the real one as a child
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False)
        else:
            process.terminate()
    process.wait(timeout=20)


def address_of(process: subprocess.Popen) -> str:
    for line in process.stdout:
        if found := re.search(r"http://\S+", line):
            return found[0]
    raise AssertionError("The program ended without an address")


def wait_for(address: str) -> None:
    limit = time.monotonic() + 90
    while time.monotonic() < limit:
        try:
            if answer(f"{address}/api/health")[0] == 200:
                return
        except OSError:
            time.sleep(0.3)
    raise AssertionError(f"{address} did not answer")


def test_projects_run_side_by_side_but_never_twice(launch):
    payments, transfers = launch("upi", 8790), launch("aml", 8790)  # the same port on purpose
    first, second = address_of(payments), address_of(transfers)
    assert first != second
    wait_for(first)
    wait_for(second)
    assert answer(f"{first}/api/upi/datasets")[0] == 200 and answer(f"{first}/api/aml/datasets")[0] == 404
    assert answer(f"{second}/api/aml/datasets")[0] == 200 and answer(f"{second}/api/upi/datasets")[0] == 404
    assert [item["id"] for item in json.loads(answer(f"{first}/api/info")[1])["modules"]] == ["upi"]
    again = launch("upi,recon", 8790)
    out, _ = again.communicate(timeout=60)
    assert again.returncode == 0 and f"already running at {first}" in out


def test_a_wrong_project_name_is_explained(tmp_path):
    done = subprocess.run([sys.executable, "run.py", "--no-browser", "--modules", "crypto"], cwd=ROOT, env=environment(tmp_path, ""),
                          capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == 1 and "crypto" in done.stderr and "Traceback" not in done.stderr


@pytest.mark.parametrize("ready", [False, True], ids=["while it loads", "when it is ready"])
def test_ctrl_c_ends_the_suite_without_an_error(launch, tmp_path, ready):
    process = launch("upi", 8800, "-c", _WITH_KEYBOARD, str(tmp_path / "ctrl-c"))
    address = address_of(process)
    if ready:
        wait_for(address)
    (tmp_path / "ctrl-c1").touch()
    out, _ = process.communicate(timeout=60)
    assert " ".join(out.split()) == "Press Ctrl+C to stop. The suite has stopped."
    assert process.returncode == 0


@pytest.mark.parametrize(("presses", "rows", "status"), [(1, 25_000, "done"), (2, 100_000, "running")],
                         ids=["it may end", "a second press cuts it off"])
def test_ctrl_c_while_a_task_is_running(launch, tmp_path, presses, rows, status):
    process = launch("upi", 8810, "-c", _WITH_KEYBOARD, str(tmp_path / "ctrl-c"))
    address = address_of(process)
    wait_for(address)
    order = urllib.request.Request(f"{address}/api/upi/generate", json.dumps({"options": {"rows": rows}}).encode(),
                                   {"Content-Type": "application/json"})
    with urllib.request.urlopen(order, timeout=30) as reply:
        assert reply.status == 202
    while "running" not in answer(f"{address}/api/jobs")[1]:
        time.sleep(0.05)
    (tmp_path / "ctrl-c1").touch()
    assert any("Waiting for a running task: Generating synthetic data" in line for line in process.stdout)
    if presses == 2:
        time.sleep(1.5)  # what comes within the first second still belongs to the first press
        (tmp_path / "ctrl-c2").touch()
    out, _ = process.communicate(timeout=120)
    assert " ".join(out.split()) == "Press Ctrl+C again to stop at once. The suite has stopped."
    assert process.returncode == 0
    with closing(sqlite3.connect(tmp_path / "shared" / "fintech_suite.db")) as db:
        assert db.execute("select status from jobs").fetchall() == [(status,)]
