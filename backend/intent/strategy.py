"""
Deterministic scoring engine for queries and subreddits.

No LLM calls — pure math. Updates strategy.json after each monitoring run.

Scoring formulas:

Query:
    Score = 0.40 * Quality + 0.35 * YieldRate + 0.25 * Freshness + ColdStartBonus
    Quality     = avg_intent * 0.7 + explicit_ratio * 0.3
    YieldRate   = min(1.0, leads_per_day / baseline)
    Freshness   = exp(-lambda * days_since_last_lead)
    ColdStart   = 0.08 * (1 - runs/5) if runs < 5

Subreddit:
    Score = 0.35 * Density + 0.25 * Quality + 0.15 * Activity + 0.25 * Freshness + ColdStartBonus
    Density     = min(1.0, lead_density / target)
    Quality     = avg_intent * 0.7 + max_intent * 0.3
    Activity    = sigmoid(posts_per_day, midpoint=10)
    Freshness   = exp(-lambda * days_since_last_lead)
    ColdStart   = 0.05 * (1 - scans/5) if scans < 5
"""

from __future__ import annotations

import json
import logging
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from backend.intent.models import (
    IntentType,
    LeadScore,
    QueryStats,
    RunHistoryEntry,
    ScoringConfig,
    StrategyState,
    SubredditStats,
    Tier,
)

logger = logging.getLogger(__name__)


# ─── Query Scoring ────────────────────────────────────────────────────────────


def score_query(q: QueryStats, config: ScoringConfig, now: datetime) -> float:
    """
    Compute a 0-1 quality score for a search query.

    Balances: lead quality, yield rate, freshness, and cold-start bonus.
    """
    # Quality signal
    quality = 0.0
    if q.total_leads_found > 0:
        total_intent = (
            q.intent_type_distribution.explicit_ask
            + q.intent_type_distribution.competitor_dissatisfaction
        )
        explicit_ratio = total_intent / max(1, q.total_leads_found)
        quality = q.avg_intent_score * 0.7 + explicit_ratio * 0.3

    # Yield rate (time-aware)
    days_active = _days_since(q.created_at, now)
    if q.times_run < 3 and days_active < 1:
        # Very new query — use per-run rate with looser baseline
        leads_per_day = q.total_leads_found / max(1, q.times_run)
        baseline = 0.3
    else:
        leads_per_day = q.total_leads_found / max(1, days_active)
        baseline = config.yield_baseline
    yield_rate = min(1.0, leads_per_day / baseline)

    # Freshness
    freshness = _freshness_signal(q.last_lead_found_at, q.created_at, config.freshness_lambda, now)

    # Cold start bonus (reduced to prevent unproven queries from scoring too high)
    cold_start = 0.0
    if q.times_run < 5:
        cold_start = 0.08 * (1 - q.times_run / 5)

    score = (
        config.query_weight_quality * quality
        + config.query_weight_yield * yield_rate
        + config.query_weight_freshness * freshness
        + cold_start
    )

    return round(min(1.0, max(0.0, score)), 4)


def assign_query_tier(score: float, q: QueryStats, config: ScoringConfig, now: datetime) -> Tier:
    """
    Assign tier based on score, with anti-retirement rules.
    """
    # Anti-retirement: can't retire until 5+ runs
    if q.times_run < 5:
        if score >= config.query_tier_core:
            return Tier.CORE
        return Tier.EXPLORE  # Minimum explore during trial period

    # Anti-retirement: explicit-intent lead found → floor of probation for 30 days
    if q.best_lead_ever_at:
        days_since_best = _days_since(q.best_lead_ever_at, now)
        if days_since_best < 30:
            # Floor at probation (0.15 effective)
            if score < config.query_tier_probation:
                return Tier.PROBATION

    # Anti-retirement: user-provided queries get floor for 14 days
    from backend.intent.models import QuerySource
    if q.source == QuerySource.USER_PROVIDED:
        days_active = _days_since(q.created_at, now)
        if days_active < 14 and score < config.query_tier_probation:
            return Tier.PROBATION

    # Normal tier assignment
    if score >= config.query_tier_core:
        return Tier.CORE
    if score >= config.query_tier_explore:
        return Tier.EXPLORE
    if score >= config.query_tier_probation:
        return Tier.PROBATION
    return Tier.RETIRED


# ─── Subreddit Scoring ────────────────────────────────────────────────────────


