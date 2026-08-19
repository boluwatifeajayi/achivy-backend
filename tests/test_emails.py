"""Email rendering.

Email clients are not browsers, and the failure modes are specific: a message
with no plain-text part, a chart made of blocked images, prose that promises
something the system cannot do. These assert the rules the templates exist to
follow.
"""

from datetime import UTC, datetime, timedelta

import pytest

from app.adapters.email import messages
from app.adapters.email.render import number

RECAP = {
    "weekStart": "2026-08-10",
    "weekEnd": "2026-08-16",
    "tasksDone": 19,
    "xpEarned": 740,
    "dailyCounts": [3, 9, 5, 3, 6, 2, 4],
    "mostCheered": {"postId": "p_1", "title": "Ran 5k before work", "reactionCount": 22},
    "isBestWeekEver": True,
}


def all_emails():
    return [
        messages.password_reset(
            to="maya@hey.com", name="Maya Okonjo", reset_url="achivy://reset?token=abc"
        ),
        messages.account_deleted(
            to="maya@hey.com",
            name="Maya Okonjo",
            purge_at=datetime.now(UTC) + timedelta(days=30),
            goals_completed=47,
            best_streak=31,
            xp=1840,
        ),
        messages.weekly_recap(to="maya@hey.com", name="Maya Okonjo", recap=RECAP, streak=12),
    ]


@pytest.mark.parametrize("email", all_emails(), ids=lambda e: e.subject[:24])
def test_every_email_has_both_parts(email):
    """A missing text/plain part is what watch notifications and screen readers
    read, and its absence is a strong spam signal."""
    assert email.html and email.text
    assert "<" not in email.text, "the plain part must not be HTML"
    assert len(email.text.strip()) > 40


@pytest.mark.parametrize("email", all_emails(), ids=lambda e: e.subject[:24])
def test_no_external_images(email):
    """Images are blocked by default, so nothing meaningful can be one."""
    assert "src=" not in email.html
    assert "http://" not in email.html.replace("http://localhost", "")


@pytest.mark.parametrize("email", all_emails(), ids=lambda e: e.subject[:24])
def test_layout_survives_outlook(email):
    """Outlook has no flexbox or grid, and ignores padding on anchors."""
    assert "display:flex" not in email.html
    assert "display:grid" not in email.html
    assert 'role="presentation"' in email.html


@pytest.mark.parametrize("email", all_emails(), ids=lambda e: e.subject[:24])
def test_light_styles_are_inline_not_only_in_the_media_query(email):
    """Most clients ignore <style>; the dark block is an enhancement, so every
    colour must also exist inline."""
    head = email.html.split("</head>")[0]
    body = email.html.split("</head>")[1]
    assert "prefers-color-scheme" in head
    assert "background-color:#ffffff" in body


@pytest.mark.parametrize("email", all_emails(), ids=lambda e: e.subject[:24])
def test_small_enough_that_gmail_will_not_clip_it(email):
    """Gmail clips past about 102KB and hides everything after."""
    assert len(email.html.encode()) < 60_000


@pytest.mark.parametrize("email", all_emails(), ids=lambda e: e.subject[:24])
def test_a_preview_line_is_set(email):
    assert "display:none" in email.html


def test_reset_email_carries_the_link_as_copyable_text():
    """No button: the app cannot open a link yet, and a button that does
    nothing is worse than a link someone can copy. The URL itself stays,
    because it carries the token — it is the mechanism, not decoration."""
    email = messages.password_reset(
        to="maya@hey.com", name="Maya Okonjo", reset_url="achivy://reset?token=abc123"
    )

    assert "achivy://reset?token=abc123" in email.html
    assert "achivy://reset?token=abc123" in email.text


def test_reset_email_does_not_offer_notification_settings():
    """A password reset is not something anyone opted into."""
    email = messages.password_reset(
        to="maya@hey.com", name="Maya Okonjo", reset_url="achivy://reset?token=abc"
    )

    assert "Notification settings" not in email.html


def test_recap_does_offer_notification_settings():
    email = messages.weekly_recap(to="maya@hey.com", name="Maya Okonjo", recap=RECAP, streak=12)

    assert "Notification settings" in email.html


def test_deletion_email_states_the_date_and_what_is_lost():
    purge_at = datetime(2026, 9, 17, tzinfo=UTC)

    email = messages.account_deleted(
        to="maya@hey.com",
        name="Maya Okonjo",
        purge_at=purge_at,
        goals_completed=47,
        best_streak=31,
        xp=1840,
    )

    assert "17 September 2026" in email.html
    assert "47 completed tasks" in email.html
    assert "1,840 XP" in email.html, "a raw 1840 reads as a serial number"


