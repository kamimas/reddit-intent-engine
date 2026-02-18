"""
Learning loop — evolves context.md, queries, and subreddits after monitoring runs.

Called at the end of each monitoring cycle (gated by eligibility check).
Uses Gemini Pro 3 with thinking for deeper analysis.

Three pillars:
1. Update context.md Learnings section (aggregated insights)
2. Evolve search queries from high-scoring lead language
3. Discover new subreddits from lead crosslinks
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

load_dotenv("backend/.env")

from google import genai
from google.genai import types

from backend.intent.models import QuerySource, QueryStats, SubredditStats, Tier
from backend.intent.store import LeadStore

logger = logging.getLogger(__name__)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None
EVOLUTION_MODEL = "gemini-3-pro-preview"

_EVOLUTION_CONFIG = types.GenerateContentConfig(
    temperature=0.4,
    thinking_config=types.ThinkingConfig(thinking_budget=2048),
    max_output_tokens=3000,
)

_QUERY_EVOLUTION_CONFIG = types.GenerateContentConfig(
    temperature=0.7,
    thinking_config=types.ThinkingConfig(thinking_budget=1024),
    max_output_tokens=1024,
)

# Gates
EVOLUTION_INTERVAL_RUNS = 3
MIN_LEADS_FOR_EVOLUTION = 3
MAX_LEARNINGS_CHARS = 3000
MAX_NEW_QUERIES = 3
MAX_NEW_SUBREDDITS = 3


def should_evolve(strategy, leads_found_this_run: int) -> bool:
    """Check if evolution should run after this cycle."""
    total_runs = strategy.total_runs
    last_evo = strategy.last_evolution_at

    # Never evolved and have at least 1 run of data
    if last_evo is None and total_runs >= 1:
        return True

    # Enough runs since last evolution
    if last_evo is not None:
        last_evo_run = getattr(strategy, "evolution_run_number", 0)
        if total_runs - last_evo_run >= EVOLUTION_INTERVAL_RUNS:
            return True

    # Significant leads this run
    if leads_found_this_run >= MIN_LEADS_FOR_EVOLUTION:
        return True

    return False


async def run_evolution(
    store: LeadStore,
    strategy,
    leads_found_this_run: int,
    context_path: str = "backend/data/context.md",
) -> dict:
    """
    Main entry point. Called from monitor.py after each run.

    Returns summary of what changed.
    """
    result = {
        "evolved": False,
        "learnings_updated": False,
        "new_queries": [],
        "new_subreddits": [],
    }

    if not should_evolve(strategy, leads_found_this_run):
        return result

    if not _client:
        logger.warning("No Gemini client — skipping evolution")
        return result

    logger.info("Starting learning loop evolution...")

    # Gather data from store
    evo_data = store.get_evolution_data()

    if evo_data["total_leads"] == 0:
        logger.info("No leads yet — skipping evolution")
        return result

    # Build query/subreddit performance summary
    query_perf = []
    for q in strategy.queries:
        if q.times_run > 0:
            query_perf.append({
                "query": q.query,
                "leads": q.total_leads_found,
                "avg_score": round(q.avg_intent_score, 2),
                "tier": q.tier.value,
                "runs": q.times_run,
            })

    sub_perf = []
    for s in strategy.subreddits:
        if s.times_scanned > 0:
            sub_perf.append({
                "subreddit": s.name,
                "leads": s.total_leads_found,
                "avg_score": round(s.avg_intent_score, 2),
                "tier": s.tier.value,
                "density": round(s.lead_density, 3),
            })

    evo_data["query_performance"] = query_perf
    evo_data["subreddit_performance"] = sub_perf

    # 1. Generate learnings and update context.md
    context_md = Path(context_path).read_text() if Path(context_path).exists() else ""
    new_learnings = await _generate_learnings(evo_data, context_md)

    if new_learnings:
        _update_context_md(new_learnings, context_path)
        result["learnings_updated"] = True

    # 2. Evolve queries
    existing_queries = [q.query for q in strategy.queries]
    new_queries = await _evolve_queries(evo_data, existing_queries)
    for q_text in new_queries:
        strategy.queries.append(QueryStats(
            query=q_text,
            source=QuerySource.DISCOVERED,
            tier=Tier.EXPLORE,
            score=0.40,
        ))
    result["new_queries"] = new_queries

    # 3. Discover subreddits from lead content
    existing_subs = {s.name.lower() for s in strategy.subreddits}
    new_subs = _discover_subreddits(evo_data, existing_subs)
    for sub_name in new_subs:
        strategy.subreddits.append(SubredditStats(
            name=sub_name,
            source=QuerySource.DISCOVERED,
            tier=Tier.EXPLORE,
            score=0.30,
        ))
    result["new_subreddits"] = new_subs

    # 4. Update evolution metadata
    strategy.last_evolution_at = datetime.now(timezone.utc).isoformat()
    strategy.evolution_run_number = strategy.total_runs

    result["evolved"] = True
    logger.info(
        f"Evolution done: learnings={'yes' if result['learnings_updated'] else 'no'}, "
        f"+{len(new_queries)} queries, +{len(new_subs)} subreddits"
    )
    return result


async def _generate_learnings(evo_data: dict, current_context: str) -> str:
    """Generate updated Learnings section via Gemini Pro 3."""
    prompt = f"""You are analyzing the performance of a Reddit intent monitoring engine. Write a concise Learnings section that will make future intent scoring more accurate.

CURRENT BUSINESS CONTEXT:
{current_context[:2000]}

AGGREGATE DATA FROM ALL MONITORING RUNS:
- Total leads found: {evo_data['total_leads']}
- Total runs completed: {evo_data.get('total_runs', 'unknown')}

