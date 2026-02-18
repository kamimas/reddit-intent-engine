"""
Comment tracker — checks approved leads for posted comments and tracks engagement.

After a user approves a lead and posts a comment on Reddit, this module:
1. Looks for the user's comment on the post
2. Records engagement (score, replies)
3. Marks high-performing comments as "gold" for few-shot learning
"""

from __future__ import annotations

import logging

from backend.intent.reddit import RedditClient
from backend.intent.store import LeadStore

logger = logging.getLogger(__name__)

GOLD_SCORE_THRESHOLD = 3
GOLD_REPLIES_THRESHOLD = 1


class CommentTracker:

    def __init__(self, store: LeadStore, reddit: RedditClient):
        self.store = store
        self.reddit = reddit

    async def track_all(self, max_age_days: int = 7) -> dict:
        username = self.store.get_setting("reddit_username")
        if not username:
            logger.info("No Reddit username set — skipping comment tracking")
            return {"checked": 0, "found": 0, "updated": 0, "new_gold": 0}

        leads = self.store.get_approved_leads_for_tracking(max_age_days=max_age_days)

        stats = {"checked": 0, "found": 0, "updated": 0, "new_gold": 0}

        for lead in leads:
            stats["checked"] += 1

            result = await self.reddit.find_user_comment(lead.post_url, username)
            if result is None:
                # Record that we checked, even though no comment was found
                self.store.mark_lead_checked(lead.id)
                continue

            stats["found"] += 1

            is_gold = (
                result["score"] >= GOLD_SCORE_THRESHOLD
                or result["num_replies"] >= GOLD_REPLIES_THRESHOLD
            )

            # Only count as updated if something changed
            if (
                lead.posted_comment_id != result["id"]
                or lead.comment_score != result["score"]
                or lead.comment_replies != result["num_replies"]
                or lead.is_gold != is_gold
            ):
                self.store.update_lead_tracking(
                    lead_id=lead.id,
                    posted_comment_id=result["id"],
                    comment_score=result["score"],
                    comment_replies=result["num_replies"],
                    is_gold=is_gold,
                )
                stats["updated"] += 1

                if is_gold and not lead.is_gold:
                    stats["new_gold"] += 1

        logger.info(
            f"Comment tracking: checked={stats['checked']}, found={stats['found']}, "
            f"updated={stats['updated']}, new_gold={stats['new_gold']}"
        )
        return stats
