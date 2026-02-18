"""
Settings endpoints.

GET  /api/settings  — Get all settings
POST /api/settings  — Update settings
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.intent.store import LeadStore

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/settings", tags=["settings"])

_store: LeadStore | None = None


def init_store(store: LeadStore) -> None:
    global _store
    _store = store


class SettingsUpdate(BaseModel):
    reddit_username: str


@router.get("")
async def get_settings():
    if _store is None:
        raise HTTPException(status_code=500, detail="Store not initialized")
    return {
        "reddit_username": _store.get_setting("reddit_username") or "",
    }


@router.post("")
async def update_settings(body: SettingsUpdate):
    if _store is None:
        raise HTTPException(status_code=500, detail="Store not initialized")
    _store.set_setting("reddit_username", body.reddit_username.strip())
    return {"ok": True}
