"""FastAPI + Uvicorn API process entry point."""

from __future__ import annotations

import uvicorn

from app.core.config import load_settings
from app.core.logging import setup_logging
from app.factory import build_app


def create_app():
    settings = load_settings()
    setup_logging(settings.log_level)
    app, _db = build_app(settings)
    return app


app = create_app()


def main() -> None:
    settings = load_settings()
    setup_logging(settings.log_level)
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
        access_log=False,
    )


if __name__ == "__main__":
    main()
