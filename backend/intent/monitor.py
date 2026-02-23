"""
Monitor orchestrator — runs one complete monitoring cycle.

Flow:
1. Load context.md + strategy.json
2. Select queries/subreddits to run (based on tiers)
3. Fetch posts from Reddit
4. Dedup against seen posts
5. Score new posts for intent (LLM)
6. Draft comments for high-intent posts (LLM)
7. Save leads to DB
8. Update strategy stats + recalculate scores
9. Save strategy.json
"""

from __future__ import annotations

import asyncio
import logging
import math
import time as _time
from datetime import datetime, timezone
from typing import Optional

from backend.intent.models import (
    IntentType,
    Lead,
    LeadScore,
    MonitorRun,
    RedditPost,
    RunHistoryEntry,
    RunStatus,
    StrategyState,
)
from backend.intent.reddit import RedditClient
from backend.intent.scorer import IntentScorer
from backend.intent.responder import CommentDrafter
from backend.intent.store import LeadStore
from backend.intent.strategy import (
    load_strategy,
    save_strategy,
    recalculate_all_scores,
    select_work,
    update_query_stats_after_run,
    update_subreddit_stats_after_run,
)
from backend.intent.evolution import run_evolution
from backend.intent.tracker import CommentTracker

logger = logging.getLogger(__name__)


def compute_composite_score(
    raw_intent: float,
    post_created_utc: float,
    reddit_score: int,
    num_comments: int,
) -> float:
    """
    Blend raw LLM intent score with time decay and engagement signals.

    Freshness decay (exponential, half-life 7 days):
      < 1h  -> 1.0
      24h   -> ~0.96
      3d    -> ~0.74
      7d    -> ~0.50
      14d   -> ~0.25

    Visibility factor (comment count):
      0-10 comments   -> 1.0  (high visibility, our comment will be seen)
      11-30 comments  -> 0.90 (moderate, still worth it)
      31-60 comments  -> 0.75 (getting crowded)
      60+ comments    -> 0.60 (buried, low ROI)

    Engagement bonus (upvotes only):
      High upvotes (>50)         -> up to 1.05
      Default                    -> 1.0
    """
    now = _time.time()
    age_hours = max(0, (now - post_created_utc) / 3600)

    # Exponential decay: half-life 7 days / 168 hours (lambda = ln2/168 ≈ 0.00413)
    freshness = math.exp(-0.00413 * age_hours)

    # Visibility penalty: more comments = our reply gets buried
    if num_comments <= 10:
        visibility = 1.0
    elif num_comments <= 30:
        visibility = 0.90
    elif num_comments <= 60:
        visibility = 0.75
    else:
        visibility = 0.60

    # Engagement bonus (upvotes only — indicates the post is getting attention)
    engagement = 1.0
    if reddit_score > 50:
        engagement += min(0.05, reddit_score / 2000)

    composite = raw_intent * freshness * visibility * engagement
    return round(min(1.0, composite), 4)


