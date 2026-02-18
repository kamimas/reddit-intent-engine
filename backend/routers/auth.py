"""
Simple single-user authentication.

Uses a password from env (AUTH_PASSWORD) and issues a session token
stored in the settings table. No JWT, no user management.
"""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, HTTPException, Header
from pydantic import BaseModel

from backend.config import settings
from backend.intent.store import LeadStore

router = APIRouter(prefix="/api/auth", tags=["auth"])

_store: LeadStore | None = None

TOKEN_KEY = "auth_token"


def init_store(store: LeadStore) -> None:
    global _store
    _store = store


class LoginRequest(BaseModel):
    password: str


@router.post("/login")
async def login(body: LoginRequest):
    if body.password != settings.auth_password:
        raise HTTPException(status_code=401, detail="Wrong password")

    # Generate a new session token
    token = secrets.token_urlsafe(32)
    _store.set_setting(TOKEN_KEY, token)
    return {"token": token}


def require_auth(authorization: str = Header(default="")) -> str:
    """FastAPI dependency — validates the Bearer token."""
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Not authenticated")

    token = authorization[7:]
    stored = _store.get_setting(TOKEN_KEY) if _store else None

    if not stored or token != stored:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    return token
