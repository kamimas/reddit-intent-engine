"""Tests for data models."""

import pytest
from backend.intent.models import (
    BusinessContext,
    IntentType,
    Lead,
    LeadScore,
    LeadStatus,
    MonitorRun,
    QueryStats,
    QuerySource,
    RunStatus,
    ScoringConfig,
    StrategyState,
    SubredditStats,
    Tier,
)


def test_business_context_defaults():
    ctx = BusinessContext(name="TestApp", description="A test app")
    assert ctx.name == "TestApp"
    assert ctx.tone == "helpful, casual, not salesy"
    assert ctx.problems_solved == []
    assert ctx.created_at is not None


def test_lead_score_validation():
    score = LeadScore(
        intent_score=0.85,
        intent_type=IntentType.EXPLICIT_ASK,
        reasoning="User explicitly asking for recommendations",
        matched_problems=["expense tracking"],
    )
    assert score.intent_score == 0.85
    assert score.intent_type == IntentType.EXPLICIT_ASK


def test_lead_score_out_of_range():
    with pytest.raises(Exception):
        LeadScore(
            intent_score=1.5,  # Out of range
            intent_type=IntentType.EXPLICIT_ASK,
            reasoning="test",
        )


def test_lead_creation():
    lead = Lead(
        post_id="abc123",
        post_url="https://reddit.com/r/test/abc123",
        post_title="Looking for a budgeting app",
        subreddit="personalfinance",
        intent_score=0.82,
        intent_type=IntentType.EXPLICIT_ASK,
    )
    assert lead.id  # Auto-generated UUID
    assert lead.status == LeadStatus.NEW
    assert lead.draft_comment == ""
    assert lead.found_at is not None


def test_query_stats_defaults():
    q = QueryStats(query="budgeting app")
    assert q.tier == Tier.EXPLORE
    assert q.score == 0.35
    assert q.times_run == 0
    assert q.source == QuerySource.LLM_GENERATED


def test_subreddit_stats_defaults():
    s = SubredditStats(name="personalfinance")
    assert s.tier == Tier.EXPLORE
    assert s.times_scanned == 0
    assert s.lead_density == 0.0


def test_monitor_run_defaults():
    run = MonitorRun()
    assert run.status == RunStatus.RUNNING
    assert run.posts_scanned == 0
    assert run.id  # Auto-generated


def test_strategy_state_roundtrip():
    """Verify strategy state serializes and deserializes correctly."""
    state = StrategyState(
        queries=[
            QueryStats(query="budgeting app", times_run=5, total_leads_found=3),
            QueryStats(query="mint alternative", tier=Tier.CORE, score=0.75),
        ],
        subreddits=[
            SubredditStats(name="personalfinance", tier=Tier.CORE),
        ],
    )

    # Serialize to JSON and back
    json_str = state.model_dump_json()
    restored = StrategyState.model_validate_json(json_str)

    assert len(restored.queries) == 2
    assert restored.queries[0].query == "budgeting app"
    assert restored.queries[0].times_run == 5
    assert restored.queries[1].tier == Tier.CORE
    assert restored.subreddits[0].name == "personalfinance"


def test_scoring_config_defaults():
    config = ScoringConfig()
    assert config.lead_intent_threshold == 0.60
    assert config.freshness_lambda == 0.05
    assert config.query_weight_quality + config.query_weight_yield + config.query_weight_freshness == 1.0
    assert (
        config.sub_weight_density + config.sub_weight_quality
        + config.sub_weight_activity + config.sub_weight_freshness
    ) == 1.0
