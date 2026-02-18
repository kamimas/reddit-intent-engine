"""
Reddit API client using public JSON endpoints (no auth required).

Two fetching modes:
1. Global search: /search.json — find posts matching queries across all of Reddit
2. Subreddit watch: /r/{sub}/new.json — monitor new posts in specific subreddits

Rate limit: ~10 requests/minute unauthenticated.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

import aiohttp

from backend.intent.models import RedditPost

logger = logging.getLogger(__name__)

REDDIT_BASE_URL = "https://www.reddit.com"
DEFAULT_USER_AGENT = "RedditIntentEngine/0.1 (Intent Monitoring Bot)"
DEFAULT_RATE_LIMIT_DELAY = 6.0  # Seconds between requests


class RedditClient:
    """
    Fetches posts from Reddit's public JSON API.

    No authentication required. Uses public .json endpoints.
    """

    def __init__(
        self,
        user_agent: str = DEFAULT_USER_AGENT,
        rate_limit_delay: float = DEFAULT_RATE_LIMIT_DELAY,
        min_score: int = 2,
    ):
        self.user_agent = user_agent
        self.rate_limit_delay = rate_limit_delay
        self.min_score = min_score
        self._headers = {"User-Agent": self.user_agent}

    # ─── Global Search ────────────────────────────────────────────────────────

    async def search_global(
        self,
        query: str,
        time_filter: str = "day",
        sort: str = "new",
        limit: int = 25,
    ) -> list[RedditPost]:
        """
        Search all of Reddit for posts matching a query.

        Uses: GET /search.json?q={query}&sort=new&t=day

        Args:
            query: Search query string
            time_filter: "hour", "day", "week", "month"
            sort: "new", "relevance", "hot", "top"
            limit: Max posts to return (max 100)

        Returns:
            List of RedditPost objects
        """
        url = f"{REDDIT_BASE_URL}/search.json"
        params = {
            "q": query,
            "sort": sort,
            "t": time_filter,
            "limit": min(limit, 100),
        }

        posts = await self._fetch_listing(url, params, found_by=query)
        logger.info(f"Global search '{query}': {len(posts)} posts found")
        return posts

    # ─── Subreddit New Posts ──────────────────────────────────────────────────

    async def fetch_subreddit_new(
        self,
        subreddit: str,
        limit: int = 25,
    ) -> list[RedditPost]:
        """
        Fetch newest posts from a subreddit.

        Uses: GET /r/{subreddit}/new.json

        Args:
            subreddit: Subreddit name (without r/)
            limit: Max posts to return

        Returns:
            List of RedditPost objects (newest first)
        """
        url = f"{REDDIT_BASE_URL}/r/{subreddit}/new.json"
        params = {"limit": min(limit, 100)}

        posts = await self._fetch_listing(
            url, params, found_by=f"subreddit_watch:{subreddit}"
        )
        logger.info(f"r/{subreddit}/new: {len(posts)} posts fetched")
        return posts

    # ─── Subreddit Discovery ─────────────────────────────────────────────────

    async def discover_subreddits(
        self,
        keywords: list[str],
        min_subscribers: int = 1000,
        max_results: int = 10,
    ) -> list[dict]:
        """
        Discover relevant subreddits based on keywords.

        Uses: GET /subreddits/search.json

        Returns:
            List of dicts with 'name' and 'subscribers' keys
        """
        discovered = {}  # name -> subscribers (dedup)

        async with aiohttp.ClientSession() as session:
            for keyword in keywords[:3]:
                try:
                    url = f"{REDDIT_BASE_URL}/subreddits/search.json"
                    params = {"q": keyword, "limit": 15}

                    async with session.get(
                        url, params=params, headers=self._headers
                    ) as response:
                        if response.status != 200:
                            logger.warning(f"Subreddit search failed ({response.status}) for '{keyword}'")
                            continue

                        data = await response.json()
                        children = data.get("data", {}).get("children", [])

                        for child in children:
                            sub_data = child.get("data", {})
                            name = sub_data.get("display_name", "")
                            subscribers = sub_data.get("subscribers", 0)

                            if name and subscribers >= min_subscribers:
                                # Keep highest subscriber count if seen before
                                if name not in discovered or subscribers > discovered[name]:
                                    discovered[name] = subscribers

                    await asyncio.sleep(self.rate_limit_delay)

                except Exception as e:
                    logger.error(f"Error discovering subreddits for '{keyword}': {e}")
                    continue

            # Also do broad search to find where discussions happen
            try:
                url = f"{REDDIT_BASE_URL}/search.json"
                params = {"q": keywords[0], "limit": 25, "sort": "relevance"}

                async with session.get(
                    url, params=params, headers=self._headers
                ) as response:
                    if response.status == 200:
                        data = await response.json()
                        children = data.get("data", {}).get("children", [])
                        for child in children:
                            sub_name = child.get("data", {}).get("subreddit", "")
                            if sub_name and sub_name not in discovered:
                                discovered[sub_name] = 0  # Unknown subscriber count

                await asyncio.sleep(self.rate_limit_delay)

            except Exception as e:
                logger.error(f"Error in broad subreddit discovery: {e}")

        # Sort by subscribers, return top N
        sorted_subs = sorted(discovered.items(), key=lambda x: -x[1])[:max_results]
        result = [{"name": name, "subscribers": subs} for name, subs in sorted_subs]

        logger.info(f"Discovered {len(result)} subreddits: {[s['name'] for s in result]}")
        return result

    # ─── Comment Tracking ──────────────────────────────────────────────────────

    async def find_user_comment(
        self, post_url: str, username: str,
    ) -> Optional[dict]:
        """
        Find a specific user's comment on a Reddit post.

        Returns dict with {id, body, score, num_replies} or None.
        """
        # Normalize URL: strip trailing slash, append .json
        url = post_url.rstrip("/") + ".json"

        async with aiohttp.ClientSession() as session:
            try:
                async with session.get(url, headers=self._headers) as response:
                    if response.status != 200:
                        logger.warning(f"Failed to fetch post comments ({response.status}): {url}")
                        return None

                    data = await response.json()

                    # Reddit returns [post_listing, comments_listing]
                    if not isinstance(data, list) or len(data) < 2:
                        return None

                    comments = data[1].get("data", {}).get("children", [])
                    return self._find_comment_by_user(comments, username)

            except Exception as e:
                logger.error(f"Error fetching comments for {post_url}: {e}")
                return None

        await asyncio.sleep(self.rate_limit_delay)

    def _find_comment_by_user(
        self, comments: list[dict], username: str,
    ) -> Optional[dict]:
        """Recursively search comment tree for a comment by username."""
        target = username.lower()

        for child in comments:
            if child.get("kind") != "t1":
                continue

            comment_data = child.get("data", {})
            author = (comment_data.get("author") or "").lower()

            if author == target:
                replies_data = comment_data.get("replies")
                num_replies = 0
                if isinstance(replies_data, dict):
                    reply_children = replies_data.get("data", {}).get("children", [])
                    num_replies = len([r for r in reply_children if r.get("kind") == "t1"])

                return {
                    "id": comment_data.get("name", ""),  # fullname like t1_xxx
                    "body": comment_data.get("body", ""),
                    "score": comment_data.get("score", 0),
                    "num_replies": num_replies,
                }

            # Check nested replies
            replies_data = comment_data.get("replies")
            if isinstance(replies_data, dict):
                reply_children = replies_data.get("data", {}).get("children", [])
                found = self._find_comment_by_user(reply_children, username)
                if found:
                    return found

        return None

    # ─── Internal ─────────────────────────────────────────────────────────────

    async def _fetch_listing(
        self,
        url: str,
        params: dict,
        found_by: str = "",
    ) -> list[RedditPost]:
        """Fetch a Reddit listing endpoint and parse posts."""
        posts = []

        async with aiohttp.ClientSession() as session:
            try:
                async with session.get(
                    url, params=params, headers=self._headers
                ) as response:
                    if response.status != 200:
                        logger.warning(f"Reddit API error ({response.status}): {url}")
                        return []

                    data = await response.json()
                    children = data.get("data", {}).get("children", [])

                    for child in children:
                        if child.get("kind") != "t3":
                            continue

                        post_data = child.get("data", {})
                        score = post_data.get("score", 0)

                        if score < self.min_score:
                            continue

                        permalink = post_data.get("permalink", "")
                        post = RedditPost(
                            post_id=post_data.get("id", ""),
                            title=post_data.get("title", ""),
                            content=post_data.get("selftext", "") or post_data.get("title", ""),
                            author=post_data.get("author", "[deleted]"),
                            subreddit=post_data.get("subreddit", ""),
                            score=score,
                            url=f"{REDDIT_BASE_URL}{permalink}",
                            permalink=permalink,
                            created_utc=post_data.get("created_utc", 0.0),
                            num_comments=post_data.get("num_comments", 0),
                            found_by=found_by,
                        )
                        posts.append(post)

            except Exception as e:
                logger.error(f"Error fetching {url}: {e}")

        await asyncio.sleep(self.rate_limit_delay)
        return posts
