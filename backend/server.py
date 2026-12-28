"""The web server. It differs from Uvicorn's own in one point: Ctrl+C ends it without an error message."""
from __future__ import annotations

import signal
from types import FrameType

import uvicorn


class Server(uvicorn.Server):
    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        # Uvicorn hands Ctrl+C on to Python after it has stopped, and Python prints that like a crash. A second
        # press would even skip the orderly end. A key that is held down sends many, so all of them count as one.
        if sig == signal.SIGINT:
            self.should_exit = True
        else:
            super().handle_exit(sig, frame)
