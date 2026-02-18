"""
LLM-based intent scorer for Reddit posts.

Uses Gemini Flash to score posts for buying intent.
Reads context.md for business understanding.

Supports batch scoring: 10 posts per Gemini call, up to 20 concurrent batches.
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

from backend.intent.models import IntentType, LeadScore

logger = logging.getLogger(__name__)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None
WORKER_MODEL = "gemini-3-flash-preview"

BATCH_SIZE = 10
MAX_CONCURRENT_BATCHES = 5

# Shared Gemini config — thinking off for fast JSON scoring
_SCORE_CONFIG = types.GenerateContentConfig(
    temperature=0.1,
    thinking_config=types.ThinkingConfig(thinking_budget=0),
    max_output_tokens=4096,
)

SCORING_GUIDE = """Scoring guide:
- 0.8-1.0: Explicit buying intent. The person is actively asking for recommendations, comparisons, alternatives, or pricing. They use phrases like "best tool for", "recommend", "alternative to", "worth it", "what do you use for". People are naming specific tools in the thread.
- 0.6-0.8: Strong problem expression with openness to solutions. The person describes a specific problem the business solves AND is open to trying something new. They are seeking help, not just venting.
- 0.4-0.6: Competitor dissatisfaction. The person is unhappy with a specific competitor and considering switching.
- 0.2-0.4: General discussion. Talking about the problem space but not seeking solutions. Venting without asking for help.
- 0.0-0.2: Not relevant.

GREEN FLAGS (boost score):
- Thread has 10+ comments (active discussion, people are engaging)
- People are naming and comparing specific tools or products
- Phrases like "best", "recommend", "alternative", "worth it", "pricing", "looking for"
- Person describes a specific workflow problem, not just a vague feeling

RED FLAGS (drop score to 0.0-0.2):
- Beginner "what is X" questions (definitional, not buying)
- Dead threads (0 comments, no engagement)
- Homework or academic questions
- Fiction, creative writing, short stories, or hypothetical scenarios
- Posts sharing artwork, projects, or creative output (not asking for help)
- Celebration or success posts ("things are looking up", "finally did it")
- The problem has zero connection to what the business actually offers (e.g. quitting smoking for a meditation app, cancer treatment for a study tool)
- Person is sharing a tip/solution they already found (helping others, not seeking help)
- Memes, jokes, satire, or shitposts

Before scoring above 0.5, ask:
1. Is this a REAL person with a REAL current problem? (not fiction, not past tense success, not hypothetical)
2. Could the business's product SPECIFICALLY help with THIS problem? (not just tangentially related through stress/emotions)
3. Is the person OPEN to solutions? (asking for help, comparing options, not just venting or celebrating)

If any answer is no, score below 0.3.

intent_type must be one of: "explicit_ask", "problem_expression", "competitor_dissatisfaction", "general_discussion"
matched_problems: List which specific business problems (from the context) this post relates to. Empty list if none. Be strict: only list problems where there is a direct, specific connection, not a loose emotional association."""


class IntentScorer:
    """
    Scores Reddit posts for buying intent using Gemini Flash.

    Supports two modes:
    - score() — single post (legacy, for testing)
    - score_batch() — batch of posts, 10 per LLM call, 20 concurrent
    """

    def __init__(self, context_path: str = "backend/data/context.md"):
        self.context_path = context_path
        self._context_cache: Optional[str] = None

    def _load_context(self) -> str:
        """Load context.md content. Cached per instance."""
        if self._context_cache is not None:
            return self._context_cache

        p = Path(self.context_path)
        if p.exists():
            self._context_cache = p.read_text()
        else:
            self._context_cache = "No business context available."
            logger.warning("context.md not found — scoring without business context")

        return self._context_cache

    def reload_context(self) -> None:
        """Force reload of context.md (call at start of each monitoring run)."""
        self._context_cache = None

    async def score(self, post_title: str, post_content: str, subreddit: str) -> Optional[LeadScore]:
        """Score a single post for buying intent. Use score_batch() for bulk scoring."""
        if not _client:
            logger.error("No Gemini client — cannot score intent")
            return None

        context = self._load_context()

        prompt = f"""You are an intent detection engine. Analyze this Reddit post and score it for buying intent.

## Business Context
{context}

## Reddit Post
Subreddit: r/{subreddit}
Title: {post_title}
Content: {post_content[:1000]}

## Task
Score this post for buying intent — is this person looking for a product/solution that the business described above could provide?

Respond in EXACTLY this JSON format, nothing else:
{{
    "intent_score": 0.0,
    "intent_type": "explicit_ask",
    "reasoning": "Why this score",
    "matched_problems": ["problem1", "problem2"]
}}