def score_subreddit(s: SubredditStats, config: ScoringConfig, now: datetime) -> float:
    """
    Compute a 0-1 quality score for a monitored subreddit.
    """
    # Density signal
    density_val = s.lead_density if s.total_posts_scanned > 0 else 0.0
    density = min(1.0, density_val / config.density_target)

    # Quality signal
    quality = 0.0
    if s.total_leads_found > 0:
        quality = s.avg_intent_score * 0.7 + s.max_intent_score * 0.3

    # Activity signal (sigmoid)
    if s.times_scanned < 3:
        activity = 0.5  # Neutral until we have enough data
    else:
        activity = _sigmoid(s.posting_frequency, midpoint=10, steepness=0.3)

    # Freshness
    freshness = _freshness_signal(s.last_lead_found_at, s.created_at, config.freshness_lambda, now)

    # Cold start bonus (reduced to prevent irrelevant subs from inflating into core)
    cold_start = 0.0
    if s.times_scanned < 5:
        cold_start = 0.05 * (1 - s.times_scanned / 5)

    score = (
        config.sub_weight_density * density
        + config.sub_weight_quality * quality
        + config.sub_weight_activity * activity
        + config.sub_weight_freshness * freshness
        + cold_start
    )

    return round(min(1.0, max(0.0, score)), 4)


def assign_subreddit_tier(
    score: float, s: SubredditStats, config: ScoringConfig, now: datetime
) -> Tier:
    """Assign tier with anti-retirement rules."""
    # Can't retire until 5+ scans
    if s.times_scanned < 5:
        # Require at least 1 lead to reach core — prevents noise subs from promoting
        if score >= config.sub_tier_core and s.total_leads_found > 0:
            return Tier.CORE
        return Tier.EXPLORE

    # Anti-retirement: if ever had >1% density, floor at probation for 30 days
    if s.best_density_at and s.best_density_ever >= 0.01:
        days_since = _days_since(s.best_density_at, now)
        if days_since < 30 and score < config.sub_tier_probation:
            return Tier.PROBATION

    # Normal assignment
    if score >= config.sub_tier_core:
        return Tier.CORE
    if score >= config.sub_tier_explore:
        return Tier.EXPLORE
    if score >= config.sub_tier_probation:
        return Tier.PROBATION
    return Tier.RETIRED


# ─── Post-Run Update ─────────────────────────────────────────────────────────


def update_query_stats_after_run(
    q: QueryStats,
    posts_scanned: int,
    leads: list[LeadScore],
    now: datetime,
) -> None:
    """
    Update a query's stats after a monitoring run. Mutates in place.

    Args:
        q: The query stats to update
        posts_scanned: How many posts this query returned
        leads: LeadScore objects for posts that passed the intent threshold
        now: Current time
    """
    q.times_run += 1
    q.total_posts_scanned += posts_scanned
    q.last_run_at = now.isoformat()

    if leads:
        q.total_leads_found += len(leads)
        q.last_lead_found_at = now.isoformat()

        # Update avg and max intent
        all_scores = [l.intent_score for l in leads]
        new_max = max(all_scores)
        if new_max > q.max_intent_score:
            q.max_intent_score = new_max

        # Running average
        old_total = q.avg_intent_score * (q.total_leads_found - len(leads))
        new_total = old_total + sum(all_scores)
        q.avg_intent_score = round(new_total / q.total_leads_found, 4)

        # Update intent type distribution
        for lead in leads:
            if lead.intent_type == IntentType.EXPLICIT_ASK:
                q.intent_type_distribution.explicit_ask += 1
                # Track best explicit lead
                if lead.intent_score > 0.8:
                    q.best_lead_ever_at = now.isoformat()
            elif lead.intent_type == IntentType.PROBLEM_EXPRESSION:
                q.intent_type_distribution.problem_expression += 1
            elif lead.intent_type == IntentType.COMPETITOR_DISSATISFACTION:
                q.intent_type_distribution.competitor_dissatisfaction += 1
            else:
                q.intent_type_distribution.general_discussion += 1


def update_subreddit_stats_after_run(
    s: SubredditStats,
    posts_scanned: int,
    leads: list[LeadScore],
    estimated_posting_freq: Optional[float],
    now: datetime,
) -> None:
    """Update a subreddit's stats after a monitoring run. Mutates in place."""
    s.times_scanned += 1
    s.total_posts_scanned += posts_scanned
    s.last_scanned_at = now.isoformat()

    if estimated_posting_freq is not None:
        # Exponential moving average for posting frequency
        if s.posting_frequency == 0:
            s.posting_frequency = estimated_posting_freq
        else:
            s.posting_frequency = round(0.7 * s.posting_frequency + 0.3 * estimated_posting_freq, 2)

    # Update lead density
    if s.total_posts_scanned > 0:
        s.lead_density = round(s.total_leads_found / s.total_posts_scanned, 6)
        if s.lead_density > s.best_density_ever:
            s.best_density_ever = s.lead_density
            s.best_density_at = now.isoformat()

    if leads:
        s.total_leads_found += len(leads)
        s.last_lead_found_at = now.isoformat()

        all_scores = [l.intent_score for l in leads]
        new_max = max(all_scores)
        if new_max > s.max_intent_score:
            s.max_intent_score = new_max

        old_total = s.avg_intent_score * (s.total_leads_found - len(leads))
        new_total = old_total + sum(all_scores)
        s.avg_intent_score = round(new_total / s.total_leads_found, 4)

        # Recalculate density after adding new leads
        s.lead_density = round(s.total_leads_found / s.total_posts_scanned, 6)
        if s.lead_density > s.best_density_ever:
            s.best_density_ever = s.lead_density
            s.best_density_at = now.isoformat()


