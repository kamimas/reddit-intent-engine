"""
Website scraper + Gemini extraction for auto-filling business context.

Flow: fetch URL with aiohttp → send HTML to Gemini → extract business fields.
"""

from __future__ import annotations

import json
import logging
import os
import re

import aiohttp
from dotenv import load_dotenv

load_dotenv("backend/.env")

from google import genai
from google.genai import types

logger = logging.getLogger(__name__)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None
WORKER_MODEL = "gemini-3-flash-preview"

_EXTRACT_CONFIG = types.GenerateContentConfig(
    temperature=0.1,
    thinking_config=types.ThinkingConfig(thinking_budget=0),
    max_output_tokens=2048,
)


async def scrape_and_extract(url: str) -> dict:
    """
    Fetch a website URL and extract business info via Gemini.

    Returns dict with: name, description, problems_solved, competitors, target_audience
    """
    if not _client:
        raise RuntimeError("GEMINI_API_KEY not set — cannot extract business info")

    url = url.strip()
    if not url:
        raise ValueError("URL is required")
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    html = await _fetch_url(url)
    return await _extract_with_gemini(html, url)


async def _fetch_url(url: str) -> str:
    """Fetch URL and return raw HTML (truncated to 30K chars).

    Uses browser-like headers and handles common edge cases:
    - Large response headers (e.g. Notion)
    - Bot-blocking 403s (retries with cookies)
    - Brotli encoding (avoided by not requesting it)
    """
    timeout = aiohttp.ClientTimeout(total=20)
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate",
        "Cache-Control": "no-cache",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-User": "?1",
        "Upgrade-Insecure-Requests": "1",
    }

    # Use a connector with relaxed limits for sites with large headers
    connector = aiohttp.TCPConnector(ssl=False)

    async with aiohttp.ClientSession(
        timeout=timeout,
        connector=connector,
        max_line_size=32768,
        max_field_size=32768,
        cookie_jar=aiohttp.CookieJar(),
    ) as session:
        async with session.get(
            url, headers=headers, allow_redirects=True, max_redirects=5
        ) as resp:
            if resp.status == 403:
                # Some sites require a cookie from an initial request.
                # Try once more — the cookie jar may have captured what we need.
                logger.info(f"Got 403 from {url}, retrying with cookies...")
                async with session.get(
                    url, headers=headers, allow_redirects=True, max_redirects=5
                ) as retry_resp:
                    if retry_resp.status != 200:
                        raise aiohttp.ClientError(
                            f"HTTP {retry_resp.status} from {url}"
                        )
                    text = await retry_resp.text()
                    return text[:30000]

            if resp.status != 200:
                raise aiohttp.ClientError(f"HTTP {resp.status} from {url}")

            content_type = resp.headers.get("Content-Type", "")
            if "html" not in content_type and "text" not in content_type:
                raise ValueError(f"URL returned non-HTML content: {content_type}")

            text = await resp.text()
            return text[:30000]


async def _extract_with_gemini(html: str, source_url: str) -> dict:
    """Send HTML to Gemini and extract business fields."""
    prompt = f"""Analyze this website HTML and extract business/product information.

## Website URL
{source_url}

## Website HTML Content
{html}

## Task
Extract the following fields from the website content. If a field cannot be
determined from the website, use an empty string or empty list.

Respond in EXACTLY this JSON format, nothing else:
{{
    "name": "Company or product name",
    "description": "What the product/company does, 1-2 sentences",
    "problems_solved": ["Problem 1 it solves", "Problem 2", "Problem 3"],
    "competitors": ["Competitor 1", "Competitor 2"],
    "target_audience": "Who this product is for, in one sentence"
}}

## Guidelines
- For "name": Use the brand/product name, not the domain name
- For "description": Summarize the core value proposition concisely
- For "problems_solved": List 3-5 specific user pain points the product addresses
- For "competitors": Only include if explicitly mentioned or obvious from the market. If unsure, return empty list.
- For "target_audience": Describe the ideal user based on page messaging
- Extract ONLY factual information visible on the page"""

    response = await _client.aio.models.generate_content(
        model=WORKER_MODEL,
        contents=[
            types.Content(
                role="user",
                parts=[types.Part.from_text(text=prompt)],
            ),
        ],
        config=_EXTRACT_CONFIG,
    )

    text = response.text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        text = "\n".join(lines[1:-1])

    # Fix trailing commas that Gemini sometimes produces (invalid JSON)
    text = re.sub(r",\s*([}\]])", r"\1", text)

    data = json.loads(text)

    return {
        "name": data.get("name", ""),
        "description": data.get("description", ""),
        "problems_solved": data.get("problems_solved", []),
        "competitors": data.get("competitors", []),
        "target_audience": data.get("target_audience", ""),
    }
