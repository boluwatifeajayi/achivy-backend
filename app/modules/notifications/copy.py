"""Push copy.

The same sentence arriving every morning stops being read within a week, so
each notification has several phrasings and rotates between them.

The choice is deterministic, not random: seeded on the recipient and the day.
Two people get different wording on the same morning, one person gets different
wording on consecutive mornings, and the same notification re-rendered gives the
same text — which is what makes it testable and keeps a retry from arriving with
different words than the first attempt.
"""

import hashlib
from datetime import date

Copy = tuple[str, str]

MORNING_NUDGE: list[Copy] = [
    ("Nothing on today's list", "Add one thing and get the day started."),
    ("Today is still empty", "What is the one thing worth finishing?"),
    ("No plan yet", "Pick one. It does not have to be big."),
    ("Blank slate", "Name one thing you want done by tonight."),
    ("Morning", "Nothing set for today yet — add one."),
]

PENDING_REMINDER: list[Copy] = [
    ("{count} still to do", "{first} is waiting."),
    ("Still on your list", "{first}, and {others} more."),
    ("{count} left today", "Start with {first}."),
    ("Halfway through the morning", "{first} has not moved yet."),
    ("Your list is waiting", "{count} to go."),
]

PENDING_REMINDER_ONE: list[Copy] = [
    ("One thing left", "{first}."),
    ("Still to do", "{first} — worth ten minutes?"),
    ("{first}", "Not done yet. Today is still young."),
    ("One left on the list", "{first}."),
]

STREAK_AT_RISK: list[Copy] = [
    ("Your {streak} day streak ends at midnight", "One task keeps it alive."),
    ("{streak} days, and a few hours left", "Anything on the list will do."),
    ("Do not lose {streak} days tonight", "One tick and it carries on."),
    ("{streak} day streak at risk", "Midnight is the deadline."),
]

BADGE_EARNED: list[Copy] = [
    ("Badge earned", "{label}."),
    ("New badge", "You have earned {label}."),
    ("{label}", "Earned just now."),
]

NEW_FOLLOWER: list[Copy] = [
    ("New follower", "{name} started following you."),
    ("{name} followed you", "They will see what you finish."),
    ("You have a new follower", "{name}."),
]

POST_REACTION: list[Copy] = [
    ("{name} reacted to your post", "{title}"),
    ("{name} cheered you on", "{title}"),
    ("{name} liked what you finished", "{title}"),
]

POST_COMMENT: list[Copy] = [
    ("{name} commented on your post", "{title}"),
    ("{name} left you a comment", "{title}"),
    ("{name} replied", "{title}"),
]

FRIEND_COMPLETED: list[Copy] = [
    ("{name} finished {title}", "Day {streak}."),
    ("{name} just ticked off {title}", "Your turn."),
    ("{name} is not slowing down", "{title} — day {streak}."),
]

NUDGE_RECEIVED: list[Copy] = [
    ("{name} nudged you", "{note}"),
    ("A nudge from {name}", "{note}"),
    ("{name} is asking after you", "{note}"),
]

CLIMB_PARTNER_LOGGED: list[Copy] = [
    ("{name} logged a session", "{title}"),
    ("{name} moved the bar", "{title}"),
    ("Progress on {title}", "{name} just logged one."),
]

CLIMB_INVITE: list[Copy] = [
    ("{name} wants to climb with you", "{title}"),
    ("Invitation from {name}", "{title}"),
]


def pick(variants: list[Copy], *, seed: str, day: date | None = None, **fields) -> Copy:
    """Choose a phrasing for this recipient, on this day, and fill it in.

    Anything the template asks for and the caller did not supply is left as an
    empty string rather than raising: a notification missing one detail is
    still worth sending.
    """
    key = f"{seed}:{(day or date.today()).isoformat()}"
    index = int(hashlib.sha256(key.encode()).hexdigest(), 16) % len(variants)
    title, body = variants[index]

    class _Blank(dict):
        def __missing__(self, _key: str) -> str:
            return ""

    filled = _Blank(fields)
    return title.format_map(filled).strip(), body.format_map(filled).strip()
