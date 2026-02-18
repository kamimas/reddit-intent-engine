"""Tests for the deterministic scoring engine."""

import math
from datetime import datetime, timedelta, timezone

import pytest

from backend.intent.models import (
    IntentType,
    IntentTypeDistribution,
    LeadScore,
    QuerySource,
    QueryStats,
    ScoringConfig,
    StrategyState,
    SubredditStats,
    Tier,
)
from backend.intent.strategy import (
    assign_query_tier,
    assign_subreddit_tier,
    load_strategy,
    recalculate_all_scores,
    save_strategy,
    score_query,
    score_subreddit,
    select_work,
    update_query_stats_after_run,
    update_subreddit_stats_after_run,
)

NOW = datetime(2026, 2, 11, 12, 0, 0, tzinfo=timezone.utc)
ONE_DAY_AGO = (NOW - timedelta(days=1)).isoformat()
ONE_WEEK_AGO = (NOW - timedelta(days=7)).isoformat()
ONE_MONTH_AGO = (NOW - timedelta(days=30)).isoformat()
CONFIG = ScoringConfig()


# ─── Query Scoring ────────────────────────────────────────────────────────────


def test_cold_start_query_gets_bonus():
    """Brand new query with 0 leads should still get a decent score."""
    q = QueryStats(query="new query", times_run=0, created_at=NOW.isoformat())
    score = score_query(q, CONFIG, NOW)
    # Cold start bonus = 0.2, freshness = 0.5 (new, no leads)
    # Score should be > 0.2
    assert score > 0.2
    assert score < 0.5  # But not too high with no data


def test_cold_start_bonus_decays():
    """Cold start bonus should decrease as runs increase."""
    scores = []
    for runs in range(6):
        q = QueryStats(query="test", times_run=runs, created_at=ONE_WEEK_AGO)
        scores.append(score_query(q, CONFIG, NOW))

    # First few should be higher due to cold start bonus
    assert scores[0] > scores[4]
    # After 5 runs, cold start bonus is 0
    q5 = QueryStats(query="test", times_run=5, created_at=ONE_WEEK_AGO)
    q6 = QueryStats(query="test", times_run=6, created_at=ONE_WEEK_AGO)
    assert score_query(q5, CONFIG, NOW) == score_query(q6, CONFIG, NOW)


def test_high_yield_query_scores_high():
    """Query with good leads should score well."""
    q = QueryStats(
        query="budgeting app",
        created_at=ONE_WEEK_AGO,
        times_run=14,
        total_posts_scanned=300,
        total_leads_found=10,
        last_lead_found_at=ONE_DAY_AGO,
        avg_intent_score=0.82,
        max_intent_score=0.95,
        intent_type_distribution=IntentTypeDistribution(
            explicit_ask=7, problem_expression=2, competitor_dissatisfaction=1
        ),
    )
    score = score_query(q, CONFIG, NOW)
    assert score >= 0.60  # Should be core tier
    assert assign_query_tier(score, q, CONFIG, NOW) == Tier.CORE


def test_stale_query_scores_lower():
    """Query that hasn't found leads in a while should score lower."""
    q = QueryStats(
        query="old query",
        created_at=ONE_MONTH_AGO,
        times_run=60,
        total_posts_scanned=1000,
        total_leads_found=2,
        last_lead_found_at=ONE_MONTH_AGO,  # 30 days ago
        avg_intent_score=0.65,
        max_intent_score=0.70,
    )
    score = score_query(q, CONFIG, NOW)
    # Freshness should be low: exp(-0.05 * 30) ≈ 0.22
    assert score < 0.40


def test_niche_query_not_prematurely_retired():
    """A query with low volume but found real leads should survive."""
    q = QueryStats(
        query="couples budget tool",
        created_at=ONE_MONTH_AGO,
        times_run=20,
        total_posts_scanned=200,
        total_leads_found=2,
        last_lead_found_at=ONE_WEEK_AGO,
        avg_intent_score=0.88,
        max_intent_score=0.92,
        intent_type_distribution=IntentTypeDistribution(explicit_ask=2),
        best_lead_ever_at=ONE_WEEK_AGO,
    )
    score = score_query(q, CONFIG, NOW)
    tier = assign_query_tier(score, q, CONFIG, NOW)
    # Should NOT be retired — it found high-quality leads
    assert tier != Tier.RETIRED


