# Reddit Intent Engine

An AI-powered system that monitors Reddit for high-intent posts matching your business, scores them for buying intent, drafts contextual comments, and learns over time.

---

## What It Does

1. **You describe your business** — name, problems you solve, competitors, target audience
2. **The engine generates search queries and discovers subreddits** using Gemini AI
3. **Every 30 minutes** (or on demand), it scans Reddit for posts from people who need your product
4. **AI scores each post** for buying intent (0-1) and categorizes the intent type
5. **AI drafts a natural comment** matching the subreddit culture and your tone
6. **You review, refine, and approve** — then post the comment on Reddit yourself
7. **The engine tracks your comment's engagement** (upvotes, replies) and learns what works
8. **Over time**, queries, subreddits, and drafts improve automatically through a learning loop

---

## Stack

| Layer | Tech |
|-------|------|
| Backend | FastAPI (Python 3.13), SQLite, APScheduler |
| Frontend | Next.js 16, React 19, Tailwind, shadcn/ui |
| AI | Google Gemini (Flash for scoring, Pro for evolution) |
| Data Source | Reddit public JSON API (no auth required) |
| Deployment | Docker Compose, Caddy (reverse proxy + auto-SSL) |

---

## Setup Guide

### 1. Clone and configure

```bash
git clone <repo-url>
cd reddit-intent-engine
```

Create `backend/.env`:

```env
GEMINI_API_KEY=your_google_genai_api_key
AUTH_PASSWORD=your_dashboard_password
```

### 2. Run locally (development)

**Backend:**

```bash
python -m venv venv
source venv/bin/activate
pip install -r backend/requirements.txt
uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```

**Frontend:**

```bash
cd frontend
npm install
npm run dev
```

Dashboard at `http://localhost:3000`. Login with your `AUTH_PASSWORD`.

### 3. Deploy with Docker

Create `.env.production`:

```env
GEMINI_API_KEY=your_key
AUTH_PASSWORD=your_password
CORS_ORIGINS=["https://yourdomain.com"]
MONITOR_INTERVAL_MINUTES=30
```

```bash
docker compose build
docker compose up -d
```

Backend runs on `:8003`, frontend on `:3010`. Add a reverse proxy (Caddy/nginx) to route:
- `yourdomain.com/api/*` → `localhost:8003`
- `yourdomain.com/*` → `localhost:3010`

### 4. First-time setup in the UI

1. Login at your domain
2. Go to **Setup** page
3. Either paste your website URL (auto-extracts business info) or fill in manually
4. Click **Start Engine** — generates queries and discovers subreddits (~30s)
5. Review the generated strategy, then go to the dashboard

---

## How to Use (Daily Workflow)

### Finding Leads

- **Auto mode**: Toggle "Auto: ON" on the dashboard — runs every 30 minutes
- **Manual mode**: Click "Run Now" to trigger an immediate scan
- Each run: searches Reddit → deduplicates → scores posts with AI → drafts comments

### Managing Leads

Each lead card shows:
- **Intent score** (color-coded: green ≥80%, yellow ≥60%)
- **Intent type**: Explicit Ask, Problem Expression, Competitor Dissatisfaction, General Discussion
- **Matched problems**: Which of your business problems this post relates to
- **AI reasoning**: Why this post scored high
- **Draft comment**: Ready-to-post response