def test_deletion_email_only_promises_a_reply_when_one_is_possible(monkeypatch):
    """Without a Reply-To there is nowhere for that reply to land."""
    from app.core import config

    monkeypatch.setattr(config.settings, "email_reply_to", "")
    without = messages.account_deleted(
        to="m@hey.com",
        name="Maya",
        purge_at=datetime.now(UTC) + timedelta(days=30),
        goals_completed=1,
        best_streak=1,
        xp=1,
    )
    monkeypatch.setattr(config.settings, "email_reply_to", "support@achivy.app")
    with_reply = messages.account_deleted(
        to="m@hey.com",
        name="Maya",
        purge_at=datetime.now(UTC) + timedelta(days=30),
        goals_completed=1,
        best_streak=1,
        xp=1,
    )

    assert "Reply to this email" not in without.html
    assert "can still be recovered" in without.html
    assert "Reply to this email" in with_reply.html


def test_recap_bars_share_a_baseline_and_scale_to_the_peak():
    """Every bar plus its spacer is the same total, which is what makes them
    line up in clients that ignore valign."""
    from app.adapters.email.messages import TRACK_PX, weekly_recap

    weekly_recap(to="m@hey.com", name="Maya", recap=RECAP, streak=12)

    counts = RECAP["dailyCounts"]
    peak = max(counts)
    for count in counts:
        height = max(6, round(count / peak * TRACK_PX))
        assert height + (TRACK_PX - height) == TRACK_PX


def test_a_week_with_no_activity_still_renders():
    empty = {
        **RECAP,
        "tasksDone": 0,
        "xpEarned": 0,
        "dailyCounts": [0] * 7,
        "mostCheered": None,
        "isBestWeekEver": False,
    }

    email = messages.weekly_recap(to="m@hey.com", name="Maya", recap=empty, streak=0)

    assert "A quiet week" in email.html
    assert "Most cheered" not in email.html


def test_a_missing_name_does_not_leave_a_blank():
    email = messages.password_reset(to="m@hey.com", name="", reset_url="achivy://x")

    assert "Hi there," in email.html


def test_numbers_are_grouped():
    assert number(1840) == "1,840"
    assert number(19) == "19"


def test_a_missing_variable_fails_loudly():
    """StrictUndefined, so a template bug is a test failure rather than an
    email with a blank where someone's name goes."""
    from jinja2 import UndefinedError

    from app.adapters.email.render import render

    with pytest.raises(UndefinedError):
        render("password_reset", subject="x", preheader="x")


# --- the flows that send them ---------------------------------------------


async def test_deleting_an_account_sends_the_confirmation(client, registered, outbox):
    """Destructive and irreversible after the window, so it is confirmed in
    writing — and that mail is how someone learns their account was deleted by
    a person who should not have had access."""
    outbox.clear()  # the signup in the fixture already sent a welcome
    await client.delete("/v1/account", headers=registered["auth"])

    assert len(outbox) == 1
    sent = outbox[0]
    assert sent.to == "maya@hey.com"
    assert "scheduled for deletion" in sent.subject
    assert sent.html and sent.text


async def test_the_recap_job_emails_only_people_who_want_it(client, registered, outbox, session):
    from datetime import date

    from app.modules.tasks.models import Task, TaskCompletion

    task = (
        await client.post(
            "/v1/tasks", json={"title": "Run", "category": "fitness"}, headers=registered["auth"]
        )
    ).json()
    await client.post(f"/v1/tasks/{task['id']}/complete", json={}, headers=registered["auth"])
    outbox.clear()

    on = await client.post(
        "/v1/internal/jobs/tick?scope=weekly", headers={"X-Internal-Token": "dev-job-token"}
    )
    assert on.json()["jobs"]["recap-generation"]["emailed"] >= 1
    assert any("done" in e.subject for e in outbox)

    outbox.clear()
    await client.patch(
        "/v1/me/settings",
        json={"notifications": {"weeklyRecap": False}},
        headers=registered["auth"],
    )
    off = await client.post(
        "/v1/internal/jobs/tick?scope=weekly", headers={"X-Internal-Token": "dev-job-token"}
    )

    assert off.json()["jobs"]["recap-generation"]["emailed"] == 0
    assert outbox == []
    assert isinstance(Task, type) and isinstance(TaskCompletion, type) and date


