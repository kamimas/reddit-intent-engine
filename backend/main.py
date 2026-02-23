"""
FastAPI app for the Reddit Intent Engine.

Run:
    cd reddit-intent-engine
    source venv/bin/activate
    uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv

load_dotenv("backend/.env")

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.config import settings
from backend.intent.scheduler import init_monitor, start_scheduler, stop_scheduler
from backend.intent.store import LeadStore
from backend.routers import accounts, auth, business, leads, monitor, strategy
from backend.routers import settings as settings_router
from backend.routers.auth import require_auth

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup / shutdown."""
    # Startup
    Path(settings.data_dir).mkdir(parents=True, exist_ok=True)

    store = LeadStore(db_path=settings.db_path)

    # Inject store into routers
    auth.init_store(store)
    business.init_store(store)
    leads.init_store(store)
    monitor.init_store(store)
    settings_router.init_store(store)
    accounts.init_store(store)

    # Init monitor (scheduler uses it)
    init_monitor(
        store=store,
        strategy_path=settings.strategy_path,
        context_path=settings.context_path,
        rate_limit_delay=settings.reddit_rate_limit_delay,
    )

    # Auto-start scheduler if strategy exists (i.e. warmup already done)
    if Path(settings.strategy_path).exists():
        start_scheduler(interval_minutes=settings.monitor_interval_minutes)
        logger.info("Scheduler auto-started (strategy.json found)")
    else:
        logger.info("Scheduler NOT started — no strategy.json. POST /api/business first.")

    logger.info(f"Reddit Intent Engine started — {settings.app_version}")
    yield

    # Shutdown
    stop_scheduler()
    logger.info("Shutting down")


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Auth router (no auth required)
app.include_router(auth.router)

# Protected routers (require auth)
app.include_router(business.router, dependencies=[Depends(require_auth)])
app.include_router(leads.router, dependencies=[Depends(require_auth)])
app.include_router(monitor.router, dependencies=[Depends(require_auth)])
app.include_router(strategy.router, dependencies=[Depends(require_auth)])
app.include_router(settings_router.router, dependencies=[Depends(require_auth)])
app.include_router(accounts.router, dependencies=[Depends(require_auth)])


@app.get("/api/health")
async def health():
    return {"status": "ok", "version": settings.app_version}
