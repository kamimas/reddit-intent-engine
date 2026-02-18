# Implementation Prompt: AI Comment Refinement + Comment Tracking

## Instructions for AI

You are continuing work on the Reddit Intent Engine. The previous session explored the codebase, designed a plan, and got user approval. Your job is to **implement the plan below**. Do not re-explore or re-plan. Just build it.

Read the key files listed below before making changes. Follow the existing code patterns (module-level singletons, SQLite via LeadStore, aiohttp for Reddit, Gemini for LLM, shadcn/ui + Tailwind for frontend).

## Project Overview

A FastAPI backend + Next.js frontend that:
1. Monitors Reddit for high-intent posts matching a business's problem space
2. Scores posts for buying intent using Gemini LLM
3. Drafts Reddit comments using Gemini LLM
4. User reviews leads, refines comments, copies them, and manually posts to Reddit

## What to Build (Two Features)

### Feature 1: AI Comment Refinement

**UX**: Below the draft comment in LeadCard, a text input ("What would you change?"). User types feedback like "too long" or "skip the product mention" → AI regenerates using same context + feedback → comment updates. Can iterate. When happy → "Approve & Copy" copies to clipboard + approves in one click.

**Backend:**
1. `backend/intent/responder.py` — Add `refine()` method to `CommentDrafter` class
   - Signature: `async def refine(self, current_draft, user_feedback, post_title, post_content, subreddit, intent_reasoning, matched_problems) -> Optional[str]`
   - Prompt includes: original post context + current draft + user feedback + same voice/formatting rules from `draft()` method
   - Uses same `_DRAFT_CONFIG` (temp 0.7, 512 tokens)

2. `backend/intent/scheduler.py` — Add `get_drafter()` function that returns `_monitor.drafter`
   - Exposes the existing CommentDrafter instance to the API router

3. `backend/routers/leads.py` — Add `POST /api/leads/{id}/refine` endpoint
   - Request body: `{ feedback: string }`
   - Loads lead from DB, calls `drafter.refine()`, updates draft_comment in DB, returns `{ ok, draft_comment }`
   - Import `get_drafter` from scheduler

**Frontend:**
4. `frontend/src/lib/api.ts` — Add `refineComment(leadId, feedback)` function

5. `frontend/src/components/LeadCard.tsx` — Add refinement UI
   - New state: `feedback`, `refining`, `currentDraft`
   - Below draft comment (when not editing): Input + "Refine" button with Sparkles icon
   - Enter key submits, Loader2 spinner while refining
   - New draft replaces old one immediately
   - Replace separate Approve + Copy buttons with single "Approve & Copy" button (copies to clipboard AND sets status to approved)

### Feature 2: Comment Tracking & Gold Comments

**UX**: User sets Reddit username once in settings. After approving/posting, system checks the post for their comment each monitoring run. Shows engagement (score, replies) on the lead card. High-performing comments get "Gold" badge and auto-feed into future comment drafts as few-shot examples.

**Backend — Settings & Schema:**

6. `backend/intent/store.py` — Add `settings` table (key/value)
   - Add to `_init_db()`: `CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL)`
   - Add methods: `get_setting(key) -> Optional[str]`, `set_setting(key, value)`

7. `backend/intent/store.py` — Add tracking columns to leads table via new `_migrate_db()` method
   - Called after `_init_db()` in `__init__`
   - Uses `ALTER TABLE leads ADD COLUMN ...` wrapped in try/except (idempotent)
   - New columns: `posted_comment_id TEXT DEFAULT ''`, `comment_score INTEGER DEFAULT 0`, `comment_replies INTEGER DEFAULT 0`, `comment_tracked_at TEXT DEFAULT ''`, `is_gold INTEGER DEFAULT 0`
   - Add methods: `get_approved_leads_for_tracking(max_age_days=7)`, `update_lead_tracking(lead_id, posted_comment_id, comment_score, comment_replies, is_gold)`, `get_gold_comments(limit=5)`
   - Update `_row_to_lead()` to include new fields with safe defaults (check `row.keys()`)

8. `backend/intent/models.py` — Add 5 tracking fields to Lead model
   - `posted_comment_id: str = ""`, `comment_score: int = 0`, `comment_replies: int = 0`, `comment_tracked_at: str = ""`, `is_gold: bool = False`

9. `backend/routers/settings.py` — NEW FILE — Settings endpoints
   - `GET /api/settings` — returns `{ reddit_username: str }`
   - `POST /api/settings` — body `{ reddit_username }`, saves via store

10. `backend/main.py` — Register settings router
    - IMPORTANT: import as `from backend.routers import settings as settings_router` to avoid collision with `from backend.config import settings`
    - Call `settings_router.init_store(store)` in lifespan
    - Add `app.include_router(settings_router.router)`

**Backend — Tracking & Gold Loop:**

11. `backend/intent/reddit.py` — Add `find_user_comment(post_url, username)` to RedditClient
    - Fetches `{post_url}.json` (append .json to URL, handle trailing slashes)
    - Reddit returns `[post_listing, comments_listing]`
    - Recursively search comment tree for comment by username (case-insensitive)
    - Returns `{ id, body, score, num_replies }` or None
    - Add helper `_find_comment_by_user(comments, username)` for recursive search

