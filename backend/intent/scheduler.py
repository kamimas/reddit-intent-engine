"""
APScheduler integration for running monitor cycles on a cron.

Default: every 30 minutes.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from backend.intent.monitor import RedditMonitor
from backend.intent.store import LeadStore

logger = logging.getLogger(__name__)

_scheduler: Optional[AsyncIOScheduler] = None
_monitor: Optional[RedditMonitor] = None
_is_running: bool = False


def get_scheduler() -> AsyncIOScheduler:
    global _scheduler
    if _scheduler is None:
        _scheduler = AsyncIOScheduler()
    return _scheduler


def init_monitor(
    store: LeadStore,
    strategy_path: str = "backend/data/strategy.json",
    context_path: str = "backend/data/context.md",
    rate_limit_delay: float = 6.0,
) -> RedditMonitor:
    global _monitor
    _monitor = RedditMonitor(
        store=store,
        strategy_path=strategy_path,
        context_path=context_path,
        rate_limit_delay=rate_limit_delay,
    )
    return _monitor


def get_drafter():
    if _monitor is None:
        return None
    return _monitor.drafter


async def run_monitor_job():
    """Job function called by the scheduler."""
    global _is_running
    if _monitor is None:
        logger.error("Monitor not initialized — skipping run")
        return
    if _is_running:
        logger.warning("Previous run still in progress — skipping")
        return

    _is_running = True
    try:
        logger.info("Scheduler: starting monitoring run")
        run = await _monitor.run()
        logger.info(
            f"Scheduler: run completed — {run.posts_scanned} scanned, "
            f"{run.leads_found} leads, status={run.status.value}"
        )
    except Exception as e:
        logger.error(f"Scheduler: run failed — {e}", exc_info=True)
    finally:
        _is_running = False


def start_scheduler(interval_minutes: int = 30) -> None:
    """Start the monitor scheduler."""
    scheduler = get_scheduler()
    if scheduler.running:
        logger.warning("Scheduler already running")
        return

    first_run = datetime.now(timezone.utc) + timedelta(minutes=interval_minutes)
    scheduler.add_job(
        run_monitor_job,
        "interval",
        minutes=interval_minutes,
        id="monitor_run",
        replace_existing=True,
        next_run_time=first_run,
    )
    scheduler.start()
    logger.info(f"Scheduler started: monitor every {interval_minutes} min, first run at {first_run.strftime('%H:%M UTC')}")


def stop_scheduler() -> None:
    """Stop the scheduler."""
    scheduler = get_scheduler()
    if scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped")


def get_scheduler_status() -> dict:
    """Get scheduler status info."""
    scheduler = get_scheduler()
    job = scheduler.get_job("monitor_run") if scheduler.running else None

    return {
        "running": scheduler.running,
        "is_run_active": _is_running,
        "next_run_time": job.next_run_time.isoformat() if job and job.next_run_time else None,
    }
