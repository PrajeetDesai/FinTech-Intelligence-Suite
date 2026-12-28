"""Start the suite:  python run.py  [--port 8000] [--modules upi,aml,recon] [--no-browser]"""
from __future__ import annotations

import argparse
import os
import signal
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import BinaryIO, NoReturn

if sys.version_info < (3, 12):
    sys.exit(f"Python 3.12 or newer is needed. This is {sys.version.split()[0]}.")


def reserve_port(host: str, first: int, tries: int = 20) -> socket.socket | None:
    """Take the first free port at once, so two copies starting together never choose the same one."""
    for port in range(first, min(first + tries, 65_536)):
        listener = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET, socket.SOCK_STREAM)
        # Without the exclusive option, Windows can hand out a port that is already in use.
        option = socket.SO_EXCLUSIVEADDRUSE if sys.platform == "win32" else socket.SO_REUSEADDR
        listener.setsockopt(socket.SOL_SOCKET, option, 1)
        try:
            listener.bind((host, port))
            listener.listen()
            return listener
        except OSError:
            listener.close()
    return None


def take_lock(path: Path, url: str) -> BinaryIO | None:
    """Keep two copies from working on the same project data. The system frees the lock when a copy ends."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    file = path.open("r+b")
    try:
        if sys.platform == "win32":
            import msvcrt

            file.seek(1_000_000)  # far past the text, so another copy can still read the address
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        file.close()
        return None
    file.seek(0)
    file.truncate()
    file.write(url.encode())
    file.flush()
    return file


def open_when_ready(url: str) -> None:
    for _ in range(240):
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=2):
                webbrowser.open(url)
                return
        except OSError:
            time.sleep(0.5)


def finish_task() -> None:
    """A task that is still at work, such as training, may end first. Ctrl+C once more cuts it off."""
    from backend.database.session import dispose_engine
    from backend.jobs import runner

    if runner.running:
        print(f"  Waiting for a running task: {runner.running}\n  Press Ctrl+C again to stop at once.", flush=True)
        time.sleep(1)  # a key that is held down repeats, and that is not a second press
        signal.signal(signal.SIGINT, signal.default_int_handler)
        while runner.running:
            time.sleep(0.2)
        dispose_engine()


def end() -> NoReturn:
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    print("  The suite has stopped.", flush=True)
    os._exit(0)  # a task or request that is still at work would keep the program open


def main() -> None:
    parser = argparse.ArgumentParser(description="FinTech Intelligence Suite")
    parser.add_argument("--host", help="address to listen on (default 127.0.0.1, this computer only)")
    parser.add_argument("--port", type=int, help="port (default 8000, or the next free one)")
    parser.add_argument("--modules", help="projects to run, for example: upi or aml,recon")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    options = parser.parse_args()
    for name, value in (("FIS_HOST", options.host), ("FIS_PORT", options.port), ("FIS_MODULES", options.modules)):
        if value is not None:
            os.environ[name] = str(value)

    print("Loading the suite. The first start can take a minute.", flush=True)
    import uvicorn

    from backend.config import get_settings
    from backend.server import Server

    try:
        settings = get_settings()
    except ValueError as error:
        sys.exit(f"Please check the settings: {error}")
    listener = reserve_port(settings.host, settings.port)
    if listener is None:
        sys.exit(f"No free port was found from {settings.port} on. Choose another with --port, and check --host.")
    port = listener.getsockname()[1]
    shown = "127.0.0.1" if settings.host == "0.0.0.0" else settings.host
    url = f"http://{shown}:{port}"
    locks: list[BinaryIO] = []  # held until the program ends
    for name in settings.modules:
        path = settings.storage_dir / f"{name}.lock"
        lock = take_lock(path, url)
        if lock is None:
            running = path.read_text(encoding="utf-8")
            print(f"\n  The suite is already running at {running}\n", flush=True)
            if not options.no_browser:
                webbrowser.open(running)
            return
        locks.append(lock)
    if port != settings.port:
        print(f"Port {settings.port} is in use, so port {port} is used instead.")
    print(f"\n  FinTech Intelligence Suite is starting at {url}\n  Press Ctrl+C to stop.\n", flush=True)
    if not options.no_browser:
        threading.Thread(target=open_when_ready, args=(url,), daemon=True).start()
    config = uvicorn.Config("backend.main:create_app", factory=True, host=settings.host, port=port, log_level="warning",
                            timeout_graceful_shutdown=5)
    config.load()  # not left to the server, so that Ctrl+C also works while the packages load
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # the server listens for Ctrl+C itself, and more presses change nothing
    Server(config).run(sockets=[listener])
    finish_task()
    end()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:  # Ctrl+C while the packages load, or once more while a task ends
        end()
