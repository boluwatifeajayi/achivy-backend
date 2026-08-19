"""Send one of each email into Mailpit so they can be looked at.

docker compose run --rm api python scripts/preview_emails.py
open http://localhost:8025
"""

import asyncio
from datetime import UTC, datetime, timedelta

from app.adapters.email import get_mailer, messages

RECAP = {
    "weekStart": "2026-08-10",
    "weekEnd": "2026-08-16",
    "tasksDone": 19,
    "xpEarned": 740,
    "leagueRank": 3,
    "bestDay": "2026-08-12",
    "dailyCounts": [3, 9, 5, 3, 6, 2, 4],
    "mostCheered": {"postId": "p_44", "title": "Ran 5k before work", "reactionCount": 22},
    "isBestWeekEver": True,
}


async def main() -> None:
    mailer = get_mailer()

    await mailer.send(messages.welcome(to="maya@hey.com", name="Maya Okonjo"))
    await mailer.send(
        messages.password_reset(
            to="maya@hey.com",
            name="Maya Okonjo",
            reset_url="achivy://reset-password?token=dv5V6qa1PQLxVyowOyhttxKyxpN8qD",
        )
    )
    await mailer.send(
        messages.weekly_recap(to="maya@hey.com", name="Maya Okonjo", recap=RECAP, streak=12)
    )
    await mailer.send(
        messages.account_deleted(
            to="maya@hey.com",
            name="Maya Okonjo",
            purge_at=datetime.now(UTC) + timedelta(days=30),
            goals_completed=47,
            best_streak=31,
            xp=1840,
        )
    )
    print("sent 3 previews — open http://localhost:8025")


if __name__ == "__main__":
    asyncio.run(main())