**Actions:**
- **Approve & Copy** — marks the lead as approved and copies the comment to clipboard
- **Open** — opens the Reddit post in a new tab
- **Dismiss** — rejects the lead (helps the AI learn what's a false positive)
- **Refine** — give feedback like "make it shorter" or "add a question at the end" and AI rewrites

### Comment Tracking

If you set your Reddit username in Settings:
- After you approve a lead and post the comment on Reddit, the engine periodically checks for your comment
- Tracks upvotes, replies, and marks high-performers as "Gold" (≥3 upvotes or ≥1 reply)
- Gold comments become few-shot examples for future comment drafts

### Strategy Page

Monitor the engine's performance:
- **Queries tab**: See which search queries find the most leads, their scores and tiers
- **Subreddits tab**: See which communities have the highest lead density
- **Context tab**: View the AI's accumulated learnings about language patterns, false positives, and scoring adjustments

---

## How the Intelligence Works

### Tier System

Everything (queries and subreddits) moves through tiers based on performance:

| Tier | Meaning | Run Frequency |
|------|---------|---------------|
| **Core** | Proven performers | Every run |
| **Explore** | Being tested | Every 2nd-3rd run (rotating batches) |
| **Probation** | Underperforming | Every 5th run (rotating batches) |
| **Retired** | Dropped | Never |

### Scoring

**Queries** scored on: lead quality (40%), yield rate (35%), freshness (25%)
**Subreddits** scored on: lead density (35%), lead quality (25%), activity (15%), freshness (25%)

Scores determine tier placement. Items need real evidence (actual leads found) to reach Core tier.

### Evolution Loop

Every 3 runs (or when significant leads are found), the engine:
1. **Updates learnings** — analyzes top leads, dismissed leads, and query performance via Gemini Pro
2. **Generates new queries** — extracts emotional language patterns from high-scoring leads
3. **Discovers subreddits** — finds new communities mentioned in lead content

This means the engine gets smarter over time without manual intervention.

---

## Running Locally When VPS is Blocked

Reddit blocks some datacenter IPs (403 Forbidden). If this happens:

1. **Stop the scheduler on the VPS:**
   ```
   POST /api/monitor/scheduler  {"action": "stop"}
   ```

2. **Run the monitor locally:**
   ```bash
   source venv/bin/activate
   python -c "
   import asyncio
   from backend.intent.monitor import RedditMonitor
   from backend.intent.store import LeadStore
   from backend.config import settings
   async def run():
       store = LeadStore(db_path=settings.db_path)
       monitor = RedditMonitor(store=store, strategy_path=settings.strategy_path, context_path=settings.context_path, rate_limit_delay=settings.reddit_rate_limit_delay)
       result = await monitor.run()
       print(f'Scanned: {result.posts_scanned}, New: {result.new_posts_found}, Leads: {result.leads_found}')
   asyncio.run(run())
   "
   ```

3. **Sync data to VPS:**
   ```bash
   rsync -avz backend/data/ ubuntu@YOUR_VPS_IP:~/reddit-intent-engine/backend/data/
   ```

The dashboard on the VPS will show the new leads immediately.

---

## Data & Persistence

All persistent data lives in `backend/data/`:

| File | Purpose |
|------|---------|
| `leads.db` | SQLite database — all leads, runs, settings, business context |
| `strategy.json` | Query/subreddit scores, tiers, seen post IDs, run history |
| `context.md` | Business context + AI learnings (used as prompt for scoring/drafting) |

Back up this directory to preserve all state.

---

## Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `GEMINI_API_KEY` | Yes | — | Google Gemini API key |
| `AUTH_PASSWORD` | Yes | `changeme` | Dashboard login password |
| `CORS_ORIGINS` | No | `["http://localhost:3000"]` | Allowed origins (JSON array) |
| `MONITOR_INTERVAL_MINUTES` | No | `30` | Minutes between automatic runs |
| `DEBUG` | No | `false` | Debug mode |
| `REDDIT_RATE_LIMIT_DELAY` | No | `6.0` | Seconds between Reddit API calls |

---

## API Reference

All endpoints require `Authorization: Bearer <token>` header (except login).

### Auth
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/auth/login` | Login with password, returns token |

### Business
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/business` | Set business context + run warmup |
| GET | `/api/business` | Get current business context |
| POST | `/api/business/scrape` | Scrape a URL for business info |

### Leads
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/leads` | List leads (filter: status, subreddit, min_score) |
| GET | `/api/leads/stats` | Dashboard stats |
| GET | `/api/leads/{id}` | Get single lead |
| PATCH | `/api/leads/{id}` | Update status or draft comment |
| POST | `/api/leads/{id}/refine` | AI-refine comment with feedback |

### Monitor
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/monitor/run` | Trigger immediate scan |
| GET | `/api/monitor/runs` | List past runs |
| GET | `/api/monitor/status` | Scheduler status + next run time |
| POST | `/api/monitor/scheduler` | Start/stop scheduler |

### Strategy
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/strategy` | Full strategy with query/subreddit metrics |
| GET | `/api/strategy/context` | Raw context.md content |

### Settings
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/settings` | Get Reddit username |
| POST | `/api/settings` | Update Reddit username |

### Health
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/health` | Health check (no auth needed) |

---

## Current Deployment (Vohuma)

- **URL**: `https://admin.vohuma.com`
- **VPS**: `148.113.203.68` (OVH)
- **Backend**: Docker container on port `8003`
- **Frontend**: Docker container on port `3010`
- **Reverse proxy**: Caddy (auto-SSL)
- **Scheduler**: OFF (Reddit blocks VPS IP — run locally and sync)
- **Data volume**: `~/reddit-intent-engine/backend/data/`