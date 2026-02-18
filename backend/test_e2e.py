#!/usr/bin/env python3
"""
End-to-end test: Warm-up → Monitor Run → Check Leads

This hits real Reddit + real Gemini API. Run manually:
    cd reddit-intent-engine
    source venv/bin/activate
    python -m backend.test_e2e
"""

import asyncio
import json
import logging
import sys
import os
from pathlib import Path

# Load env before any imports that need it
from dotenv import load_dotenv
load_dotenv("backend/.env")

from backend.intent.models import BusinessContext
from backend.intent.warmup import generate_warmup
from backend.intent.monitor import RedditMonitor
from backend.intent.store import LeadStore
from backend.intent.strategy import load_strategy

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("e2e_test")

# Use temp directory for test data
TEST_DATA_DIR = "backend/data/test_e2e"


async def main():
    # Ensure test dir exists
    Path(TEST_DATA_DIR).mkdir(parents=True, exist_ok=True)

    db_path = f"{TEST_DATA_DIR}/test_leads.db"
    context_path = f"{TEST_DATA_DIR}/context.md"
    strategy_path = f"{TEST_DATA_DIR}/strategy.json"

    store = LeadStore(db_path=db_path)

    # ─── Phase 1: Warm-up ─────────────────────────────────────────────────
    logger.info("=" * 60)
    logger.info("PHASE 1: WARM-UP")
    logger.info("=" * 60)

    business = BusinessContext(
        name="ZenMind",
        description="AI-powered meditation app that creates personalized guided meditations using AI voice and adapts in real-time to your stress levels and mood",
        problems_solved=[
            "Generic meditation apps don't feel personal or relevant",
            "People can't stick with meditation because sessions feel repetitive",
            "Beginners don't know where to start and feel overwhelmed by options",
            "Existing apps don't adapt to your current emotional state",
        ],
        competitors=["Headspace", "Calm", "Insight Timer", "Balance"],
        target_audience="Stressed professionals (25-45) who want to start or deepen a meditation practice but find existing apps too generic or hard to stick with",
        tone="warm, empathetic, not preachy",
    )

    store.save_business_context(business)

    warmup_result = await generate_warmup(
        business=business,
        context_path=context_path,
        strategy_path=strategy_path,
        discover_subreddits=True,
    )

    logger.info(f"Warm-up result:")
    logger.info(f"  Queries: {warmup_result['queries_count']}")
    logger.info(f"  Subreddits: {warmup_result['subreddits_count']}")
    for q in warmup_result["queries"][:5]:
        logger.info(f"    Query: {q}")
    for s in warmup_result["subreddits"][:5]:
        logger.info(f"    Subreddit: r/{s}")

    # Verify files exist
    assert Path(context_path).exists(), "context.md not created"
    assert Path(strategy_path).exists(), "strategy.json not created"

    context_content = Path(context_path).read_text()
    logger.info(f"  context.md length: {len(context_content)} chars")
    assert "ZenMind" in context_content, "Business name not in context.md"

    strategy = load_strategy(strategy_path)
    assert len(strategy.queries) > 0, "No queries in strategy"
    assert len(strategy.subreddits) > 0, "No subreddits in strategy"

    logger.info("✅ WARM-UP PASSED")

    # ─── Phase 2: Monitor Run ─────────────────────────────────────────────
    logger.info("")
    logger.info("=" * 60)
    logger.info("PHASE 2: MONITORING RUN")
    logger.info("=" * 60)

    monitor = RedditMonitor(
        store=store,
        strategy_path=strategy_path,
        context_path=context_path,
        rate_limit_delay=3.0,  # Faster for testing
    )

    run = await monitor.run()

    logger.info(f"Monitor run result:")
    logger.info(f"  Status: {run.status}")
    logger.info(f"  Posts scanned: {run.posts_scanned}")
    logger.info(f"  New posts: {run.new_posts_found}")
    logger.info(f"  Leads found: {run.leads_found}")
    if run.error_message:
        logger.error(f"  Error: {run.error_message}")

    assert run.status.value == "completed", f"Run failed: {run.error_message}"
    assert run.posts_scanned > 0, "No posts scanned"

    logger.info("✅ MONITORING RUN PASSED")

    # ─── Phase 3: Check Results ───────────────────────────────────────────
    logger.info("")
    logger.info("=" * 60)
    logger.info("PHASE 3: CHECK RESULTS")
    logger.info("=" * 60)

    # Check leads in DB
    leads = store.list_leads(limit=10)
    logger.info(f"Leads in DB: {len(leads)}")

    for lead in leads[:3]:
        logger.info(f"  ---")
        logger.info(f"  Score: {lead.intent_score:.2f} ({lead.intent_type})")
        logger.info(f"  r/{lead.subreddit}: {lead.post_title[:80]}")
        logger.info(f"  URL: {lead.post_url}")
        logger.info(f"  Reasoning: {lead.intent_reasoning[:100]}")
        if lead.draft_comment:
            logger.info(f"  Draft: {lead.draft_comment[:120]}...")

    # Check stats
    stats = store.get_lead_stats()
    logger.info(f"\nDashboard stats:")
    logger.info(f"  Total leads: {stats['total']}")
    logger.info(f"  New: {stats['new']}")
    logger.info(f"  Avg intent score: {stats['avg_intent_score']:.3f}")
    logger.info(f"  Top subreddits: {stats['top_subreddits']}")

    # Check strategy was updated
    updated_strategy = load_strategy(strategy_path)
    assert updated_strategy.total_runs > 0, "Strategy not updated with run"
    logger.info(f"\nStrategy after run:")
    logger.info(f"  Total runs: {updated_strategy.total_runs}")
    for q in updated_strategy.queries[:3]:
        logger.info(f"  Query '{q.query}': tier={q.tier}, score={q.score:.3f}, runs={q.times_run}")
    for s in updated_strategy.subreddits[:3]:
        logger.info(f"  Sub r/{s.name}: tier={s.tier}, score={s.score:.3f}, scans={s.times_scanned}")

    # Check runs in DB
    runs = store.list_runs()
    assert len(runs) >= 1, "No runs in DB"
    logger.info(f"\nRuns in DB: {len(runs)}")

    logger.info("")
    logger.info("✅ ALL E2E TESTS PASSED")

    # Cleanup
    # (Leave files for inspection — user can delete test_e2e dir)
    logger.info(f"\nTest data left in: {TEST_DATA_DIR}/")
    logger.info("Delete it manually when done inspecting.")


if __name__ == "__main__":
    asyncio.run(main())