12. `backend/intent/tracker.py` — NEW FILE — CommentTracker class
    - `__init__(self, store: LeadStore, reddit: RedditClient)`
    - `async def track_all(self, max_age_days=7) -> dict` — checks approved leads for posted comments
    - Gets Reddit username from store settings
    - For each approved lead needing tracking: call `reddit.find_user_comment()`, update engagement
    - Gold threshold: `comment_score >= 3 OR comment_replies >= 1`
    - Returns `{ checked, found, updated, new_gold }`

13. `backend/intent/monitor.py` — Hook tracker into run cycle
    - Add `from backend.intent.tracker import CommentTracker`
    - In `__init__`: `self.tracker = CommentTracker(store=store, reddit=self.reddit)`
    - After evolution step (around line 359), add `await self.tracker.track_all()` wrapped in try/except (non-fatal)

14. `backend/intent/responder.py` — Feed gold comments into draft prompt
    - Accept optional `store` param in `__init__` (use TYPE_CHECKING to avoid circular import)
    - Add `_get_gold_examples()` helper that fetches up to 3 gold comments from store
    - Insert gold examples section in `draft()` prompt before "What NOT to write" section
    - Update monitor.py to pass store when creating CommentDrafter: `CommentDrafter(context_path=context_path, store=store)`

15. `backend/intent/store.py` + `backend/intent/evolution.py` — Gold in evolution data
    - In `get_evolution_data()`: add gold_comments query and include in return dict
    - In evolution.py `_generate_learnings()` prompt: add GOLD COMMENTS section

**Frontend — Settings & Tracking:**

16. `frontend/src/lib/api.ts` — Add `getSettings()`, `updateSettings({reddit_username})` functions

17. `frontend/src/lib/types.ts` — Add tracking fields to Lead interface: `posted_comment_id`, `comment_score`, `comment_replies`, `comment_tracked_at`, `is_gold`

18. `frontend/src/app/setup/page.tsx` — Reddit username card at top of setup page
    - Small card with Input for username + Save button
    - Load on mount via `getSettings()`, save via `updateSettings()`

19. `frontend/src/components/LeadCard.tsx` — Tracking status on approved leads
    - If `posted_comment_id` exists: green badge "↑3 pts, 1 reply"
    - If no `posted_comment_id` on approved lead: "Tracking..." with spinner
    - If `is_gold`: gold Trophy badge

## Implementation Order

1. **Phase 1** (steps 6-10): Backend foundation — models, store, settings table, settings router
2. **Phase 2** (steps 1-5): AI Refinement — refine method, endpoint, frontend UI
3. **Phase 3** (steps 11-15): Comment Tracking — reddit client, tracker, gold loop
4. **Phase 4** (steps 16-19): Frontend tracking — settings UI, tracking display

## Key Files to Read Before Modifying

- `backend/intent/models.py` — Lead model, all enums
- `backend/intent/store.py` — LeadStore class, all DB operations
- `backend/intent/responder.py` — CommentDrafter class with draft() method and full prompt
- `backend/intent/reddit.py` — RedditClient class, public API fetching
- `backend/intent/monitor.py` — RedditMonitor.run() orchestration
- `backend/intent/scheduler.py` — APScheduler setup, _monitor global
- `backend/intent/evolution.py` — Learning loop, _generate_learnings prompt
- `backend/main.py` — FastAPI app, lifespan, router registration
- `backend/routers/leads.py` — Lead CRUD endpoints
- `frontend/src/components/LeadCard.tsx` — Main lead UI component
- `frontend/src/lib/api.ts` — All API calls
- `frontend/src/lib/types.ts` — TypeScript interfaces
- `frontend/src/app/setup/page.tsx` — Setup/settings page

## Key Patterns to Follow

- **Store singleton**: Routers use module-level `_store` initialized via `init_store()` from main.py lifespan
- **Gemini client**: Module-level `_client` from env var, config objects as module constants
- **SQLite**: `_get_conn()` per call, WAL mode, `CREATE TABLE IF NOT EXISTS`
- **Migrations**: `ALTER TABLE ADD COLUMN` in try/except for idempotency
- **Frontend API**: `fetchAPI<T>(path, options)` wrapper in api.ts
- **Components**: shadcn/ui (Button, Input, Badge, Card), Lucide icons, Tailwind classes

## Important Notes

- The backend is currently running. After making changes, the user will need to restart it.
- The frontend uses Next.js with `npm run dev` on port 3000, backend is uvicorn on port 8000.
- The user's Reddit username is `Sorry_Dot_9879` (for testing tracking).
- The Gemini model for comment drafting is `gemini-3-flash-preview`.
- The Gemini model for evolution is `gemini-3-pro-preview`.
- Do NOT add unnecessary comments, docstrings, or type annotations to code you didn't change.
- Keep voice rules in the refine prompt consistent with the existing draft() prompt in responder.py.