INTENT TYPE DISTRIBUTION:
{json.dumps(evo_data['intent_types'], indent=2)}

MOST COMMON PAIN POINTS DETECTED:
{json.dumps(evo_data['top_problems'], indent=2)}

TOP SCORING LEADS (real Reddit posts with high buying intent):
{json.dumps(evo_data['top_leads'][:8], indent=2)}

DISMISSED LEADS (false positives the user rejected):
{json.dumps(evo_data['dismissed_leads'][:5], indent=2)}

QUERY PERFORMANCE:
{json.dumps(evo_data.get('query_performance', [])[:15], indent=2)}

SUBREDDIT PERFORMANCE:
{json.dumps(evo_data.get('subreddit_performance', [])[:10], indent=2)}

GOLD COMMENTS (comments that got high engagement on Reddit):
{json.dumps(evo_data.get('gold_comments', []), indent=2)}

Write the Learnings section with these subsections. Be SPECIFIC — use real data from above, not generic advice.

### What's Working
- Which intent types, queries, and subreddits produce the best leads (cite specific examples)

### Language Patterns
- Exact phrases and words Reddit users actually use when expressing intent (quote from the top leads above)

### Emerging Problems
- Pain points that keep appearing that might not be in the original business context

### False Positive Patterns
- Based on dismissed leads, what types of posts should score LOWER

### Scoring Adjustments
- Specific guidance for the intent scorer based on everything above

RULES:
- 2-3 bullet points per subsection max
- Under {MAX_LEARNINGS_CHARS} chars total
- Only include subsections where you have real data — skip empty ones
- DO NOT repeat what's already in the business context

Return ONLY the markdown content starting with "### What's Working"."""

    try:
        response = await _client.aio.models.generate_content(
            model=EVOLUTION_MODEL,
            contents=[types.Content(role="user", parts=[types.Part.from_text(text=prompt)])],
            config=_EVOLUTION_CONFIG,
        )

        text = response.text.strip()
        if len(text) > MAX_LEARNINGS_CHARS:
            text = text[:MAX_LEARNINGS_CHARS].rsplit("\n", 1)[0]

        return text

    except Exception as e:
        logger.error(f"Learnings generation failed: {e}")
        return ""


async def _evolve_queries(evo_data: dict, existing_queries: list[str]) -> list[str]:
    """Generate new queries based on top lead language."""
    top_leads = evo_data.get("top_leads", [])
    if not top_leads:
        return []

    prompt = f"""Analyze these high-intent Reddit posts and generate new search queries.

EXISTING QUERIES (do NOT duplicate these):
{json.dumps(existing_queries, indent=2)}

TOP LEADS (posts with highest buying intent):
{json.dumps(top_leads[:10], indent=2)}

Generate {MAX_NEW_QUERIES} NEW short search queries (2-5 words each) that:
1. Extract the EXACT emotional phrases and casual language people used in the leads above
2. Focus on how people describe their PROBLEMS, not solutions or product names
3. Are NOT duplicates or close paraphrases of existing queries
4. Would actually return results in Reddit's keyword-based search

GOOD examples: "brain won't shut up", "too exhausted to function", "nothing helps me sleep"
BAD examples: "Headspace alternative", "meditation app recommendation", "wellness tool review"

Return a JSON array of strings only. Example: ["can't turn my brain off", "burned out need help"]"""

    try:
        response = await _client.aio.models.generate_content(
            model=EVOLUTION_MODEL,
            contents=[types.Content(role="user", parts=[types.Part.from_text(text=prompt)])],
            config=_QUERY_EVOLUTION_CONFIG,
        )

        text = response.text.strip()
        if text.startswith("```"):
            lines = text.split("\n")
            text = "\n".join(lines[1:-1])
        text = re.sub(r",\s*([}\]])", r"\1", text)

        new_queries = json.loads(text)
        existing_lower = {q.lower() for q in existing_queries}
        return [q for q in new_queries if q.lower() not in existing_lower][:MAX_NEW_QUERIES]

    except Exception as e:
        logger.error(f"Query evolution failed: {e}")
        return []


def _discover_subreddits(evo_data: dict, existing_subs: set[str]) -> list[str]:
    """Extract new subreddit mentions from lead content. No LLM needed."""
    pattern = re.compile(r"(?:^|[\s/])r/([a-zA-Z0-9_]{3,21})(?:\s|$|[,.\)!?])", re.IGNORECASE)
    discovered = set()

    for lead in evo_data.get("top_leads", []):
        text = (lead.get("title", "") + " " + lead.get("content", ""))
        for match in pattern.findall(text):
            name = match.lower()
            if name not in existing_subs and name not in discovered:
                discovered.add(name)

    result = list(discovered)[:MAX_NEW_SUBREDDITS]
    if result:
        logger.info(f"Discovered subreddits from leads: {result}")
    return result


def _update_context_md(new_learnings: str, context_path: str) -> None:
    """Replace the Learnings section in context.md."""
    p = Path(context_path)
    if not p.exists():
        return

    content = p.read_text()
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    replacement = f"## Learnings\n*Last updated: {timestamp}*\n\n{new_learnings}\n"

    # Find and replace existing Learnings section
    pattern = r"## Learnings.*?(?=\n## |\Z)"
    if re.search(pattern, content, re.DOTALL):
        new_content = re.sub(pattern, replacement, content, flags=re.DOTALL)
    else:
        new_content = content.rstrip() + "\n\n" + replacement

    p.write_text(new_content)
    logger.info(f"Updated context.md Learnings ({len(new_learnings)} chars)")