def test_anti_retirement_trial_period():
    """Query with < 5 runs can't be retired."""
    q = QueryStats(
        query="trial query",
        created_at=NOW.isoformat(),
        times_run=2,
        total_leads_found=0,
    )
    score = score_query(q, CONFIG, NOW)
    tier = assign_query_tier(score, q, CONFIG, NOW)
    assert tier == Tier.EXPLORE  # Minimum during trial


def test_anti_retirement_user_provided():
    """User-provided query gets floor for 14 days."""
    q = QueryStats(
        query="my special query",
        created_at=ONE_WEEK_AGO,
        source=QuerySource.USER_PROVIDED,
        times_run=10,
        total_leads_found=0,
    )
    score = score_query(q, CONFIG, NOW)
    tier = assign_query_tier(score, q, CONFIG, NOW)
    assert tier >= Tier.PROBATION  # Floor at probation for 14 days


# ─── Subreddit Scoring ────────────────────────────────────────────────────────


def test_cold_start_subreddit():
    """New subreddit gets cold start bonus."""
    s = SubredditStats(name="newsubreddit", created_at=NOW.isoformat())
    score = score_subreddit(s, CONFIG, NOW)
    assert score > 0.15  # Cold start bonus
    assert assign_subreddit_tier(score, s, CONFIG, NOW) == Tier.EXPLORE


def test_high_density_subreddit_scores_high():
    """Subreddit with good lead density should score well."""
    s = SubredditStats(
        name="personalfinance",
        created_at=ONE_MONTH_AGO,
        times_scanned=30,
        total_posts_scanned=500,
        total_leads_found=15,
        last_lead_found_at=ONE_DAY_AGO,
        avg_intent_score=0.75,
        max_intent_score=0.95,
        posting_frequency=45.0,  # Active subreddit
        lead_density=0.03,  # 3% — above target of 2%
    )
    score = score_subreddit(s, CONFIG, NOW)
    assert score >= 0.55  # Core tier
    assert assign_subreddit_tier(score, s, CONFIG, NOW) == Tier.CORE


def test_dead_subreddit_penalized():
    """Subreddit with very low posting frequency should score lower."""
    s = SubredditStats(
        name="deadsubreddit",
        created_at=ONE_MONTH_AGO,
        times_scanned=10,
        total_posts_scanned=20,
        total_leads_found=1,
        posting_frequency=1.0,  # 1 post/day — very low
        lead_density=0.05,
        avg_intent_score=0.70,
        max_intent_score=0.70,
        last_lead_found_at=ONE_WEEK_AGO,
    )
    active_sub = SubredditStats(
        name="activesubreddit",
        created_at=ONE_MONTH_AGO,
        times_scanned=10,
        total_posts_scanned=200,
        total_leads_found=10,
        posting_frequency=50.0,
        lead_density=0.05,  # Same density
        avg_intent_score=0.70,
        max_intent_score=0.70,
        last_lead_found_at=ONE_WEEK_AGO,
    )
    dead_score = score_subreddit(s, CONFIG, NOW)
    active_score = score_subreddit(active_sub, CONFIG, NOW)
    assert active_score > dead_score  # Activity matters


# ─── Stats Update ─────────────────────────────────────────────────────────────


def test_update_query_stats():
    q = QueryStats(query="test")
    leads = [
        LeadScore(intent_score=0.85, intent_type=IntentType.EXPLICIT_ASK, reasoning="test"),
        LeadScore(intent_score=0.65, intent_type=IntentType.PROBLEM_EXPRESSION, reasoning="test"),
    ]
    update_query_stats_after_run(q, posts_scanned=50, leads=leads, now=NOW)

    assert q.times_run == 1
    assert q.total_posts_scanned == 50
    assert q.total_leads_found == 2
    assert q.max_intent_score == 0.85
    assert q.intent_type_distribution.explicit_ask == 1
    assert q.intent_type_distribution.problem_expression == 1
    assert q.best_lead_ever_at == NOW.isoformat()  # 0.85 > 0.8 threshold


