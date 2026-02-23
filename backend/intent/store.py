"""
SQLite persistence for leads, seen posts, and monitor runs.

Tables:
- leads: All Lead records (indexed by post_id for dedup)
- monitor_runs: Run history
- business_context: Single row, JSON blob

Seen posts are tracked in strategy.json (in-memory set), not in SQLite,
because they need to be checked on every post and the set is small enough.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from backend.intent.models import (
    AccountPhase,
    BusinessContext,
    Lead,
    LeadStatus,
    MonitorRun,
    RedditAccount,
    RunStatus,
)

logger = logging.getLogger(__name__)


class LeadStore:
    """SQLite-backed store for leads, runs, and business context."""

    def __init__(self, db_path: str = "backend/data/leads.db"):
        self.db_path = db_path
        Path(os.path.dirname(db_path)).mkdir(parents=True, exist_ok=True)
        self._init_db()
        self._migrate_db()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_db(self) -> None:
        """Create tables if they don't exist."""
        conn = self._get_conn()
        try:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS leads (
                    id TEXT PRIMARY KEY,
                    post_id TEXT UNIQUE NOT NULL,
                    post_url TEXT NOT NULL,
                    post_title TEXT NOT NULL,
                    post_content TEXT DEFAULT '',
                    subreddit TEXT NOT NULL,
                    author TEXT DEFAULT '[deleted]',
                    reddit_score INTEGER DEFAULT 0,
                    created_utc REAL DEFAULT 0,
                    num_comments INTEGER DEFAULT 0,
                    intent_score REAL NOT NULL,
                    intent_type TEXT NOT NULL,
                    intent_reasoning TEXT DEFAULT '',
                    matched_problems TEXT DEFAULT '[]',
                    draft_comment TEXT DEFAULT '',
                    status TEXT DEFAULT 'new',
                    found_at TEXT NOT NULL,
                    found_by_query TEXT DEFAULT '',
                    monitor_run_id TEXT DEFAULT ''
                );

                CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(status);
                CREATE INDEX IF NOT EXISTS idx_leads_intent_score ON leads(intent_score DESC);
                CREATE INDEX IF NOT EXISTS idx_leads_found_at ON leads(found_at DESC);
                CREATE INDEX IF NOT EXISTS idx_leads_subreddit ON leads(subreddit);

                CREATE TABLE IF NOT EXISTS monitor_runs (
                    id TEXT PRIMARY KEY,
                    started_at TEXT NOT NULL,
                    completed_at TEXT,
                    status TEXT DEFAULT 'running',
                    queries_used TEXT DEFAULT '[]',
                    subreddits_scanned TEXT DEFAULT '[]',
                    posts_scanned INTEGER DEFAULT 0,
                    new_posts_found INTEGER DEFAULT 0,
                    leads_found INTEGER DEFAULT 0,
                    error_message TEXT
                );

                CREATE TABLE IF NOT EXISTS business_context (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    data TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS accounts (
                    id TEXT PRIMARY KEY,
                    username TEXT UNIQUE NOT NULL,
                    phase TEXT DEFAULT 'warmup',
                    created_at TEXT NOT NULL,
                    karma INTEGER DEFAULT 0,
                    account_age_days INTEGER DEFAULT 0,
                    karma_updated_at TEXT,
                    warmup_comments INTEGER DEFAULT 0,
                    promotional_comments INTEGER DEFAULT 0,
                    total_comments INTEGER DEFAULT 0,
                    last_active_at TEXT,
                    ban_warning INTEGER DEFAULT 0,
                    banned INTEGER DEFAULT 0,
                    banned_at TEXT,
                    ban_reason TEXT DEFAULT '',
                    notes TEXT DEFAULT ''
                );
            """)
            conn.commit()
        finally:
            conn.close()

    def _migrate_db(self) -> None:
        """Add new columns to existing tables (idempotent)."""
        conn = self._get_conn()
        try:
            migrations = [
                "ALTER TABLE leads ADD COLUMN posted_comment_id TEXT DEFAULT ''",
                "ALTER TABLE leads ADD COLUMN comment_score INTEGER DEFAULT 0",
                "ALTER TABLE leads ADD COLUMN comment_replies INTEGER DEFAULT 0",
                "ALTER TABLE leads ADD COLUMN comment_tracked_at TEXT DEFAULT ''",
                "ALTER TABLE leads ADD COLUMN is_gold INTEGER DEFAULT 0",
                "ALTER TABLE leads ADD COLUMN warmup_comment TEXT DEFAULT ''",
            ]
            for sql in migrations:
                try:
                    conn.execute(sql)
                except sqlite3.OperationalError:
                    pass  # Column already exists
            conn.commit()
        finally:
            conn.close()

    # ─── Leads ────────────────────────────────────────────────────────────────

    def save_lead(self, lead: Lead) -> bool:
        """Save a lead. Returns False if post_id already exists (dedup)."""
        conn = self._get_conn()
        try:
            conn.execute(
                """INSERT OR IGNORE INTO leads
                   (id, post_id, post_url, post_title, post_content, subreddit,
                    author, reddit_score, created_utc, num_comments,
                    intent_score, intent_type, intent_reasoning, matched_problems,
                    draft_comment, warmup_comment, status, found_at, found_by_query, monitor_run_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    lead.id, lead.post_id, lead.post_url, lead.post_title,
                    lead.post_content[:500], lead.subreddit, lead.author,
                    lead.reddit_score, lead.created_utc, lead.num_comments,
                    lead.intent_score, lead.intent_type.value, lead.intent_reasoning,
                    json.dumps(lead.matched_problems),
                    lead.draft_comment, lead.warmup_comment, lead.status.value, lead.found_at,
                    lead.found_by_query, lead.monitor_run_id,
                ),
            )
            conn.commit()
            inserted = conn.total_changes > 0
            return inserted
        finally:
            conn.close()

    def get_lead(self, lead_id: str) -> Optional[Lead]:
        """Get a single lead by ID."""
        conn = self._get_conn()
        try:
            row = conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
            if not row:
                return None
            return self._row_to_lead(row)
        finally:
            conn.close()

    def list_leads(
        self,
        status: Optional[LeadStatus] = None,
        subreddit: Optional[str] = None,
        min_score: float = 0.0,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Lead]:
        """List leads with optional filters."""
        conn = self._get_conn()
        try:
            query = "SELECT * FROM leads WHERE 1=1"
            params: list = []

            if status:
                query += " AND status = ?"
                params.append(status.value)
            if subreddit:
                query += " AND subreddit = ?"
                params.append(subreddit)
            if min_score > 0:
                query += " AND intent_score >= ?"
                params.append(min_score)

            query += " ORDER BY intent_score DESC LIMIT ? OFFSET ?"
            params.extend([limit, offset])

            rows = conn.execute(query, params).fetchall()
            return [self._row_to_lead(row) for row in rows]
        finally:
            conn.close()

    def update_lead_status(self, lead_id: str, status: LeadStatus) -> bool:
        """Update a lead's status. Returns False if not found."""
        conn = self._get_conn()
        try:
            cursor = conn.execute(
                "UPDATE leads SET status = ? WHERE id = ?",
                (status.value, lead_id),
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    def update_lead_draft_comment(self, lead_id: str, draft_comment: str) -> bool:
        """Update a lead's draft comment. Returns False if not found."""
        conn = self._get_conn()
        try:
            cursor = conn.execute(
                "UPDATE leads SET draft_comment = ? WHERE id = ?",
                (draft_comment, lead_id),
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    def update_lead_warmup_comment(self, lead_id: str, warmup_comment: str) -> bool:
        """Update a lead's warmup comment. Returns False if not found."""
        conn = self._get_conn()
        try:
            cursor = conn.execute(
                "UPDATE leads SET warmup_comment = ? WHERE id = ?",
                (warmup_comment, lead_id),
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    def get_lead_stats(self) -> dict:
        """Dashboard stats."""
        conn = self._get_conn()
        try:
            total = conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
            new = conn.execute("SELECT COUNT(*) FROM leads WHERE status = 'new'").fetchone()[0]
            approved = conn.execute("SELECT COUNT(*) FROM leads WHERE status = 'approved'").fetchone()[0]
            dismissed = conn.execute("SELECT COUNT(*) FROM leads WHERE status = 'dismissed'").fetchone()[0]

            avg_score = conn.execute("SELECT AVG(intent_score) FROM leads").fetchone()[0] or 0.0

            # Top subreddits by lead count
            top_subs = conn.execute(
                "SELECT subreddit, COUNT(*) as cnt FROM leads GROUP BY subreddit ORDER BY cnt DESC LIMIT 5"
            ).fetchall()

            return {
                "total": total,
                "new": new,
                "approved": approved,
                "dismissed": dismissed,
                "avg_intent_score": round(avg_score, 3),
                "top_subreddits": [{"name": r["subreddit"], "count": r["cnt"]} for r in top_subs],
            }
        finally:
            conn.close()

    def has_seen_post(self, post_id: str) -> bool:
        """Check if we already have a lead for this post_id."""
        conn = self._get_conn()
        try:
            row = conn.execute("SELECT 1 FROM leads WHERE post_id = ?", (post_id,)).fetchone()
            return row is not None
        finally:
            conn.close()

    def _row_to_lead(self, row: sqlite3.Row) -> Lead:
        keys = row.keys()
        return Lead(
            id=row["id"],
            post_id=row["post_id"],
            post_url=row["post_url"],
            post_title=row["post_title"],
            post_content=row["post_content"],
            subreddit=row["subreddit"],
            author=row["author"],
            reddit_score=row["reddit_score"],
            created_utc=row["created_utc"],
            num_comments=row["num_comments"],
            intent_score=row["intent_score"],
            intent_type=row["intent_type"],
            intent_reasoning=row["intent_reasoning"],
            matched_problems=json.loads(row["matched_problems"]),
            draft_comment=row["draft_comment"],
            warmup_comment=row["warmup_comment"] if "warmup_comment" in keys else "",
            status=row["status"],
            found_at=row["found_at"],
            found_by_query=row["found_by_query"],
            monitor_run_id=row["monitor_run_id"],
            posted_comment_id=row["posted_comment_id"] if "posted_comment_id" in keys else "",
            comment_score=row["comment_score"] if "comment_score" in keys else 0,
            comment_replies=row["comment_replies"] if "comment_replies" in keys else 0,
            comment_tracked_at=row["comment_tracked_at"] if "comment_tracked_at" in keys else "",
            is_gold=bool(row["is_gold"]) if "is_gold" in keys else False,
        )

    # ─── Evolution Data ─────────────────────────────────────────────────────────

    def get_evolution_data(self) -> dict:
        """Gather aggregate data for the learning loop."""
        conn = self._get_conn()
        try:
            total = conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0]

            # Intent type distribution
            intent_rows = conn.execute(
                "SELECT intent_type, COUNT(*) as cnt FROM leads "
                "GROUP BY intent_type ORDER BY cnt DESC"
            ).fetchall()
            intent_types = {r["intent_type"]: r["cnt"] for r in intent_rows}

            # Top matched problems (flatten JSON arrays)
            problem_rows = conn.execute(
                "SELECT matched_problems FROM leads WHERE status != 'dismissed'"
            ).fetchall()
            problem_counts: dict[str, int] = {}
            for row in problem_rows:
                for p in json.loads(row["matched_problems"]):
                    problem_counts[p] = problem_counts.get(p, 0) + 1
            top_problems = sorted(problem_counts.items(), key=lambda x: -x[1])[:10]

            # Top leads by score
            top_rows = conn.execute(
                "SELECT post_title, post_content, subreddit, intent_score, "
                "intent_type, found_by_query FROM leads "
                "WHERE intent_score >= 0.65 "
                "ORDER BY intent_score DESC LIMIT 15"
            ).fetchall()
            top_leads = [
                {
                    "title": r["post_title"],
                    "content": r["post_content"][:200],
                    "subreddit": r["subreddit"],
                    "score": r["intent_score"],
                    "type": r["intent_type"],
                    "query": r["found_by_query"],
                }
                for r in top_rows
            ]

            # Dismissed leads (false positives)
            dismissed_rows = conn.execute(
                "SELECT post_title, subreddit, intent_type, intent_reasoning "
                "FROM leads WHERE status = 'dismissed' "
                "ORDER BY rowid DESC LIMIT 10"
            ).fetchall()
            dismissed = [
                {
                    "title": r["post_title"],
                    "subreddit": r["subreddit"],
                    "type": r["intent_type"],
                    "reasoning": r["intent_reasoning"][:150],
                }
                for r in dismissed_rows
            ]

            # Gold comments
            gold_rows = conn.execute(
                "SELECT draft_comment, subreddit, comment_score, comment_replies "
                "FROM leads WHERE is_gold = 1 "
                "ORDER BY comment_score DESC LIMIT 5"
            ).fetchall()
            gold_comments = [
                {
                    "comment": r["draft_comment"][:300],
                    "subreddit": r["subreddit"],
                    "score": r["comment_score"],
                    "replies": r["comment_replies"],
                }
                for r in gold_rows
            ]

            return {
                "total_leads": total,
                "intent_types": intent_types,
                "top_problems": top_problems,
                "top_leads": top_leads,
                "dismissed_leads": dismissed,
                "gold_comments": gold_comments,
            }
        finally:
            conn.close()

    # ─── Monitor Runs ─────────────────────────────────────────────────────────

    def save_run(self, run: MonitorRun) -> None:
        """Insert or update a monitor run."""
        conn = self._get_conn()
        try:
            conn.execute(
                """INSERT OR REPLACE INTO monitor_runs
                   (id, started_at, completed_at, status, queries_used,
                    subreddits_scanned, posts_scanned, new_posts_found,
                    leads_found, error_message)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    run.id, run.started_at, run.completed_at, run.status.value,
                    json.dumps(run.queries_used), json.dumps(run.subreddits_scanned),
                    run.posts_scanned, run.new_posts_found, run.leads_found,
                    run.error_message,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def list_runs(self, limit: int = 20) -> list[MonitorRun]:
        """List recent monitor runs."""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                "SELECT * FROM monitor_runs ORDER BY started_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [
                MonitorRun(
                    id=r["id"],
                    started_at=r["started_at"],
                    completed_at=r["completed_at"],
                    status=r["status"],
                    queries_used=json.loads(r["queries_used"]),
                    subreddits_scanned=json.loads(r["subreddits_scanned"]),
                    posts_scanned=r["posts_scanned"],
                    new_posts_found=r["new_posts_found"],
                    leads_found=r["leads_found"],
                    error_message=r["error_message"],
                )
                for r in rows
            ]
        finally:
            conn.close()

    # ─── Business Context ─────────────────────────────────────────────────────

    def save_business_context(self, ctx: BusinessContext) -> None:
        """Save or update business context (single row)."""
        conn = self._get_conn()
        try:
            now = datetime.now(timezone.utc).isoformat()
            ctx.updated_at = now
            conn.execute(
                """INSERT OR REPLACE INTO business_context (id, data, updated_at)
                   VALUES (1, ?, ?)""",
                (ctx.model_dump_json(), now),
            )
            conn.commit()
        finally:
            conn.close()

    def get_business_context(self) -> Optional[BusinessContext]:
        """Get the stored business context."""
        conn = self._get_conn()
        try:
            row = conn.execute("SELECT data FROM business_context WHERE id = 1").fetchone()
            if not row:
                return None
            return BusinessContext.model_validate_json(row["data"])
        finally:
            conn.close()

    # ─── Settings ──────────────────────────────────────────────────────────────

    def get_setting(self, key: str) -> Optional[str]:
        conn = self._get_conn()
        try:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else None
        finally:
            conn.close()

    def set_setting(self, key: str, value: str) -> None:
        conn = self._get_conn()
        try:
            now = datetime.now(timezone.utc).isoformat()
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value, updated_at) VALUES (?, ?, ?)",
                (key, value, now),
            )
            conn.commit()
        finally:
            conn.close()

    # ─── Comment Tracking ──────────────────────────────────────────────────────

    def get_approved_leads_for_tracking(self, max_age_days: int = 7) -> list[Lead]:
        conn = self._get_conn()
        try:
            cutoff = datetime.now(timezone.utc).isoformat()
            rows = conn.execute(
                "SELECT * FROM leads WHERE status = 'approved' "
                "AND found_at >= datetime(?, '-' || ? || ' days') "
                "ORDER BY found_at DESC",
                (cutoff, max_age_days),
            ).fetchall()
            return [self._row_to_lead(row) for row in rows]
        finally:
            conn.close()

    def update_lead_tracking(
        self, lead_id: str, posted_comment_id: str,
        comment_score: int, comment_replies: int, is_gold: bool,
    ) -> bool:
        conn = self._get_conn()
        try:
            now = datetime.now(timezone.utc).isoformat()
            cursor = conn.execute(
                "UPDATE leads SET posted_comment_id = ?, comment_score = ?, "
                "comment_replies = ?, comment_tracked_at = ?, is_gold = ? WHERE id = ?",
                (posted_comment_id, comment_score, comment_replies, now, int(is_gold), lead_id),
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    def mark_lead_checked(self, lead_id: str) -> None:
        """Record that tracking checked this lead (even if no comment found)."""
        conn = self._get_conn()
        try:
            now = datetime.now(timezone.utc).isoformat()
            conn.execute(
                "UPDATE leads SET comment_tracked_at = ? WHERE id = ?",
                (now, lead_id),
            )
            conn.commit()
        finally:
            conn.close()

    def get_gold_comments(self, limit: int = 5) -> list[Lead]:
        conn = self._get_conn()
        try:
            rows = conn.execute(
                "SELECT * FROM leads WHERE is_gold = 1 "
                "ORDER BY comment_score DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [self._row_to_lead(row) for row in rows]
        finally:
            conn.close()

    # ─── Account Management ───────────────────────────────────────────────────

    def save_account(self, account: RedditAccount) -> bool:
        """Save or update a Reddit account. Returns True if new, False if updated."""
        conn = self._get_conn()
        try:
            cursor = conn.execute(
                """INSERT OR REPLACE INTO accounts
                   (id, username, phase, created_at, karma, account_age_days,
                    karma_updated_at, warmup_comments, promotional_comments,
                    total_comments, last_active_at, ban_warning, banned,
                    banned_at, ban_reason, notes)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    account.id, account.username, account.phase.value,
                    account.created_at, account.karma, account.account_age_days,
                    account.karma_updated_at, account.warmup_comments,
                    account.promotional_comments, account.total_comments,
                    account.last_active_at, int(account.ban_warning),
                    int(account.banned), account.banned_at,
                    account.ban_reason, account.notes,
                ),
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    def get_account(self, username: str) -> Optional[RedditAccount]:
        """Get account by username."""
        conn = self._get_conn()
        try:
            row = conn.execute(
                "SELECT * FROM accounts WHERE username = ?", (username,)
            ).fetchone()
            if not row:
                return None
            return RedditAccount(
                id=row["id"], username=row["username"],
                phase=AccountPhase(row["phase"]), created_at=row["created_at"],
                karma=row["karma"], account_age_days=row["account_age_days"],
                karma_updated_at=row["karma_updated_at"],
                warmup_comments=row["warmup_comments"],
                promotional_comments=row["promotional_comments"],
                total_comments=row["total_comments"],
                last_active_at=row["last_active_at"],
                ban_warning=bool(row["ban_warning"]), banned=bool(row["banned"]),
                banned_at=row["banned_at"], ban_reason=row["ban_reason"],
                notes=row["notes"],
            )
        finally:
            conn.close()

    def list_accounts(self) -> list[RedditAccount]:
        """List all tracked accounts."""
        conn = self._get_conn()
        try:
            rows = conn.execute("SELECT * FROM accounts ORDER BY created_at").fetchall()
            return [
                RedditAccount(
                    id=r["id"], username=r["username"],
                    phase=AccountPhase(r["phase"]), created_at=r["created_at"],
                    karma=r["karma"], account_age_days=r["account_age_days"],
                    karma_updated_at=r["karma_updated_at"],
                    warmup_comments=r["warmup_comments"],
                    promotional_comments=r["promotional_comments"],
                    total_comments=r["total_comments"],
                    last_active_at=r["last_active_at"],
                    ban_warning=bool(r["ban_warning"]), banned=bool(r["banned"]),
                    banned_at=r["banned_at"], ban_reason=r["ban_reason"],
                    notes=r["notes"],
                )
                for r in rows
            ]
        finally:
            conn.close()

    def increment_account_activity(
        self, username: str, promotional: bool = False
    ) -> None:
        """Record a comment posted from this account."""
        conn = self._get_conn()
        try:
            now = datetime.now(timezone.utc).isoformat()
            promo_inc = 1 if promotional else 0
            warmup_inc = 0 if promotional else 1
            conn.execute(
                """UPDATE accounts SET
                   total_comments = total_comments + 1,
                   warmup_comments = warmup_comments + ?,
                   promotional_comments = promotional_comments + ?,
                   last_active_at = ?
                   WHERE username = ?""",
                (warmup_inc, promo_inc, now, username),
            )
            conn.commit()
        finally:
            conn.close()