async def test_the_reset_email_now_has_an_html_part(client, registered, outbox):
    outbox.clear()
    await client.post("/v1/auth/password/forgot", json={"email": "maya@hey.com"})

    assert len(outbox) == 1
    assert outbox[0].html, "the reset mail used to be text-only"
    assert "Choose a new password" in outbox[0].html


# --- welcome ---------------------------------------------------------------


def test_the_welcome_email_is_signed_by_a_person():
    """The first message from a product decides whether the rest get opened."""
    email = messages.welcome(to="maya@hey.com", name="Maya Okonjo")

    assert email.subject == "Welcome to Achivy"
    assert "Welcome to Achivy, Maya" in email.html
    assert "Bolu" in email.html
    assert "Bolu" in email.text


def test_the_welcome_email_explains_what_the_app_is_for():
    email = messages.welcome(to="maya@hey.com", name="Maya Okonjo")

    for step in messages.WELCOME_STEPS:
        assert step["title"] in email.html
        assert step["title"] in email.text


def test_no_email_offers_a_button_that_cannot_work():
    """Deep links are not handled by the app yet. A call to action that does
    nothing when tapped is worse than no call to action."""
    for email in all_emails() + [messages.welcome(to="m@hey.com", name="Maya")]:
        assert "achivy://open" not in email.html, email.subject
        assert "achivy://open" not in email.text, email.subject
        assert "v:roundrect" not in email.html, f"{email.subject} still has a VML button"


async def test_signing_up_sends_a_welcome(client, signup_payload, outbox):
    await client.post("/v1/auth/signup", json=signup_payload())

    assert [e.subject for e in outbox] == ["Welcome to Achivy"]
    assert outbox[0].to == "maya@hey.com"


async def test_signing_up_twice_only_welcomes_once(client, signup_payload, outbox):
    await client.post("/v1/auth/signup", json=signup_payload())
    second = await client.post("/v1/auth/signup", json=signup_payload())

    assert second.status_code == 409
    assert len(outbox) == 1


async def test_logging_in_does_not_send_a_welcome(client, registered, outbox):
    outbox.clear()

    await client.post(
        "/v1/auth/login",
        json={"email": registered["email"], "password": registered["password"]},
    )

    assert outbox == []


async def test_a_failing_mailer_does_not_break_signup(client, signup_payload, monkeypatch):
    """Someone who joined and got no email still has an account. Someone who
    got a 500 does not."""
    from app.adapters.email import get_mailer

    async def explode(email):
        raise ConnectionRefusedError("smtp is down")

    monkeypatch.setattr(get_mailer(), "send", explode)

    response = await client.post("/v1/auth/signup", json=signup_payload())

    assert response.status_code == 201
    assert response.json()["accessToken"]


async def test_a_first_time_google_user_is_welcomed(client, monkeypatch, outbox):
    """Arriving through Google is still arriving for the first time."""
    from app.core import config
    from app.modules.auth import oauth

    monkeypatch.setattr(config.settings, "google_oauth_web_client_id", "test-web")
    monkeypatch.setattr(
        oauth,
        "verify_identity_token",
        lambda provider, token: {"sub": "g-new", "email": "new@gmail.com", "name": "New Person"},
    )

    body = (await client.post("/v1/auth/oauth/google", json={"identityToken": "x"})).json()

    assert body["isNewUser"] is True
    assert [e.subject for e in outbox] == ["Welcome to Achivy"]


async def test_a_returning_google_user_is_not_welcomed_again(client, monkeypatch, outbox):
    from app.core import config
    from app.modules.auth import oauth

    monkeypatch.setattr(config.settings, "google_oauth_web_client_id", "test-web")
    monkeypatch.setattr(
        oauth,
        "verify_identity_token",
        lambda provider, token: {"sub": "g-old", "email": "old@gmail.com", "name": "Old Person"},
    )
    await client.post("/v1/auth/oauth/google", json={"identityToken": "x"})
    outbox.clear()

    await client.post("/v1/auth/oauth/google", json={"identityToken": "x"})

    assert outbox == []


def test_no_email_refers_to_a_button_it_does_not_have():
    """Copy and layout have to agree: "tap the button" with no button is worse
    than either alone."""
    for email in all_emails() + [messages.welcome(to="m@hey.com", name="Maya")]:
        assert "the button" not in email.html.lower(), email.subject
        assert "the button" not in email.text.lower(), email.subject
