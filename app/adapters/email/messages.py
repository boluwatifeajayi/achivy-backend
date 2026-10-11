"""The emails the product actually sends.

Each one builds its own context and returns a ready Email, so the services that
send them do not carry any presentation.
"""

import logging
from datetime import date

from app.adapters.email.base import Email
from app.adapters.email.render import first_name, number, render
from app.core.config import settings

log = logging.getLogger(__name__)

DAY_INITIALS = ["M", "T", "W", "T", "F", "S", "S"]
# The track is a fixed height so every column shares a baseline; a bar is the
# track minus its spacer.
TRACK_PX = 52
MIN_BAR_PX = 6


def password_reset(*, to: str, name: str, code: str) -> Email:
    html, text = render(
        "password_reset",
        subject="Your Achivy reset code",
        preheader=(
            f"Your code is {code}. It expires in {settings.password_reset_ttl_minutes} minutes."
        ),
        first_name=first_name(name),
        email=to,
        code=code,
        expires_minutes=settings.password_reset_ttl_minutes,
    )
    return Email(to=to, subject="Your Achivy reset code", text=text, html=html)


def account_delete_code(*, to: str, name: str, code: str) -> Email:
    html, text = render(
        "account_delete_code",
        subject="Confirm deleting your Achivy account",
        preheader=(
            f"Your code is {code}. It expires in {settings.password_reset_ttl_minutes} minutes."
        ),
        first_name=first_name(name),
        email=to,
        code=code,
        expires_minutes=settings.password_reset_ttl_minutes,
    )
    return Email(to=to, subject="Confirm deleting your Achivy account", text=text, html=html)


def account_deleted(
    *, to: str, name: str, goals_completed: int, best_streak: int, xp: int
) -> Email:
    html, text = render(
        "account_deleted",
        subject="Your Achivy account has been deleted",
        preheader="It's gone for good, and your email can be used to sign up again.",
        first_name=first_name(name),
        email=to,
        goals_completed=number(goals_completed),
        goals_completed_raw=goals_completed,
        best_streak=number(best_streak),
        xp=number(xp),
    )
    return Email(
        to=to,
        subject="Your Achivy account has been deleted",
        text=text,
        html=html,
    )


def _headline(tasks: int, is_best: bool) -> str:
    if is_best and tasks:
        return "Your best week yet"
    if tasks == 0:
        return "A quiet week"
    if tasks >= 15:
        return "You were relentless"
    return "Here is how the week went"


def weekly_recap(*, to: str, name: str, recap: dict, streak: int) -> Email:
    """The Sunday wrap, as an email.

    The bar chart is table cells with background colours rather than an image:
    images are blocked by default in most clients, and a chart nobody can see
    is worse than no chart.
    """
    counts = recap.get("dailyCounts") or [0] * 7
    peak = max(counts) or 1
    days = []
    for index, count in enumerate(counts):
        height = max(MIN_BAR_PX, round(count / peak * TRACK_PX)) if count else MIN_BAR_PX
        days.append(
            {
                "initial": DAY_INITIALS[index],
                "count": count,
                "height": height,
                "spacer": TRACK_PX - height,
                "is_best": bool(count) and count == peak,
            }
        )

    tasks_done = recap.get("tasksDone", 0)
    # The neutral tile is near-black, which vanishes on a dark background, so
    # it carries the .text class and lets the dark override flip it. The blue
    # and orange are legible either way and keep their own colour.
    tiles = [
        {"value": number(tasks_done), "label": "tasks done", "colour": "#14131a", "cls": "text"},
        {
            "value": number(recap.get("xpEarned", 0)),
            "label": "XP earned",
            "colour": "#2f6bed",
            "cls": "",
        },
        {"value": number(streak), "label": "day streak", "colour": "#e2683c", "cls": ""},
    ]

    week_start = recap.get("weekStart")
    week_label = "Last week"
    if week_start:
        week_label = f"Week of {date.fromisoformat(week_start).strftime('%-d %B')}"

    cheered = recap.get("mostCheered")
    most_cheered = (
        {"title": cheered.get("title") or "A completion", "count": cheered.get("reactionCount", 0)}
        if cheered
        else None
    )

    headline = _headline(tasks_done, recap.get("isBestWeekEver", False))
    html, text = render(
        "weekly_recap",
        subject=f"{week_label}: {tasks_done} done, {recap.get('xpEarned', 0)} XP",
        preheader=headline,
        show_settings_link=True,
        first_name=first_name(name),
        email=to,
        week_label=week_label,
        headline=headline,
        tiles=tiles,
        days=days,
        max_day=peak if any(counts) else 0,
        most_cheered=most_cheered,
    )
    return Email(
        to=to,
        subject=f"{week_label}: {tasks_done} done, {recap.get('xpEarned', 0)} XP",
        text=text,
        html=html,
    )


WELCOME_STEPS = [
    {
        "title": "Set one thing for tomorrow",
        "body": "Not ten. One you will actually do, so day one ends with it ticked.",
    },
    {
        "title": "Tick it off, with proof if it matters",
        "body": "A photo turns a claim into a fact, and your streak starts counting.",
    },
    {
        "title": "Bring someone with you",
        "body": "Goals you tell people about get finished. That is most of the trick.",
    },
]


def welcome(*, to: str, name: str) -> Email:
    """Sent once, when the account is created.

    Signed by a person, because the first message from a product is the one
    that decides whether the rest get opened.
    """
    subject = "Welcome to Achivy"
    html, text = render(
        "welcome",
        subject=subject,
        preheader="Set one thing for tomorrow. That is the whole idea.",
        first_name=first_name(name),
        email=to,
        steps=WELCOME_STEPS,
    )
    return Email(to=to, subject=subject, text=text, html=html)
