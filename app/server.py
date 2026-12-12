"""API process entry point."""

from __future__ import annotations

from app.core.config import load_settings
from app.core.http import serve
from app.core.logging import setup_logging
from app.factory import build_app


def main() -> None:
    settings = load_settings()
    setup_logging(settings.log_level)
    app, _db = build_app(settings)
    httpd = serve(app, settings.host, settings.port)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        httpd.shutdown()
        httpd.server_close()


if __name__ == "__main__":
    main()
