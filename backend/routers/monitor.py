"""
Monitor control endpoints.

POST /api/monitor/run        — Trigger a monitoring run now
GET  /api/monitor/runs       — List past runs
GET  /api/monitor/status     — Scheduler status + next run time
POST /api/monitor/scheduler  — Start or stop scheduler
"""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.intent.scheduler import (
    get_scheduler_status,
    run_monitor_job,
    start_scheduler,
    stop_scheduler,
)
from backend.intent.store import LeadStore

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/monitor", tags=["monitor"])

_store: LeadStore | None = None


def init_store(store: LeadStore) -> None:
    global _store
    _store = store


class SchedulerAction(BaseModel):
    action: str  # "start" or "stop"
    interval_minutes: int = 30


@router.post("/run")
async def trigger_run():
    """Trigger a monitoring run immediately (non-blocking)."""
    status = get_scheduler_status()
    if status["is_run_active"]:
        raise HTTPException(status_code=409, detail="A run is already in progress")

    # Fire and forget — run in background
    asyncio.create_task(run_monitor_job())
    return {"ok": True, "message": "Monitoring run started"}


@router.get("/runs")
async def list_runs(limit: int = 20):
    """List past monitor runs."""
    if _store is None:
        raise HTTPException(status_code=500, detail="Store not initialized")
    runs = _store.list_runs(limit=limit)
    return {"runs": [run.model_dump() for run in runs], "count": len(runs)}


@router.get("/status")
async def monitor_status():
    """Get scheduler status and whether a run is active."""
    return get_scheduler_status()


@router.post("/scheduler")
async def control_scheduler(body: SchedulerAction):
    """Start or stop the scheduler."""
    if body.action == "start":
        start_scheduler(interval_minutes=body.interval_minutes)
        return {"ok": True, "message": f"Scheduler started ({body.interval_minutes} min interval)"}
    elif body.action == "stop":
        stop_scheduler()
        return {"ok": True, "message": "Scheduler stopped"}
    else:
        raise HTTPException(status_code=400, detail=f"Invalid action: {body.action}. Use 'start' or 'stop'.")
