"""
Lead management endpoints.

GET   /api/leads         — List leads with filters
GET   /api/leads/stats   — Dashboard stats
GET   /api/leads/{id}    — Get single lead
PATCH /api/leads/{id}    — Update lead status
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from backend.intent.models import LeadStatus
from backend.intent.scheduler import get_drafter
from backend.intent.store import LeadStore

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/leads", tags=["leads"])

_store: LeadStore | None = None


def init_store(store: LeadStore) -> None:
    global _store
    _store = store


class LeadUpdate(BaseModel):
    status: Optional[LeadStatus] = None
    draft_comment: Optional[str] = None
    warmup_comment: Optional[str] = None


@router.get("")
async def list_leads(
    status: Optional[str] = Query(None, description="Filter by status: new, approved, dismissed, snoozed"),
    subreddit: Optional[str] = Query(None),
    min_score: float = Query(0.0, ge=0.0, le=1.0),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """List leads with optional filters."""
    if _store is None:
        raise HTTPException(status_code=500, detail="Store not initialized")

    lead_status = None
    if status:
        try:
            lead_status = LeadStatus(status)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid status: {status}")

    leads = _store.list_leads(
        status=lead_status,
        subreddit=subreddit,
        min_score=min_score,
        limit=limit,
        offset=offset,
    )
    return {"leads": [lead.model_dump() for lead in leads], "count": len(leads)}


@router.get("/stats")
async def get_stats():
    """Dashboard stats: counts, avg score, top subreddits."""
    if _store is None:
        raise HTTPException(status_code=500, detail="Store not initialized")
    return _store.get_lead_stats()


@router.get("/{lead_id}")
async def get_lead(lead_id: str):
    """Get a single lead by ID."""
    if _store is None:
        raise HTTPException(status_code=500, detail="Store not initialized")

    lead = _store.get_lead(lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    return lead.model_dump()


@router.patch("/{lead_id}")
async def update_lead(lead_id: str, body: LeadUpdate):
    """Update a lead's status and/or draft comment."""
    if _store is None:
        raise HTTPException(status_code=500, detail="Store not initialized")

    if body.status is None and body.draft_comment is None and body.warmup_comment is None:
        raise HTTPException(status_code=400, detail="Nothing to update")

    if body.status is not None:
        updated = _store.update_lead_status(lead_id, body.status)
        if not updated:
            raise HTTPException(status_code=404, detail="Lead not found")

    if body.draft_comment is not None:
        updated = _store.update_lead_draft_comment(lead_id, body.draft_comment)
        if not updated:
            raise HTTPException(status_code=404, detail="Lead not found")

    if body.warmup_comment is not None:
        updated = _store.update_lead_warmup_comment(lead_id, body.warmup_comment)
        if not updated:
            raise HTTPException(status_code=404, detail="Lead not found")

    return {"ok": True, "lead_id": lead_id}


class RefineRequest(BaseModel):
    feedback: str


@router.post("/{lead_id}/refine")
async def refine_comment(lead_id: str, body: RefineRequest):
    if _store is None:
        raise HTTPException(status_code=500, detail="Store not initialized")

    lead = _store.get_lead(lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")

    drafter = get_drafter()
    if drafter is None:
        raise HTTPException(status_code=500, detail="Drafter not initialized")

    refined = await drafter.refine(
        current_draft=lead.draft_comment,
        user_feedback=body.feedback,
        post_title=lead.post_title,
        post_content=lead.post_content,
        subreddit=lead.subreddit,
        intent_reasoning=lead.intent_reasoning,
        matched_problems=lead.matched_problems,
    )
    if refined is None:
        raise HTTPException(status_code=500, detail="Refinement failed")

    _store.update_lead_draft_comment(lead_id, refined)
    return {"ok": True, "draft_comment": refined}