def test_update_subreddit_stats():
    s = SubredditStats(name="testsubreddit")
    leads = [
        LeadScore(intent_score=0.90, intent_type=IntentType.EXPLICIT_ASK, reasoning="test"),
    ]
    update_subreddit_stats_after_run(s, posts_scanned=100, leads=leads, estimated_posting_freq=25.0, now=NOW)

    assert s.times_scanned == 1
    assert s.total_posts_scanned == 100
    assert s.total_leads_found == 1
    assert s.posting_frequency == 25.0
    assert s.lead_density > 0
    assert s.max_intent_score == 0.90


# ─── Strategy I/O ─────────────────────────────────────────────────────────────


def test_save_and_load_strategy(tmp_path):
    path = str(tmp_path / "strategy.json")
    state = StrategyState(
        queries=[QueryStats(query="test query", times_run=5)],
        subreddits=[SubredditStats(name="testsubreddit")],
    )
    save_strategy(state, path)
    loaded = load_strategy(path)

    assert len(loaded.queries) == 1
    assert loaded.queries[0].query == "test query"
    assert loaded.queries[0].times_run == 5
    assert len(loaded.subreddits) == 1


def test_load_missing_strategy(tmp_path):
    """Loading non-existent file returns empty state."""
    state = load_strategy(str(tmp_path / "nonexistent.json"))
    assert len(state.queries) == 0
    assert len(state.subreddits) == 0


# ─── Work Selection ──────────────────────────────────────────────────────────


def test_select_work():
    state = StrategyState(
        queries=[
            QueryStats(query="core_query", tier=Tier.CORE, times_run=10),
            QueryStats(query="explore_query", tier=Tier.EXPLORE, times_run=4),  # 4 % 2 == 0 → run
            QueryStats(query="explore_skip", tier=Tier.EXPLORE, times_run=3),  # 3 % 2 != 0 → skip
            QueryStats(query="probation_query", tier=Tier.PROBATION, times_run=10),  # 10 % 5 == 0 → run
            QueryStats(query="retired_query", tier=Tier.RETIRED, times_run=20),
        ],
        subreddits=[
            SubredditStats(name="core_sub", tier=Tier.CORE, times_scanned=10),
            SubredditStats(name="explore_sub", tier=Tier.EXPLORE, times_scanned=6),  # 6 % 3 == 0 → run
            SubredditStats(name="retired_sub", tier=Tier.RETIRED, times_scanned=20),
        ],
    )

    queries, subs = select_work(state)

    assert "core_query" in queries
    assert "explore_query" in queries
    assert "explore_skip" not in queries
    assert "probation_query" in queries
    assert "retired_query" not in queries

    assert "core_sub" in subs
    assert "explore_sub" in subs
    assert "retired_sub" not in subs


# ─── Full Recalculation ──────────────────────────────────────────────────────


def test_recalculate_all():
    state = StrategyState(
        queries=[
            QueryStats(
                query="good",
                created_at=ONE_WEEK_AGO,
                times_run=14,
                total_leads_found=8,
                last_lead_found_at=ONE_DAY_AGO,
                avg_intent_score=0.80,
                intent_type_distribution=IntentTypeDistribution(explicit_ask=6),
            ),
            QueryStats(
                query="bad",
                created_at=ONE_MONTH_AGO,
                times_run=60,
                total_leads_found=0,
            ),
        ],
        subreddits=[
            SubredditStats(
                name="good_sub",
                created_at=ONE_MONTH_AGO,
                times_scanned=30,
                total_posts_scanned=500,
                total_leads_found=10,
                lead_density=0.02,
                posting_frequency=30.0,
                avg_intent_score=0.75,
                max_intent_score=0.90,
                last_lead_found_at=ONE_DAY_AGO,
            ),
        ],
    )

    recalculate_all_scores(state, NOW)

    assert state.queries[0].tier == Tier.CORE
    assert state.queries[1].tier == Tier.RETIRED  # 60 runs, 0 leads
    assert state.subreddits[0].tier in (Tier.CORE, Tier.EXPLORE)  # Should be high
