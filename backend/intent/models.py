"""
Data models for the Reddit Intent Engine.

All Pydantic models used across the system:
- BusinessContext: What the user's product is and what problems it solves
- Lead: A high-intent Reddit post with score and draft comment
- LeadScore: LLM output for intent scoring
- QueryStats: Performance tracking for a search query
- SubredditStats: Performance tracking for a monitored subreddit
- MonitorRun: Record of a single monitoring cycle
- StrategyState: Full strategy.json schema
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


# ─── Enums ───────────────────────────────────────────────────────────────────


class IntentType(str, Enum):
    EXPLICIT_ASK = "explicit_ask"                       # "looking for a tool", "any recommendations"
    PROBLEM_EXPRESSION = "problem_expression"           # "struggling with", "frustrated by"
    COMPETITOR_DISSATISFACTION = "competitor_dissatisfaction"  # "switching from X", "X is too expensive"
    GENERAL_DISCUSSION = "general_discussion"           # talking about problem space, not seeking


class LeadStatus(str, Enum):
    NEW = "new"
    APPROVED = "approved"
    DISMISSED = "dismissed"
    SNOOZED = "snoozed"


class Tier(str, Enum):
    CORE = "core"
    EXPLORE = "explore"
    PROBATION = "probation"
    RETIRED = "retired"


class QuerySource(str, Enum):
    LLM_GENERATED = "llm_generated"
    USER_PROVIDED = "user_provided"
    DISCOVERED = "discovered"


class RunStatus(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


# ─── Business Context ────────────────────────────────────────────────────────


class BusinessContext(BaseModel):
    """User's product/business description. Stored in DB, also rendered into context.md."""
    name: str = Field(..., description="Business/product name")
    description: str = Field(..., description="What the product does, in 1-2 sentences")
    problems_solved: list[str] = Field(default_factory=list, description="Problems the product solves")
    competitors: list[str] = Field(default_factory=list, description="Known competitor names")
    target_audience: str = Field(default="", description="Who the product is for")
    tone: str = Field(default="helpful, casual, not salesy", description="Comment tone guidelines")
    additional_context: str = Field(default="", description="Anything else the LLM should know")
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


# ─── Lead Scoring ─────────────────────────────────────────────────────────────


class LeadScore(BaseModel):
    """LLM output when scoring a post for buying intent."""
    intent_score: float = Field(..., ge=0.0, le=1.0, description="0-1 buying intent strength")
    intent_type: IntentType
    reasoning: str = Field(..., description="Why this score was given")
    matched_problems: list[str] = Field(default_factory=list, description="Which business problems this post maps to")


# ─── Lead ─────────────────────────────────────────────────────────────────────


class Lead(BaseModel):
    """A high-intent Reddit post surfaced to the user."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    post_id: str = Field(..., description="Reddit post ID (for dedup)")
    post_url: str
    post_title: str
    post_content: str = Field(default="", description="First ~500 chars of post body")
    subreddit: str
    author: str = Field(default="[deleted]")
    reddit_score: int = Field(default=0, description="Reddit upvote score")
    created_utc: float = Field(default=0.0, description="Reddit post timestamp")
    num_comments: int = Field(default=0)

    # Intent scoring
    intent_score: float = Field(..., ge=0.0, le=1.0)
    intent_type: IntentType
    intent_reasoning: str = Field(default="")
    matched_problems: list[str] = Field(default_factory=list)

    # Draft comments
    draft_comment: str = Field(default="")
    warmup_comment: str = Field(default="", description="Non-promotional version — no product mention")

    # Tracking
    status: LeadStatus = Field(default=LeadStatus.NEW)
    found_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    found_by_query: str = Field(default="", description="Which query or subreddit found this")
    monitor_run_id: str = Field(default="")

    # Comment tracking
    posted_comment_id: str = Field(default="")
    comment_score: int = Field(default=0)
    comment_replies: int = Field(default=0)
    comment_tracked_at: str = Field(default="")
    is_gold: bool = Field(default=False)


# ─── Reddit Post (raw, before scoring) ────────────────────────────────────────


class RedditPost(BaseModel):
    """Raw Reddit post data before intent scoring."""
    post_id: str
    title: str
    content: str = Field(default="", description="selftext or title if no body")
    author: str = Field(default="[deleted]")
    subreddit: str
    score: int = Field(default=0)
    url: str
    permalink: str
    created_utc: float = Field(default=0.0)
    num_comments: int = Field(default=0)
    found_by: str = Field(default="", description="Query string or 'subreddit_watch:{name}'")


# ─── Query Stats ──────────────────────────────────────────────────────────────


class IntentTypeDistribution(BaseModel):
    """Count of leads by intent type for a query."""
    explicit_ask: int = 0
    problem_expression: int = 0
    competitor_dissatisfaction: int = 0
    general_discussion: int = 0


class QueryStats(BaseModel):
    """Performance tracking for a single search query."""
    query: str
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    source: QuerySource = Field(default=QuerySource.LLM_GENERATED)
    tier: Tier = Field(default=Tier.EXPLORE)
    score: float = Field(default=0.35, description="Computed query quality score 0-1")

    # Stats
    times_run: int = Field(default=0)
    total_posts_scanned: int = Field(default=0)
    total_leads_found: int = Field(default=0)
    last_lead_found_at: Optional[str] = Field(default=None)
    last_run_at: Optional[str] = Field(default=None)
    avg_intent_score: float = Field(default=0.0)
    max_intent_score: float = Field(default=0.0)
    intent_type_distribution: IntentTypeDistribution = Field(default_factory=IntentTypeDistribution)

    # Anti-retirement
    best_lead_ever_at: Optional[str] = Field(default=None, description="When the best explicit-intent lead was found")


# ─── Subreddit Stats ─────────────────────────────────────────────────────────


class SubredditStats(BaseModel):
    """Performance tracking for a monitored subreddit."""
    name: str
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    source: QuerySource = Field(default=QuerySource.LLM_GENERATED)
    tier: Tier = Field(default=Tier.EXPLORE)
    score: float = Field(default=0.30, description="Computed subreddit quality score 0-1")

    # Stats
    times_scanned: int = Field(default=0)
    total_posts_scanned: int = Field(default=0)
    total_leads_found: int = Field(default=0)
    last_lead_found_at: Optional[str] = Field(default=None)
    last_scanned_at: Optional[str] = Field(default=None)
    avg_intent_score: float = Field(default=0.0)
    max_intent_score: float = Field(default=0.0)
    posting_frequency: float = Field(default=0.0, description="Estimated new posts per day")
    lead_density: float = Field(default=0.0, description="leads / posts scanned")

    # Style profile for comment drafting
    style_note: str = Field(default="", description="How people talk in this sub — slang, tone, language mix. Used by the comment drafter.")

    # Anti-retirement
    best_density_ever: float = Field(default=0.0, description="Highest lead_density ever observed")
    best_density_at: Optional[str] = Field(default=None)


# ─── Reddit Account ───────────────────────────────────────────────────────────


class AccountPhase(str, Enum):
    WARMUP = "warmup"
    ACTIVE = "active"
    SUSPENDED = "suspended"


class RedditAccount(BaseModel):
    """Track the state of a Reddit account used for posting."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    username: str
    phase: AccountPhase = Field(default=AccountPhase.WARMUP)
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    # Reddit stats (updated via tracker)
    karma: int = Field(default=0, description="Total karma as last checked")
    account_age_days: int = Field(default=0, description="Days since Reddit account creation")
    karma_updated_at: Optional[str] = Field(default=None)

    # Activity counts
    warmup_comments: int = Field(default=0, description="Non-promotional comments posted for warmup")
    promotional_comments: int = Field(default=0, description="Comments mentioning Penseum")
    total_comments: int = Field(default=0, description="All comments posted from this account")

    # Health
    last_active_at: Optional[str] = Field(default=None, description="Last comment posted")
    ban_warning: bool = Field(default=False, description="Got a warning from Reddit or automod")
    banned: bool = Field(default=False, description="Account is banned")
    banned_at: Optional[str] = Field(default=None)
    ban_reason: str = Field(default="")

    notes: str = Field(default="", description="Free-text notes about this account")


