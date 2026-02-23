"""
Account management endpoints.

GET    /api/accounts           — List all tracked Reddit accounts
POST   /api/accounts           — Add a new account
GET    /api/accounts/{username} — Get account details
PUT    /api/accounts/{username} — Update account (phase, karma, notes, ban status)
POST   /api/accounts/{username}/activity — Record a comment posted from this account
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.intent.models import AccountPhase, RedditAccount
from backend.intent.store import LeadStore

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/accounts", tags=["accounts"])

_store: LeadStore | None = None


def init_store(store: LeadStore) -> None:
    global _store
    _store = store


class CreateAccount(BaseModel):
    username: str
    notes: str = ""


class UpdateAccount(BaseModel):
    phase: Optional[AccountPhase] = None
    karma: Optional[int] = None
    account_age_days: Optional[int] = None
    ban_warning: Optional[bool] = None
    banned: Optional[bool] = None
    ban_reason: Optional[str] = None
    notes: Optional[str] = None


class RecordActivity(BaseModel):
    promotional: bool = False


@router.get("")
async def list_accounts():
    if _store is None:
        raise HTTPException(status_code=500, detail="Store not initialized")
    accounts = _store.list_accounts()
    return [a.model_dump() for a in accounts]


@router.post("")
async def create_account(body: CreateAccount):
    if _store is None:
        raise HTTPException(status_code=500, detail="Store not initialized")
    existing = _store.get_account(body.username.strip())
    if existing:
        raise HTTPException(status_code=409, detail="Account already exists")
    account = RedditAccount(username=body.username.strip(), notes=body.notes)
    _store.save_account(account)
    return account.model_dump()


@router.get("/{username}")
async def get_account(username: str):
    if _store is None:
        raise HTTPException(status_code=500, detail="Store not initialized")
    account = _store.get_account(username)
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    return account.model_dump()


@router.put("/{username}")
async def update_account(username: str, body: UpdateAccount):
    if _store is None:
        raise HTTPException(status_code=500, detail="Store not initialized")
    account = _store.get_account(username)
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")

    if body.phase is not None:
        account.phase = body.phase
    if body.karma is not None:
        account.karma = body.karma
        from datetime import datetime, timezone
        account.karma_updated_at = datetime.now(timezone.utc).isoformat()
    if body.account_age_days is not None:
        account.account_age_days = body.account_age_days
    if body.ban_warning is not None:
        account.ban_warning = body.ban_warning
    if body.banned is not None:
        account.banned = body.banned
        if body.banned:
            from datetime import datetime, timezone
            account.banned_at = datetime.now(timezone.utc).isoformat()
    if body.ban_reason is not None:
        account.ban_reason = body.ban_reason
    if body.notes is not None:
        account.notes = body.notes

    _store.save_account(account)
    return account.model_dump()


@router.post("/{username}/activity")
async def record_activity(username: str, body: RecordActivity):
    if _store is None:
        raise HTTPException(status_code=500, detail="Store not initialized")
    account = _store.get_account(username)
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    _store.increment_account_activity(username, promotional=body.promotional)
    return {"ok": True}