class RedditMonitor:
    """
    Orchestrates a single monitoring cycle.

    Call run() to execute one full cycle. Designed to be called by
    a cron/scheduler or manually via API.
    """

    def __init__(
        self,
        store: LeadStore,
        strategy_path: str = "backend/data/strategy.json",
        context_path: str = "backend/data/context.md",
        intent_threshold: float = 0.6,
        rate_limit_delay: float = 6.0,
    ):
        self.store = store
        self.strategy_path = strategy_path
        self.context_path = context_path
        self.intent_threshold = intent_threshold

        self.reddit = RedditClient(rate_limit_delay=rate_limit_delay)
        self.scorer = IntentScorer(context_path=context_path)
        self.drafter = CommentDrafter(context_path=context_path, store=store)
        self.tracker = CommentTracker(store=store, reddit=self.reddit)

    async def run(self) -> MonitorRun:
        """
        Execute one complete monitoring cycle.

        Returns:
            MonitorRun with stats about what happened
        """
        now = datetime.now(timezone.utc)
        run = MonitorRun()

        logger.info("=" * 60)
        logger.info(f"Starting monitoring run {run.id[:8]}...")

        # Reload LLM context
        self.scorer.reload_context()
        self.drafter.reload_context()

        try:
            # 1. Load strategy
            strategy = load_strategy(self.strategy_path)
            logger.info(
                f"Strategy loaded: {len(strategy.queries)} queries, "
                f"{len(strategy.subreddits)} subreddits"
            )

            if not strategy.queries and not strategy.subreddits:
                logger.warning("No queries or subreddits configured. Run warm-up first.")
                run.status = RunStatus.COMPLETED
                run.completed_at = now.isoformat()
                self.store.save_run(run)
                return run

            # 2. Select work based on tiers
            queries_to_run, subs_to_scan = select_work(strategy)
            run.queries_used = queries_to_run
            run.subreddits_scanned = subs_to_scan

            logger.info(f"Running {len(queries_to_run)} queries, scanning {len(subs_to_scan)} subreddits")

            # 3. Fetch posts
            all_posts: list[RedditPost] = []

            # 3a. Global search for each query
            for query in queries_to_run:
                posts = await self.reddit.search_global(
                    query=query,
                    time_filter="day",
                    sort="new",
                    limit=15,
                )
                all_posts.extend(posts)

            # 3b. New posts from each subreddit
            for sub_name in subs_to_scan:
                posts = await self.reddit.fetch_subreddit_new(
                    subreddit=sub_name,
                    limit=15,
                )
                all_posts.extend(posts)

            run.posts_scanned = len(all_posts)
            logger.info(f"Fetched {len(all_posts)} total posts")

            # 4. Dedup — filter out already-seen posts
            seen_ids = set(strategy.seen_post_ids)
            new_posts = []
            for post in all_posts:
                if post.post_id not in seen_ids and not self.store.has_seen_post(post.post_id):
                    new_posts.append(post)
                    seen_ids.add(post.post_id)

            run.new_posts_found = len(new_posts)
            logger.info(f"New posts (after dedup): {len(new_posts)}")

            # Update seen_post_ids (keep last 5000 to prevent unbounded growth)
            strategy.seen_post_ids = list(seen_ids)[-5000:]

            # 5. Batch score all new posts (10 per Gemini call, 20 concurrent)
            query_results: dict[str, dict] = {q: {"scanned": 0, "leads": []} for q in queries_to_run}
            sub_results: dict[str, dict] = {s: {"scanned": 0, "leads": [], "post_count": 0} for s in subs_to_scan}

            # Track per-query/sub stats before scoring
            for post in new_posts:
                found_by = post.found_by
                is_sub_watch = found_by.startswith("subreddit_watch:")
                if is_sub_watch:
                    sub_name = found_by.replace("subreddit_watch:", "")
                    if sub_name in sub_results:
                        sub_results[sub_name]["scanned"] += 1
                        sub_results[sub_name]["post_count"] += 1
                elif found_by in query_results:
                    query_results[found_by]["scanned"] += 1

            # Batch score all posts at once
            post_tuples = [
                (post.title, post.content, post.subreddit)
                for post in new_posts
            ]
            scores = await self.scorer.score_batch(post_tuples)

            # Process scores and draft comments for high-intent posts
            high_intent_posts: list[tuple[RedditPost, LeadScore]] = []
            for post, lead_score in zip(new_posts, scores):
                if not lead_score:
                    continue
                if lead_score.intent_score < self.intent_threshold:
                    continue
                high_intent_posts.append((post, lead_score))

            logger.info(f"High-intent posts: {len(high_intent_posts)}")

            # Build subreddit style lookup from strategy
            sub_style_map = {s.name.lower(): s.style_note for s in strategy.subreddits if s.style_note}

            # Draft both promotional + warmup comments concurrently for high-intent posts
            async def draft_comments(post: RedditPost, ls: LeadScore) -> tuple[RedditPost, LeadScore, str, str]:
                style = sub_style_map.get(post.subreddit.lower(), "")
                promo, warmup = await asyncio.gather(
                    self.drafter.draft(
                        post_title=post.title,
                        post_content=post.content,
                        subreddit=post.subreddit,
                        intent_reasoning=ls.reasoning,
                        matched_problems=ls.matched_problems,
                        style_note=style,
                    ),
                    self.drafter.draft_warmup(
                        post_title=post.title,
                        post_content=post.content,
                        subreddit=post.subreddit,
                        intent_reasoning=ls.reasoning,
                        matched_problems=ls.matched_problems,
                        style_note=style,
                    ),
                )
                return post, ls, promo or "", warmup or ""

            draft_tasks = [draft_comments(p, ls) for p, ls in high_intent_posts]
            draft_results = await asyncio.gather(*draft_tasks)

            # Save leads (apply composite scoring with time decay)
            for post, lead_score, draft, warmup in draft_results:
                composite = compute_composite_score(
                    raw_intent=lead_score.intent_score,
                    post_created_utc=post.created_utc,
                    reddit_score=post.score,
                    num_comments=post.num_comments,
                )

                logger.info(
                    f"🎯 High intent (raw={lead_score.intent_score:.2f} → "
                    f"composite={composite:.2f}): "
                    f"r/{post.subreddit} — {post.title[:60]}"
                )

                lead = Lead(
                    post_id=post.post_id,
                    post_url=post.url,
                    post_title=post.title,
                    post_content=post.content[:500],
                    subreddit=post.subreddit,
                    author=post.author,
                    reddit_score=post.score,
                    created_utc=post.created_utc,
                    num_comments=post.num_comments,
                    intent_score=composite,
                    intent_type=lead_score.intent_type,
                    intent_reasoning=lead_score.reasoning,
                    matched_problems=lead_score.matched_problems,
                    draft_comment=draft,
                    warmup_comment=warmup,
                    found_by_query=post.found_by,
                    monitor_run_id=run.id,
                )

                saved = self.store.save_lead(lead)
                if saved:
                    run.leads_found += 1

                    found_by = post.found_by
                    is_sub_watch = found_by.startswith("subreddit_watch:")
                    if is_sub_watch:
                        sub_name = found_by.replace("subreddit_watch:", "")
                        if sub_name in sub_results:
                            sub_results[sub_name]["leads"].append(lead_score)
                    elif found_by in query_results:
                        query_results[found_by]["leads"].append(lead_score)

            logger.info(f"Leads found this run: {run.leads_found}")

            # 6. Update strategy stats
            for q_stat in strategy.queries:
                if q_stat.query in query_results:
                    r = query_results[q_stat.query]
                    update_query_stats_after_run(
                        q_stat,
                        posts_scanned=r["scanned"],
                        leads=r["leads"],
                        now=now,
                    )

            for s_stat in strategy.subreddits:
                if s_stat.name in sub_results:
                    r = sub_results[s_stat.name]
                    # Estimate posting frequency from post count
                    # If we got 15 posts in a 30-min window, that's ~720/day
                    # But /new returns the most recent N, so estimate from count/limit
                    est_freq = None
                    if r["post_count"] > 0:
                        # Rough: if we got max (15), sub is probably very active
                        est_freq = r["post_count"] * 48  # posts per 30-min * 48 = per day
                    update_subreddit_stats_after_run(
                        s_stat,
                        posts_scanned=r["scanned"],
                        leads=r["leads"],
                        estimated_posting_freq=est_freq,
                        now=now,
                    )

            # 7. Recalculate all scores
            recalculate_all_scores(strategy, now)

            # 8. Save strategy + run history
            strategy.total_runs += 1
            strategy.run_history.append(RunHistoryEntry(
                run_id=run.id,
                started_at=run.started_at,
                completed_at=now.isoformat(),
                queries_used=queries_to_run,
                subreddits_scanned=subs_to_scan,
                posts_scanned=run.posts_scanned,
                leads_found=run.leads_found,
            ))

            # Cap run history at 200
            if len(strategy.run_history) > 200:
                strategy.run_history = strategy.run_history[-200:]

            save_strategy(strategy, self.strategy_path)

            # 9. Learning loop — evolve context, queries, subreddits
            try:
                evo_result = await run_evolution(
                    store=self.store,
                    strategy=strategy,
                    leads_found_this_run=run.leads_found,
                    context_path=self.context_path,
                )
                if evo_result["evolved"]:
                    # Re-save strategy with new queries/subreddits
                    save_strategy(strategy, self.strategy_path)
                    # Reload scorer so next run uses updated context.md
                    self.scorer.reload_context()
                    self.drafter.reload_context()
                    logger.info(
                        f"Evolution: +{len(evo_result['new_queries'])} queries, "
                        f"+{len(evo_result['new_subreddits'])} subs, "
                        f"learnings={'updated' if evo_result['learnings_updated'] else 'no change'}"
                    )
            except Exception as e:
                logger.error(f"Evolution failed (non-fatal): {e}")

            # 10. Track posted comments
            try:
                track_stats = await self.tracker.track_all()
                if track_stats["found"] > 0:
                    logger.info(
                        f"Tracking: {track_stats['found']} comments found, "
                        f"{track_stats['new_gold']} new gold"
                    )
            except Exception as e:
                logger.error(f"Comment tracking failed (non-fatal): {e}")

            # 11. Finalize run
            run.status = RunStatus.COMPLETED
            run.completed_at = now.isoformat()
            self.store.save_run(run)

            logger.info(
                f"Run {run.id[:8]} completed: "
                f"{run.posts_scanned} scanned, {run.new_posts_found} new, "
                f"{run.leads_found} leads"
            )
            logger.info("=" * 60)

            return run

        except Exception as e:
            logger.error(f"Monitor run failed: {e}", exc_info=True)
            run.status = RunStatus.FAILED
            run.error_message = str(e)
            run.completed_at = datetime.now(timezone.utc).isoformat()
            self.store.save_run(run)
            return run


def run_monitor_sync(
    store: Optional[LeadStore] = None,
    strategy_path: str = "backend/data/strategy.json",
    context_path: str = "backend/data/context.md",
    db_path: str = "backend/data/leads.db",
) -> MonitorRun:
    """
    Synchronous wrapper for running a monitoring cycle.
    Convenience function for CLI and scheduler usage.
    """
    if store is None:
        store = LeadStore(db_path=db_path)

    monitor = RedditMonitor(
        store=store,
        strategy_path=strategy_path,
        context_path=context_path,
    )

    return asyncio.run(monitor.run())
