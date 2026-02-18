"""Tests for SQLite store."""

import os
import tempfile

import pytest

from backend.intent.models import (
    BusinessContext,
    IntentType,
    Lead,
    LeadStatus,
    MonitorRun,
    RunStatus,
)
from backend.intent.store import LeadStore


@pytest.fixture
def store(tmp_path):
    """Create a store with a temporary database."""
    db_path = str(tmp_path / "test_leads.db")
    return LeadStore(db_path=db_path)


@pytest.fixture
def sample_lead():
    return Lead(
        post_id="reddit_abc123",
        post_url="https://reddit.com/r/personalfinance/comments/abc123",
        post_title="Looking for a budgeting app",
        post_content="I need help tracking my expenses. Any recommendations?",
        subreddit="personalfinance",
        author="testuser",
        reddit_score=42,
        created_utc=1707600000.0,
        num_comments=15,
        intent_score=0.85,
        intent_type=IntentType.EXPLICIT_ASK,
        intent_reasoning="User explicitly asking for app recommendations",
        matched_problems=["expense tracking", "budgeting"],
        draft_comment="Have you tried checking out BudgetApp? It handles expense tracking well.",
        found_by_query="budgeting app",
        monitor_run_id="run_001",
    )


# ─── Lead Tests ───────────────────────────────────────────────────────────────


def test_save_and_get_lead(store, sample_lead):
    assert store.save_lead(sample_lead) is True
    retrieved = store.get_lead(sample_lead.id)
    assert retrieved is not None
    assert retrieved.post_id == "reddit_abc123"
    assert retrieved.intent_score == 0.85
    assert retrieved.intent_type == IntentType.EXPLICIT_ASK
    assert retrieved.matched_problems == ["expense tracking", "budgeting"]


def test_dedup_by_post_id(store, sample_lead):
    """Saving same post_id twice should be ignored (dedup)."""
    assert store.save_lead(sample_lead) is True

    # Create a different Lead object with same post_id
    dupe = Lead(
        post_id="reddit_abc123",  # Same post_id
        post_url="https://reddit.com/r/different/comments/abc123",
        post_title="Different title",
        subreddit="different",
        intent_score=0.99,
        intent_type=IntentType.COMPETITOR_DISSATISFACTION,
    )
    # Should be ignored due to UNIQUE constraint on post_id
    result = store.save_lead(dupe)
    # The INSERT OR IGNORE means it silently skips

    leads = store.list_leads()
    assert len(leads) == 1
    assert leads[0].subreddit == "personalfinance"  # Original, not dupe


def test_list_leads_filters(store, sample_lead):
    store.save_lead(sample_lead)

    # Create a second lead with different status
    lead2 = Lead(
        post_id="reddit_xyz789",
        post_url="https://reddit.com/r/budgeting/xyz789",
        post_title="Mint alternatives?",
        subreddit="budgeting",
        intent_score=0.72,
        intent_type=IntentType.COMPETITOR_DISSATISFACTION,
        status=LeadStatus.APPROVED,
    )
    store.save_lead(lead2)

    # All leads
    all_leads = store.list_leads()
    assert len(all_leads) == 2

    # Filter by status
    new_leads = store.list_leads(status=LeadStatus.NEW)
    assert len(new_leads) == 1
    assert new_leads[0].post_id == "reddit_abc123"

    # Filter by subreddit
    budgeting_leads = store.list_leads(subreddit="budgeting")
    assert len(budgeting_leads) == 1

    # Filter by min score
    high_score = store.list_leads(min_score=0.80)
    assert len(high_score) == 1
    assert high_score[0].intent_score == 0.85


def test_update_lead_status(store, sample_lead):
    store.save_lead(sample_lead)
    assert store.update_lead_status(sample_lead.id, LeadStatus.APPROVED)

    lead = store.get_lead(sample_lead.id)
    assert lead.status == LeadStatus.APPROVED


def test_update_nonexistent_lead(store):
    assert store.update_lead_status("nonexistent", LeadStatus.DISMISSED) is False


def test_lead_stats(store, sample_lead):
    store.save_lead(sample_lead)

    lead2 = Lead(
        post_id="reddit_xyz",
        post_url="https://reddit.com/r/budgeting/xyz",
        post_title="Test",
        subreddit="budgeting",
        intent_score=0.70,
        intent_type=IntentType.PROBLEM_EXPRESSION,
        status=LeadStatus.APPROVED,
    )
    store.save_lead(lead2)

    stats = store.get_lead_stats()
    assert stats["total"] == 2
    assert stats["new"] == 1
    assert stats["approved"] == 1
    assert stats["avg_intent_score"] > 0
    assert len(stats["top_subreddits"]) == 2


def test_has_seen_post(store, sample_lead):
    assert store.has_seen_post("reddit_abc123") is False
    store.save_lead(sample_lead)
    assert store.has_seen_post("reddit_abc123") is True


# ─── Monitor Run Tests ────────────────────────────────────────────────────────


def test_save_and_list_runs(store):
    run = MonitorRun(
        queries_used=["budgeting app", "mint alternative"],
        subreddits_scanned=["personalfinance"],
        posts_scanned=50,
        new_posts_found=12,
        leads_found=3,
    )
    store.save_run(run)

    runs = store.list_runs()
    assert len(runs) == 1
    assert runs[0].posts_scanned == 50
    assert runs[0].leads_found == 3
    assert "budgeting app" in runs[0].queries_used


def test_update_run(store):
    run = MonitorRun()
    store.save_run(run)

    # Update with completion
    run.status = RunStatus.COMPLETED
    run.completed_at = "2026-02-11T10:00:00Z"
    run.leads_found = 5
    store.save_run(run)

    runs = store.list_runs()
    assert len(runs) == 1
    assert runs[0].status == RunStatus.COMPLETED
    assert runs[0].leads_found == 5


# ─── Business Context Tests ──────────────────────────────────────────────────


def test_save_and_get_business_context(store):
    ctx = BusinessContext(
        name="BudgetBuddy",
        description="AI budgeting app for millennials",
        problems_solved=["expense tracking", "overspending"],
        competitors=["Mint", "YNAB"],
        target_audience="millennials who overspend",
    )
    store.save_business_context(ctx)

    retrieved = store.get_business_context()
    assert retrieved is not None
    assert retrieved.name == "BudgetBuddy"
    assert retrieved.problems_solved == ["expense tracking", "overspending"]
    assert retrieved.competitors == ["Mint", "YNAB"]


def test_business_context_overwrite(store):
    """Saving twice should overwrite (single row)."""
    ctx1 = BusinessContext(name="V1", description="First version")
    store.save_business_context(ctx1)

    ctx2 = BusinessContext(name="V2", description="Second version")
    store.save_business_context(ctx2)

    retrieved = store.get_business_context()
    assert retrieved.name == "V2"


def test_no_business_context(store):
    assert store.get_business_context() is None
