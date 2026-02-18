"""
Strategy endpoints.

GET  /api/strategy          — Current queries, subreddits, and scoring config
GET  /api/strategy/context  — Raw context.md content (includes learnings)
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException

from backend.config import settings
from backend.intent.strategy import load_strategy

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/strategy", tags=["strategy"])


@router.get("")
async def get_strategy():
    """Return current strategy: queries, subreddits, and metadata."""
    p = Path(settings.strategy_path)
    if not p.exists():
        raise HTTPException(status_code=404, detail="No strategy configured. POST /api/business first.")

    strategy = load_strategy(settings.strategy_path)

    queries = [
        {
            "query": q.query,
            "tier": q.tier.value,
            "score": round(q.score, 3),
            "source": q.source.value,
            "times_run": q.times_run,
            "total_leads_found": q.total_leads_found,
            "avg_intent_score": round(q.avg_intent_score, 3),
            "last_run_at": q.last_run_at,
        }
        for q in strategy.queries
    ]

    subreddits = [
        {
            "name": s.name,
            "tier": s.tier.value,
            "score": round(s.score, 3),
            "source": s.source.value,
            "times_scanned": s.times_scanned,
            "total_leads_found": s.total_leads_found,
            "avg_intent_score": round(s.avg_intent_score, 3),
            "lead_density": round(s.lead_density, 4),
            "last_scanned_at": s.last_scanned_at,
        }
        for s in strategy.subreddits
    ]

    return {
        "total_runs": strategy.total_runs,
        "last_evolution_at": strategy.last_evolution_at,
        "queries": sorted(queries, key=lambda q: q["score"], reverse=True),
        "subreddits": sorted(subreddits, key=lambda s: s["score"], reverse=True),
    }


@router.get("/context")
async def get_context():
    """Return raw context.md content."""
    p = Path(settings.context_path)
    if not p.exists():
        raise HTTPException(status_code=404, detail="No context.md found. POST /api/business first.")
    return {"content": p.read_text()}
