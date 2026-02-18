"""
Warm-up flow — generates initial context.md + strategy.json from business description.

The user describes their business, and this module:
1. Uses Gemini Flash to generate search queries, subreddits, and context
2. Writes context.md (business identity, problems, competitors, tone)
3. Creates initial strategy.json with seed queries and subreddits
4. Optionally runs subreddit discovery against Reddit API
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

load_dotenv("backend/.env")

from google import genai
from google.genai import types

from backend.intent.models import (
    BusinessContext,
    QuerySource,
    QueryStats,
    StrategyState,
    SubredditStats,
    Tier,
)
from backend.intent.reddit import RedditClient
from backend.intent.strategy import save_strategy

logger = logging.getLogger(__name__)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None
WORKER_MODEL = "gemini-3-flash-preview"


async def generate_warmup(
    business: BusinessContext,
    context_path: str = "backend/data/context.md",
    strategy_path: str = "backend/data/strategy.json",
    discover_subreddits: bool = True,
) -> dict:
    """
    Run the full warm-up flow.

    Args:
        business: The user's business description
        context_path: Where to write context.md
        strategy_path: Where to write strategy.json
        discover_subreddits: Whether to hit Reddit API for subreddit discovery

    Returns:
        Dict with generated context summary and initial strategy stats
    """
    if not _client:
        raise RuntimeError("GEMINI_API_KEY not set — cannot run warm-up")

    logger.info(f"Starting warm-up for: {business.name}")

    # 1. Generate queries, subreddits, and context via LLM
    llm_output = await _generate_with_llm(business)

    # 2. Write context.md
    context_md = _build_context_md(business, llm_output)
    p = Path(context_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(context_md)
    logger.info(f"Wrote context.md ({len(context_md)} chars)")

    # 3. Build initial strategy
    queries = []
    for q_text in llm_output.get("queries", []):
        queries.append(QueryStats(
            query=q_text,
            source=QuerySource.LLM_GENERATED,
            tier=Tier.EXPLORE,
            score=0.35,  # Cold start
        ))

    subreddits = []
    for sub_name in llm_output.get("subreddits", []):
        subreddits.append(SubredditStats(
            name=sub_name,
            source=QuerySource.LLM_GENERATED,
            tier=Tier.EXPLORE,
            score=0.30,  # Cold start
        ))

    # 4. Optionally discover more subreddits from Reddit
    if discover_subreddits and queries:
        keywords = [q.query for q in queries[:5]]
        client = RedditClient(rate_limit_delay=3.0)
        discovered = await client.discover_subreddits(
            keywords=keywords,
            min_subscribers=5000,
            max_results=10,
        )

        existing_names = {s.name.lower() for s in subreddits}
        for sub_info in discovered:
            if sub_info["name"].lower() not in existing_names:
                subreddits.append(SubredditStats(
                    name=sub_info["name"],
                    source=QuerySource.DISCOVERED,
                    tier=Tier.EXPLORE,
                    score=0.25,
                ))
                existing_names.add(sub_info["name"].lower())

        logger.info(f"Discovered {len(discovered)} additional subreddits from Reddit")

    # 5. Save strategy.json
    strategy = StrategyState(
        queries=queries,
        subreddits=subreddits,
    )
    save_strategy(strategy, strategy_path)

    result = {
        "context_path": context_path,
        "strategy_path": strategy_path,
        "queries_count": len(queries),
        "subreddits_count": len(subreddits),
        "queries": [q.query for q in queries],
        "subreddits": [s.name for s in subreddits],
    }
    logger.info(f"Warm-up complete: {result['queries_count']} queries, {result['subreddits_count']} subreddits")
    return result


async def _generate_with_llm(business: BusinessContext) -> dict:
    """
    Use Gemini Flash to generate search queries, subreddits, and intent signals.
    """
    prompt = f"""You are setting up a Reddit monitoring engine for a business. Generate search queries and subreddits to monitor.

## Business
Name: {business.name}
Description: {business.description}
Problems solved: {', '.join(business.problems_solved) if business.problems_solved else 'Not specified'}
Competitors: {', '.join(business.competitors) if business.competitors else 'Not specified'}
Target audience: {business.target_audience or 'Not specified'}
Additional context: {business.additional_context or 'None'}

## Task
Generate:
1. 15-20 Reddit search queries that would find posts from people who need this product
2. 5-10 subreddit names where the target audience hangs out
3. A list of intent signals (phrases people use when looking for this type of solution)

