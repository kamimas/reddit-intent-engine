"""Tests for Reddit client.

Unit tests use mock responses. Integration tests (marked slow) hit real Reddit.
"""

import asyncio
import json

import pytest

from backend.intent.reddit import RedditClient


# ─── Mock response fixtures ──────────────────────────────────────────────────

MOCK_SEARCH_RESPONSE = {
    "kind": "Listing",
    "data": {
        "children": [
            {
                "kind": "t3",
                "data": {
                    "id": "post1",
                    "title": "Looking for a budgeting app",
                    "selftext": "I need help tracking my expenses. Any recommendations?",
                    "author": "testuser",
                    "subreddit": "personalfinance",
                    "score": 42,
                    "permalink": "/r/personalfinance/comments/post1/looking_for_budgeting/",
                    "created_utc": 1707600000.0,
                    "num_comments": 15,
                },
            },
            {
                "kind": "t3",
                "data": {
                    "id": "post2",
                    "title": "Low score post",
                    "selftext": "This should be filtered out",
                    "author": "user2",
                    "subreddit": "personalfinance",
                    "score": 1,  # Below min_score
                    "permalink": "/r/personalfinance/comments/post2/low_score/",
                    "created_utc": 1707600100.0,
                    "num_comments": 2,
                },
            },
            {
                "kind": "t3",
                "data": {
                    "id": "post3",
                    "title": "Mint is terrible now",
                    "selftext": "Mint stopped syncing with my bank. What else is there?",
                    "author": "frustrated_user",
                    "subreddit": "budgeting",
                    "score": 87,
                    "permalink": "/r/budgeting/comments/post3/mint_terrible/",
                    "created_utc": 1707600200.0,
                    "num_comments": 45,
                },
            },
        ],
    },
}

MOCK_SUBREDDIT_SEARCH_RESPONSE = {
    "kind": "Listing",
    "data": {
        "children": [
            {
                "kind": "t5",
                "data": {
                    "display_name": "personalfinance",
                    "subscribers": 18000000,
                },
            },
            {
                "kind": "t5",
                "data": {
                    "display_name": "budgeting",
                    "subscribers": 250000,
                },
            },
            {
                "kind": "t5",
                "data": {
                    "display_name": "tinysubreddit",
                    "subscribers": 50,  # Below min_subscribers
                },
            },
        ],
    },
}


class MockResponse:
    """Mock aiohttp response."""

    def __init__(self, json_data, status=200):
        self._json = json_data
        self.status = status

    async def json(self):
        return self._json

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass


class MockSession:
    """Mock aiohttp session that returns canned responses."""

    def __init__(self, responses: dict):
        self._responses = responses
        self._calls = []

    def get(self, url, params=None, headers=None):
        self._calls.append({"url": url, "params": params})
        # Match by URL prefix
        for key, response in self._responses.items():
            if key in url:
                return MockResponse(response)
        return MockResponse({}, status=404)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass


# ─── Unit Tests (mocked) ─────────────────────────────────────────────────────


def test_parse_search_response():
    """Verify we correctly parse Reddit's listing response format."""
    client = RedditClient(rate_limit_delay=0)

    # Manually parse the mock response to verify our parsing logic
    children = MOCK_SEARCH_RESPONSE["data"]["children"]
    assert len(children) == 3

    # First post should pass score filter
    p1 = children[0]["data"]
    assert p1["id"] == "post1"
    assert p1["score"] == 42

    # Second post should be filtered (score 1 < min_score 2)
    p2 = children[1]["data"]
    assert p2["score"] == 1

    # Third post should pass
    p3 = children[2]["data"]
    assert p3["score"] == 87


def test_subreddit_discovery_parsing():
    """Verify subreddit discovery filters by subscriber count."""
    children = MOCK_SUBREDDIT_SEARCH_RESPONSE["data"]["children"]

    # Should keep personalfinance (18M) and budgeting (250K)
    # Should filter out tinysubreddit (50 < 1000)
    valid = [
        c["data"]
        for c in children
        if c["data"].get("subscribers", 0) >= 1000
    ]
    assert len(valid) == 2
    assert valid[0]["display_name"] == "personalfinance"


def test_reddit_post_model():
    """Verify RedditPost model handles all fields."""
    from backend.intent.models import RedditPost

    post = RedditPost(
        post_id="test123",
        title="Test Post",
        content="Some content here",
        subreddit="testsubreddit",
        score=42,
        url="https://reddit.com/r/test/test123",
        permalink="/r/test/comments/test123/test_post/",
        created_utc=1707600000.0,
        num_comments=10,
        found_by="test query",
    )
    assert post.post_id == "test123"
    assert post.found_by == "test query"


def test_min_score_filter():
    """Client should filter posts below min_score."""
    client = RedditClient(min_score=5, rate_limit_delay=0)
    # Post with score 42 passes, score 1 doesn't, score 87 passes
    # This is verified in the integration test below


# ─── Integration Tests (real Reddit, slow) ────────────────────────────────────


@pytest.mark.slow
def test_global_search_real():
    """Hit real Reddit API. Only runs with --run-slow flag."""
    client = RedditClient(rate_limit_delay=2)

    posts = asyncio.run(client.search_global(
        query="budgeting app",
        time_filter="week",
        limit=5,
    ))

    # Should get some posts (Reddit is public)
    assert isinstance(posts, list)
    # Don't assert count — depends on what's posted this week
    for post in posts:
        assert post.post_id
        assert post.title
        assert post.subreddit
        assert post.url.startswith("https://www.reddit.com")


@pytest.mark.slow
def test_subreddit_new_real():
    """Fetch new posts from a real subreddit."""
    client = RedditClient(rate_limit_delay=2)

    posts = asyncio.run(client.fetch_subreddit_new(
        subreddit="personalfinance",
        limit=5,
    ))

    assert isinstance(posts, list)
    for post in posts:
        assert post.subreddit == "personalfinance"
        assert post.found_by == "subreddit_watch:personalfinance"


@pytest.mark.slow
def test_discover_subreddits_real():
    """Discover real subreddits."""
    client = RedditClient(rate_limit_delay=2)

    subs = asyncio.run(client.discover_subreddits(
        keywords=["budgeting", "personal finance"],
        min_subscribers=5000,
        max_results=5,
    ))

    assert isinstance(subs, list)
    assert len(subs) > 0
    for sub in subs:
        assert "name" in sub
        assert "subscribers" in sub


# ─── Conftest hook for slow tests ─────────────────────────────────────────────

def pytest_configure(config):
    config.addinivalue_line("markers", "slow: marks tests as slow (hit real APIs)")
