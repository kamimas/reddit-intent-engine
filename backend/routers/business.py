"""
Business context endpoints.

POST /api/business         — Submit business context → run warmup
GET  /api/business         — Get current business context
POST /api/business/scrape  — Scrape website URL → extract business info
"""

from __future__ import annotations

import json
import logging

import aiohttp
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.config import settings
from backend.intent.models import BusinessContext
from backend.intent.scraper import scrape_and_extract
from backend.intent.store import LeadStore
from backend.intent.warmup import generate_warmup

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/business", tags=["business"])

_store: LeadStore | None = None


def init_store(store: LeadStore) -> None:
    global _store
    _store = store


class BusinessRequest(BaseModel):
    name: str
    description: str
    problems_solved: list[str] = []
    competitors: list[str] = []
    target_audience: str = ""
    tone: str = "helpful, casual, not salesy"
    additional_context: str = ""


class WarmupResponse(BaseModel):
    context_path: str
    strategy_path: str
    queries_count: int
    subreddits_count: int
    queries: list[str]
    subreddits: list[str]


class ScrapeRequest(BaseModel):
    url: str


class ScrapeResponse(BaseModel):
    name: str = ""
    description: str = ""
    problems_solved: list[str] = []
    competitors: list[str] = []
    target_audience: str = ""
    source_url: str = ""


@router.post("/scrape", response_model=ScrapeResponse)
async def scrape_website(req: ScrapeRequest):
    """Scrape a website URL and extract business info via Gemini."""
    try:
        extracted = await scrape_and_extract(req.url)
        return ScrapeResponse(**extracted, source_url=req.url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except aiohttp.ClientError as e:
        msg = str(e)
        if "403" in msg:
            raise HTTPException(
                status_code=502,
                detail="This website blocked automated access. Try filling in the form manually instead.",
            )
        raise HTTPException(status_code=502, detail=f"Could not fetch the website: {e}")
    except json.JSONDecodeError:
        raise HTTPException(
            status_code=502,
            detail="Could not extract business info from this website. Try filling in manually.",
        )
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail=str(e))
    except Exception as e:
        logger.error(f"Scrape failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Something went wrong analyzing the website.")


@router.post("", response_model=WarmupResponse)
async def create_business(req: BusinessRequest):
    """Submit business context and run warmup to generate strategy."""
    if _store is None:
        raise HTTPException(status_code=500, detail="Store not initialized")

    business = BusinessContext(
        name=req.name,
        description=req.description,
        problems_solved=req.problems_solved,
        competitors=req.competitors,
        target_audience=req.target_audience,
        tone=req.tone,
        additional_context=req.additional_context,
    )

    _store.save_business_context(business)

    try:
        result = await generate_warmup(
            business=business,
            context_path=settings.context_path,
            strategy_path=settings.strategy_path,
            discover_subreddits=True,
        )
        return WarmupResponse(**result)
    except Exception as e:
        logger.error(f"Warmup failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Warmup failed: {e}")


@router.get("")
async def get_business():
    """Get current business context."""
    if _store is None:
        raise HTTPException(status_code=500, detail="Store not initialized")

    ctx = _store.get_business_context()
    if ctx is None:
        raise HTTPException(status_code=404, detail="No business context configured. POST /api/business first.")
    return ctx