# ─── Strategy State I/O ──────────────────────────────────────────────────────


def load_strategy(path: str) -> StrategyState:
    """Load strategy.json. Returns empty state if file doesn't exist."""
    p = Path(path)
    if not p.exists():
        logger.info("No strategy.json found, creating empty state")
        return StrategyState()

    try:
        data = p.read_text()
        return StrategyState.model_validate_json(data)
    except Exception as e:
        logger.error(f"Failed to load strategy.json: {e}")
        return StrategyState()


def save_strategy(state: StrategyState, path: str) -> None:
    """Save strategy.json to disk."""
    state.updated_at = datetime.now(timezone.utc).isoformat()
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(state.model_dump_json(indent=2))
    logger.info(f"Strategy saved: {len(state.queries)} queries, {len(state.subreddits)} subreddits")


def recalculate_all_scores(state: StrategyState, now: Optional[datetime] = None) -> None:
    """Recalculate scores and tiers for all queries and subreddits. Mutates in place."""
    if now is None:
        now = datetime.now(timezone.utc)

    config = state.scoring_config

    for q in state.queries:
        q.score = score_query(q, config, now)
        q.tier = assign_query_tier(q.score, q, config, now)

    for s in state.subreddits:
        s.score = score_subreddit(s, config, now)
        s.tier = assign_subreddit_tier(s.score, s, config, now)


# ─── Scheduler: Pick Work for a Run ──────────────────────────────────────────


def select_work(state: StrategyState) -> tuple[list[str], list[str]]:
    """
    Decide which queries and subreddits to run this cycle.

    Core: every run.
    Explore: rotate a batch each run (cycle through all explore items over 2-3 runs).
    Probation: rotate a batch each run (cycle through all over 5 runs).
    """
    run_number = state.total_runs
    queries_to_run = []
    subs_to_scan = []

    # Collect by tier
    explore_queries = [q.query for q in state.queries if q.tier == Tier.EXPLORE]
    probation_queries = [q.query for q in state.queries if q.tier == Tier.PROBATION]
    explore_subs = [s.name for s in state.subreddits if s.tier == Tier.EXPLORE]
    probation_subs = [s.name for s in state.subreddits if s.tier == Tier.PROBATION]

    for q in state.queries:
        if q.tier == Tier.CORE:
            queries_to_run.append(q.query)

    for s in state.subreddits:
        if s.tier == Tier.CORE:
            subs_to_scan.append(s.name)

    # Rotate explore queries: split into 2 batches, alternate each run
    if explore_queries:
        batch_size = max(1, (len(explore_queries) + 1) // 2)
        batch_index = run_number % 2
        start = batch_index * batch_size
        queries_to_run.extend(explore_queries[start:start + batch_size])

    # Rotate explore subreddits: split into 3 batches, rotate each run
    if explore_subs:
        batch_size = max(1, (len(explore_subs) + 2) // 3)
        batch_index = run_number % 3
        start = batch_index * batch_size
        subs_to_scan.extend(explore_subs[start:start + batch_size])

    # Rotate probation queries: split into 5 batches
    if probation_queries:
        batch_size = max(1, (len(probation_queries) + 4) // 5)
        batch_index = run_number % 5
        start = batch_index * batch_size
        queries_to_run.extend(probation_queries[start:start + batch_size])

    # Rotate probation subreddits: split into 5 batches
    if probation_subs:
        batch_size = max(1, (len(probation_subs) + 4) // 5)
        batch_index = run_number % 5
        start = batch_index * batch_size
        subs_to_scan.extend(probation_subs[start:start + batch_size])

    return queries_to_run, subs_to_scan


# ─── Helpers ──────────────────────────────────────────────────────────────────


def _days_since(iso_timestamp: Optional[str], now: datetime) -> float:
    """Days between an ISO timestamp and now."""
    if not iso_timestamp:
        return 999.0  # Large number = "a long time ago"
    try:
        then = datetime.fromisoformat(iso_timestamp)
        if then.tzinfo is None:
            then = then.replace(tzinfo=timezone.utc)
        delta = now - then
        return max(0.0, delta.total_seconds() / 86400)
    except Exception:
        return 999.0


def _freshness_signal(
    last_lead_at: Optional[str],
    created_at: str,
    lam: float,
    now: datetime,
) -> float:
    """Exponential decay freshness signal."""
    if last_lead_at:
        days = _days_since(last_lead_at, now)
        return math.exp(-lam * days)

    # Never found a lead — give benefit of doubt if new
    days_active = _days_since(created_at, now)
    if days_active < 7:
        return 0.5
    return 0.1


def _sigmoid(x: float, midpoint: float = 10, steepness: float = 0.3) -> float:
    """Sigmoid function for activity scoring."""
    return 1 / (1 + math.exp(-steepness * (x - midpoint)))