## Query Guidelines
IMPORTANT: Reddit search is keyword-based, not semantic. Queries must match the EXACT words real people use in post titles and bodies.

Priority 1 — Problem/symptom queries (60% of queries):
- Use the raw language people use to describe their pain: "can't sleep", "brain won't shut off", "overwhelmed at work"
- Think about how someone vents on Reddit — casual, emotional, specific
- Examples: "struggling to decompress", "too stressed to function", "kids won't go to sleep"

Priority 2 — Solution-seeking queries (25% of queries):
- Queries where someone is actively looking for help: "need something to help me relax", "app for anxiety"
- Avoid generic product names — Reddit users describe what they WANT, not brand names
- Examples: "help falling asleep", "guided meditation for beginners", "bedtime routine ideas"

Priority 3 — Competitor dissatisfaction (15% of queries, only if competitors listed):
- ONLY use competitor names if they are commonly discussed on Reddit
- Frame as problems: "Calm feels generic", "bored of Headspace"
- Do NOT use template patterns like "[competitor] alternative" — these return zero results on Reddit

General rules:
- Keep queries 2-5 words
- No Reddit-specific syntax (no r/ or site:)
- Prefer emotional, conversational language over formal/marketing language
- Test yourself: would a real person type this into Reddit's search bar?

## Response Format
Respond in EXACTLY this JSON format:
{{
    "queries": ["query1", "query2", ...],
    "subreddits": ["subreddit1", "subreddit2", ...],
    "intent_signals": ["signal phrase 1", "signal phrase 2", ...],
    "icp_description": "One paragraph describing the ideal customer profile"
}}"""

    try:
        response = _client.models.generate_content(
            model=WORKER_MODEL,
            contents=[
                types.Content(
                    role="user",
                    parts=[types.Part.from_text(text=prompt)],
                ),
            ],
            config=types.GenerateContentConfig(
                temperature=0.3,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            ),
        )

        text = response.text.strip()
        # Strip markdown code fences
        if text.startswith("```"):
            lines = text.split("\n")
            text = "\n".join(lines[1:-1])

        data = json.loads(text)
        logger.info(
            f"LLM generated: {len(data.get('queries', []))} queries, "
            f"{len(data.get('subreddits', []))} subreddits"
        )
        return data

    except Exception as e:
        logger.error(f"LLM warm-up generation failed: {e}")
        # Fallback: generate basic queries from business name and problems
        fallback_queries = [business.name.lower()]
        for problem in business.problems_solved[:3]:
            fallback_queries.append(problem.lower())
        for comp in business.competitors[:3]:
            fallback_queries.append(f"{comp.lower()} alternative")

        return {
            "queries": fallback_queries,
            "subreddits": [],
            "intent_signals": [],
            "icp_description": business.target_audience or business.description,
        }


def _build_context_md(business: BusinessContext, llm_output: dict) -> str:
    """Build the context.md file content."""
    problems_list = "\n".join(f"- {p}" for p in business.problems_solved) if business.problems_solved else "- Not specified"
    competitors_list = "\n".join(f"- {c}" for c in business.competitors) if business.competitors else "- Not specified"
    intent_signals = "\n".join(f"- {s}" for s in llm_output.get("intent_signals", [])) if llm_output.get("intent_signals") else "- Looking for\n- Recommend\n- Alternative to"
    icp = llm_output.get("icp_description", business.target_audience or "Not specified")

    return f"""# Intent Engine Context
## Business
**Product**: {business.name}
**Description**: {business.description}
**Target Audience**: {business.target_audience or 'Not specified'}

## Problems We Solve
{problems_list}

## Competitors
{competitors_list}

## Ideal Customer Profile
{icp}

## Intent Signals
These phrases indicate someone is looking for a solution like ours:
{intent_signals}

## Comment Style Guidelines
- Tone: {business.tone}
- Length: 2-4 sentences
- Lead with empathy for their specific problem
- Mention the product naturally once ("I've been using..." or "we built...")
- No links (Reddit flags link-heavy comments)
- No marketing speak
- Match subreddit culture

## Learnings
(The engine will update this section as it learns what works)
- No learnings yet — monitoring just started
"""


def run_warmup_sync(
    business: BusinessContext,
    context_path: str = "backend/data/context.md",
    strategy_path: str = "backend/data/strategy.json",
    discover_subreddits: bool = True,
) -> dict:
    """Synchronous wrapper for warm-up."""
    return asyncio.run(generate_warmup(
        business=business,
        context_path=context_path,
        strategy_path=strategy_path,
        discover_subreddits=discover_subreddits,
    ))