{SCORING_GUIDE}"""

        try:
            response = await _client.aio.models.generate_content(
                model=WORKER_MODEL,
                contents=[
                    types.Content(
                        role="user",
                        parts=[types.Part.from_text(text=prompt)],
                    ),
                ],
                config=_SCORE_CONFIG,
            )

            return self._parse_single_response(response.text)

        except Exception as e:
            logger.error(f"Intent scoring failed: {e}")
            return None

    async def score_batch(
        self,
        posts: list[tuple[str, str, str]],
    ) -> list[Optional[LeadScore]]:
        """
        Score multiple posts in batches. 10 posts per Gemini call, 20 concurrent.

        Args:
            posts: List of (post_title, post_content, subreddit) tuples

        Returns:
            List of LeadScore (or None for failures), same order as input
        """
        if not _client:
            logger.error("No Gemini client — cannot score intent")
            return [None] * len(posts)

        if not posts:
            return []

        context = self._load_context()

        # Chunk into batches of BATCH_SIZE
        chunks = []
        for i in range(0, len(posts), BATCH_SIZE):
            chunks.append(posts[i:i + BATCH_SIZE])

        logger.info(
            f"Batch scoring {len(posts)} posts in {len(chunks)} batches "
            f"(up to {MAX_CONCURRENT_BATCHES} concurrent)"
        )

        # Run batches with concurrency limit
        semaphore = asyncio.Semaphore(MAX_CONCURRENT_BATCHES)
        results: list[list[Optional[LeadScore]]] = [None] * len(chunks)

        import time as _time

        async def score_chunk(idx: int, chunk: list[tuple[str, str, str]]):
            async with semaphore:
                t0 = _time.time()
                results[idx] = await self._score_one_batch(context, chunk)
                logger.info(f"Batch {idx}/{len(chunks)} scored in {_time.time()-t0:.1f}s")

        t_total = _time.time()
        tasks = [score_chunk(i, chunk) for i, chunk in enumerate(chunks)]
        await asyncio.gather(*tasks)
        logger.info(f"All {len(chunks)} batches completed in {_time.time()-t_total:.1f}s")

        # Flatten results back to a single list in order
        flat: list[Optional[LeadScore]] = []
        for batch_result in results:
            if batch_result is None:
                flat.extend([None] * BATCH_SIZE)
            else:
                flat.extend(batch_result)

        # Trim to exact input length (last batch may have been padded)
        return flat[:len(posts)]

    async def _score_one_batch(
        self,
        context: str,
        chunk: list[tuple[str, str, str]],
    ) -> list[Optional[LeadScore]]:
        """Score a single batch of posts in one Gemini call."""
        # Build the posts section
        posts_section = ""
        for i, (title, content, subreddit) in enumerate(chunk):
            posts_section += f"""
### Post {i}
Subreddit: r/{subreddit}
Title: {title}
Content: {content[:500]}
"""

        prompt = f"""You are an intent detection engine. Analyze these Reddit posts and score each for buying intent.

## Business Context
{context}

## Reddit Posts
{posts_section}

## Task
Score EACH post for buying intent. For each post, determine if the person is looking for a product/solution the business could provide.

Respond with a JSON array of EXACTLY {len(chunk)} objects, one per post, in order. Nothing else — no markdown, no explanation.

[
  {{"post_index": 0, "intent_score": 0.0, "intent_type": "general_discussion", "reasoning": "short reason", "matched_problems": []}},
  ...
]

{SCORING_GUIDE}"""

        try:
            response = await _client.aio.models.generate_content(
                model=WORKER_MODEL,
                contents=[
                    types.Content(
                        role="user",
                        parts=[types.Part.from_text(text=prompt)],
                    ),
                ],
                config=_SCORE_CONFIG,
            )

            return self._parse_batch_response(response.text, len(chunk))

        except Exception as e:
            logger.error(f"Batch scoring failed: {e}")
            return [None] * len(chunk)

    def _parse_single_response(self, text: str) -> Optional[LeadScore]:
        """Parse single-post LLM JSON response into LeadScore."""
        try:
            cleaned = text.strip()
            if cleaned.startswith("```"):
                lines = cleaned.split("\n")
                cleaned = "\n".join(lines[1:-1])

            data = json.loads(cleaned)
            return self._dict_to_lead_score(data)

        except (json.JSONDecodeError, KeyError, TypeError) as e:
            logger.error(f"Failed to parse scorer response: {e}\nRaw: {text[:200]}")
            return None

    def _parse_batch_response(self, text: str, expected_count: int) -> list[Optional[LeadScore]]:
        """Parse batch LLM JSON array response into list of LeadScores."""
        try:
            cleaned = text.strip()
            if cleaned.startswith("```"):
                lines = cleaned.split("\n")
                cleaned = "\n".join(lines[1:-1])

            data = json.loads(cleaned)

            if not isinstance(data, list):
                logger.error(f"Batch response is not a list: {type(data)}")
                return [None] * expected_count

            results: list[Optional[LeadScore]] = []
            for i in range(expected_count):
                if i < len(data):
                    results.append(self._dict_to_lead_score(data[i]))
                else:
                    results.append(None)

            return results

        except (json.JSONDecodeError, KeyError, TypeError) as e:
            logger.error(f"Failed to parse batch response: {e}\nRaw: {text[:300]}")
            return [None] * expected_count

    def _dict_to_lead_score(self, data: dict) -> Optional[LeadScore]:
        """Convert a dict to a LeadScore."""
        try:
            intent_type_str = data.get("intent_type", "general_discussion")
            try:
                intent_type = IntentType(intent_type_str)
            except ValueError:
                intent_type = IntentType.GENERAL_DISCUSSION

            return LeadScore(
                intent_score=max(0.0, min(1.0, float(data.get("intent_score", 0.0)))),
                intent_type=intent_type,
                reasoning=data.get("reasoning", ""),
                matched_problems=data.get("matched_problems", []),
            )
        except (KeyError, TypeError, ValueError) as e:
            logger.error(f"Failed to convert dict to LeadScore: {e}")
            return None
