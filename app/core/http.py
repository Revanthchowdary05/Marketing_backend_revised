"""FastAPI/Uvicorn server runner and streaming helper."""

from __future__ import annotations

import socket
import threading
import time
from typing import Any

import uvicorn
from fastapi import FastAPI

from app.core.logging import get_logger

logger = get_logger("http")


class LiveServer:
    """Thin wrapper around uvicorn.Server with ephemeral-port support for tests and scripts."""

    def __init__(self, app: FastAPI, host: str, port: int) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((host, port))
        self._sock.listen(128)
        actual_port = int(self._sock.getsockname()[1])
        self.server_address = (host, actual_port)
        config = uvicorn.Config(
            app,
            host=host,
            port=actual_port,
            log_level="warning",
            access_log=False,
        )
        self._server = uvicorn.Server(config)
        self._server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
        self._done = threading.Event()

    def serve_forever(self) -> None:
        try:
            self._server.run(sockets=[self._sock])
        finally:
            self._done.set()

    def wait_ready(self, timeout: float = 5.0) -> None:
        deadline = time.monotonic() + timeout
        while not self._server.started and not self._done.is_set() and time.monotonic() < deadline:
            time.sleep(0.01)

    def shutdown(self) -> None:
        self._server.should_exit = True
        self._done.wait(timeout=5.0)

    def server_close(self) -> None:
        try:
            self._sock.close()
        except OSError:
            pass


def serve(app: FastAPI, host: str, port: int) -> LiveServer:
    srv = LiveServer(app, host, port)
    logger.info("listening host=%s port=%s", host, srv.server_address[1])
    return srv


def error_payload(
    code: str,
    message: str,
    request_id: str,
    details: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message, "request_id": request_id}
    if details:
        error["details"] = details
    return {"error": error}
