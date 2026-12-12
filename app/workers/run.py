"""Worker process entry point (scheduler + async message sender)."""

from __future__ import annotations

import asyncio
import multiprocessing
import signal
import sys
from concurrent.futures import ProcessPoolExecutor

from app.core.config import Settings, load_settings
from app.core.ids import new_id
from app.core.logging import get_logger, request_id_var, setup_logging
from app.db.connection import Database
from app.db.migrate import migrate
from app.workers.scheduler import Scheduler
from app.workers.sender import SendEngine

logger = get_logger("worker.run")


async def run_worker_loop(
    db: Database,
    settings: Settings,
    *,
    poll_interval: float = 0.25,
    stop_event: asyncio.Event | None = None,
    worker_id: str | None = None,
) -> None:
    wid = worker_id or f"worker-{new_id()[:8]}"
    token = request_id_var.set(wid)
    pool = ProcessPoolExecutor(max_workers=2, mp_context=multiprocessing.get_context("spawn"))
    scheduler = Scheduler(db, settings, worker_id=wid, process_pool=pool)
    sender = SendEngine(db, settings, worker_id=wid)
    loop = asyncio.get_running_loop()
    logger.info("worker started id=%s", wid)
    try:
        while stop_event is None or not stop_event.is_set():
            await loop.run_in_executor(None, scheduler.tick_sync)
            processed = await sender.process_once()
            if processed == 0:
                await asyncio.sleep(poll_interval)
    finally:
        pool.shutdown(wait=True)
        logger.info("worker stopped id=%s", wid)
        request_id_var.reset(token)


def main() -> None:
    settings = load_settings()
    setup_logging(settings.log_level)
    db = Database(settings.database_path)
    migrate(db, settings.root_dir)
    stop_event = asyncio.Event()

    async def _runner() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop_event.set)
            except NotImplementedError:
                pass
        await run_worker_loop(db, settings, stop_event=stop_event)

    try:
        asyncio.run(_runner())
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