# ─── Monitor Run ──────────────────────────────────────────────────────────────


class MonitorRun(BaseModel):
    """Record of a single monitoring cycle."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    started_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    completed_at: Optional[str] = Field(default=None)
    status: RunStatus = Field(default=RunStatus.RUNNING)

    queries_used: list[str] = Field(default_factory=list)
    subreddits_scanned: list[str] = Field(default_factory=list)
    posts_scanned: int = Field(default=0)
    new_posts_found: int = Field(default=0, description="Posts not previously seen")
    leads_found: int = Field(default=0)

    error_message: Optional[str] = Field(default=None)


# ─── Strategy State (strategy.json schema) ────────────────────────────────────


class ScoringConfig(BaseModel):
    """Tunable scoring parameters."""
    # Query scoring weights
    query_weight_quality: float = 0.40
    query_weight_yield: float = 0.35
    query_weight_freshness: float = 0.25

    # Subreddit scoring weights
    sub_weight_density: float = 0.35
    sub_weight_quality: float = 0.25
    sub_weight_activity: float = 0.15
    sub_weight_freshness: float = 0.25

    # Thresholds
    lead_intent_threshold: float = 0.60
    freshness_lambda: float = 0.05       # Half-life ~14 days
    yield_baseline: float = 0.5          # 0.5 leads/day = perfect yield
    density_target: float = 0.02         # 2% lead density = perfect

    # Tier thresholds (query)
    query_tier_core: float = 0.60
    query_tier_explore: float = 0.30
    query_tier_probation: float = 0.10

    # Tier thresholds (subreddit)
    sub_tier_core: float = 0.55
    sub_tier_explore: float = 0.25
    sub_tier_probation: float = 0.08


class RunHistoryEntry(BaseModel):
    """Compact run record for strategy.json (not the full MonitorRun)."""
    run_id: str
    started_at: str
    completed_at: Optional[str] = None
    queries_used: list[str] = Field(default_factory=list)
    subreddits_scanned: list[str] = Field(default_factory=list)
    posts_scanned: int = 0
    leads_found: int = 0


class StrategyState(BaseModel):
    """Full schema for strategy.json — the system-managed scoring state."""
    version: int = Field(default=1)
    updated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    scoring_config: ScoringConfig = Field(default_factory=ScoringConfig)
    queries: list[QueryStats] = Field(default_factory=list)
    subreddits: list[SubredditStats] = Field(default_factory=list)
    run_history: list[RunHistoryEntry] = Field(default_factory=list)

    # Seen posts (set of Reddit post IDs for dedup)
    seen_post_ids: list[str] = Field(default_factory=list)

    # Metadata
    total_runs: int = Field(default=0)
    last_evolution_at: Optional[str] = Field(default=None, description="Last time context.md was rewritten by LLM")
    evolution_run_number: int = Field(default=0, description="total_runs at last evolution")
