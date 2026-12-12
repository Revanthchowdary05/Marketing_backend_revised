"""Small threaded HTTP router. Routes call services and shape responses."""

from __future__ import annotations

import json
import re
import traceback
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from app.core.errors import APIError
from app.core.logging import get_logger, request_id_var

logger = get_logger("http")

Handler = Callable[["Request"], "Response"]


@dataclass
class Request:
    method: str
    path: str
    query: dict[str, list[str]]
    headers: dict[str, str]
    body: bytes
    path_params: dict[str, str]
    request_id: str
    client_ip: str
    user: dict[str, Any] | None = None

    def json_body(self) -> dict[str, Any]:
        if not self.body:
            return {}
        try:
            data = json.loads(self.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise APIError(400, "bad_request", "Request body is not valid JSON") from exc
        if not isinstance(data, dict):
            raise APIError(400, "bad_request", "JSON body must be an object")
        return data

    def query_one(self, name: str, default: str | None = None) -> str | None:
        values = self.query.get(name)
        if not values:
            return default
        return values[0]

    def query_many(self, name: str) -> list[str]:
        return list(self.query.get(name, []))


@dataclass
class Response:
    status: int = 200
    body: Any = None
    content_type: str = "application/json; charset=utf-8"
    headers: dict[str, str] = field(default_factory=dict)
    raw: bytes | None = None
    stream: Callable[[Any], None] | None = None


@dataclass
class Route:
    method: str
    pattern: str
    handler: Handler
    auth: bool
    roles: tuple[str, ...] | None
    regex: re.Pattern[str]
    param_count: int


class Router:
    def __init__(self) -> None:
        self.routes: list[Route] = []

    def add(
        self,
        method: str,
        pattern: str,
        handler: Handler,
        *,
        auth: bool = True,
        roles: tuple[str, ...] | None = None,
    ) -> None:
        regex = re.compile("^" + re.sub(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}", r"(?P<\1>[^/]+)", pattern) + "$")
        self.routes.append(
            Route(
                method=method.upper(),
                pattern=pattern,
                handler=handler,
                auth=auth,
                roles=roles,
                regex=regex,
                param_count=pattern.count("{"),
            )
        )

    def match(self, method: str, path: str) -> tuple[Route, dict[str, str]] | None:
        found: list[tuple[int, int, Route, re.Match[str]]] = []
        for route in self.routes:
            if route.method != method.upper():
                continue
            matched = route.regex.match(path)
            if matched:
                found.append((route.param_count, -len(route.pattern), route, matched))
        if not found:
            return None
        found.sort(key=lambda item: (item[0], item[1]))
        route = found[0][2]
        return route, found[0][3].groupdict()


def error_payload(code: str, message: str, request_id: str, details: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message, "request_id": request_id}
    if details:
        error["details"] = details
    return {"error": error}


class AppServer:
    def __init__(self, router: Router, authenticate: Callable[[Request], dict[str, Any] | None]) -> None:
        self.router = router
        self.authenticate = authenticate

    def handler_class(self) -> type[BaseHTTPRequestHandler]:
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:  # noqa: N802
                self._dispatch()

            def do_POST(self) -> None:  # noqa: N802
                self._dispatch()

            def do_PUT(self) -> None:  # noqa: N802
                self._dispatch()

            def do_PATCH(self) -> None:  # noqa: N802
                self._dispatch()

            def do_DELETE(self) -> None:  # noqa: N802
                self._dispatch()

            def log_message(self, fmt: str, *args: Any) -> None:
                return

            def _dispatch(self) -> None:
                request_id = self.headers.get("X-Request-Id") or str(uuid.uuid4())
                token = request_id_var.set(request_id)
                started = __import__("time").perf_counter()
                status = 500
                try:
                    parsed = urlparse(self.path)
                    length = int(self.headers.get("Content-Length", "0") or "0")
                    if length < 0 or length > 32 * 1024 * 1024:
                        raise APIError(400, "bad_request", "Request body is too large")
                    body = self.rfile.read(length) if length else b""
                    headers = {key.lower(): value for key, value in self.headers.items()}
                    request = Request(
                        method=self.command,
                        path=parsed.path,
                        query=parse_qs(parsed.query, keep_blank_values=True),
                        headers=headers,
                        body=body,
                        path_params={},
                        request_id=request_id,
                        client_ip=self.client_address[0],
                    )
                    matched = server.router.match(request.method, request.path)
                    if matched is None:
                        raise APIError(404, "not_found", "Route not found")
                    route, params = matched
                    request.path_params = params
                    if route.auth or route.roles:
                        user = server.authenticate(request)
                        if user is None:
                            raise APIError(401, "unauthorized", "Authentication is required")
                        request.user = user
                        if route.roles and user["role"] not in route.roles:
                            raise APIError(403, "forbidden", "You do not have permission to do that")
                    result = route.handler(request)
                    status = self._write(result, request_id)
                except APIError as exc:
                    status = exc.status
                    self._write_json(exc.status, error_payload(exc.code, exc.message, request_id, exc.details))
                except Exception:
                    logger.exception("unhandled error")
                    status = 500
                    self._write_json(
                        500,
                        error_payload("internal_error", "Something went wrong", request_id),
                    )
                finally:
                    duration_ms = round((__import__("time").perf_counter() - started) * 1000, 2)
                    logger.info(
                        "http method=%s path=%s status=%s duration_ms=%s",
                        self.command,
                        self.path,
                        status,
                        duration_ms,
                    )
                    request_id_var.reset(token)

            def _write(self, result: Response | dict[str, Any] | tuple[int, Any], request_id: str) -> int:
                if isinstance(result, tuple):
                    result = Response(status=result[0], body=result[1])
                elif isinstance(result, dict):
                    result = Response(body=result)
                if result.stream is not None:
                    self.send_response(result.status)
                    self.send_header("Content-Type", result.content_type)
                    self.send_header("X-Request-Id", request_id)
                    self.send_header("Transfer-Encoding", "chunked")
                    for key, value in result.headers.items():
                        self.send_header(key, value)
                    self.end_headers()
                    result.stream(self)
                    self.wfile.write(b"0\r\n\r\n")
                    return result.status
                payload = result.raw
                if payload is None:
                    encoded = json.dumps(result.body, separators=(",", ":")).encode("utf-8")
                else:
                    encoded = payload
                self.send_response(result.status)
                self.send_header("Content-Type", result.content_type)
                self.send_header("Content-Length", str(len(encoded)))
                self.send_header("X-Request-Id", request_id)
                for key, value in result.headers.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(encoded)
                return result.status

            def _write_json(self, status: int, body: dict[str, Any]) -> None:
                encoded = json.dumps(body, separators=(",", ":")).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(encoded)))
                request_id = body.get("error", {}).get("request_id", "-")
                self.send_header("X-Request-Id", request_id)
                self.end_headers()
                self.wfile.write(encoded)

        return Handler


def write_chunk(handler: BaseHTTPRequestHandler, data: bytes) -> None:
    if not data:
        return
    handler.wfile.write(f"{len(data):X}\r\n".encode("ascii"))
    handler.wfile.write(data)
    handler.wfile.write(b"\r\n")


def serve(server: AppServer, host: str, port: int) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), server.handler_class())
    logger.info("listening host=%s port=%s", host, httpd.server_address[1])
    return httpd


# Silence unused import if a caller only needs the traceback during debugging.
_ = traceback
