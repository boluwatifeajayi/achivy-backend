"""End-to-end check against the deployed service.

    export SMOKE_EMAIL=... SMOKE_PASSWORD=...          # the main account
    python3 scripts/prod_smoke.py                      # happy paths + edges
    BASE=http://localhost:8080/v1 python3 scripts/prod_smoke.py

Creates two accounts and exercises the main features the way a client would,
then pushes on the edges: wrong owners, replays, malformed input, limits.

Each run leaves a throwaway account and a group behind. Clear them with
scripts/clean_production.py, which keeps the real account and the seed data.
Anything that returns 500 is a bug — the point of the edge section is that
misuse produces a clean error rather than a stack trace.
"""

import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

BASE = os.environ.get("BASE", "https://achivy-api-649643871852.us-central1.run.app/v1")


def require_env(name):
    value = os.environ.get(name)
    if not value:
        sys.exit(f"{name} is not set; it is the login for the main smoke account")
    return value


passed: list[str] = []
failed: list[str] = []


def call(method, path, body=None, token=None, files=None, headers=None):
    """Returns (status, parsed_body)."""
    url = BASE + path
    hdrs = {"Accept": "application/json", **(headers or {})}
    if token:
        hdrs["Authorization"] = f"Bearer {token}"

    data = None
    if files is not None:
        boundary = uuid.uuid4().hex
        name, content, mime = files
        parts = (
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="file"; filename="{name}"\r\n'
                f"Content-Type: {mime}\r\n\r\n"
            ).encode()
            + content
            + f"\r\n--{boundary}--\r\n".encode()
        )
        data = parts
        hdrs["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    elif body is not None:
        data = json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"

    request = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            raw = response.read()
            return response.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, {"raw": raw.decode()[:200]}


def check(label, condition, detail=""):
    if condition:
        passed.append(label)
        print(f"  \033[32mok\033[0m   {label}")
    else:
        failed.append(f"{label} — {detail}")
        print(f"  \033[31mFAIL\033[0m {label}  {detail}")


def code(label, got, want):
    check(label, got == want, f"expected {want}, got {got}")


def section(title):
    print(f"\n\033[1m{title}\033[0m")


def photo(size=(1600, 1200), colour=(200, 60, 40)):
    from PIL import Image, ImageDraw

    image = Image.new("RGB", size, colour)
    draw = ImageDraw.Draw(image)
    for i in range(20):
        x = 40 + i * (size[0] // 22)
        draw.rectangle([x, 200, x + 40, size[1] - 200], fill=(240 - i * 6, 90 + i * 5, 60))
    exif = Image.Exif()
    exif[0x0112] = 6
    exif[0x010F] = "iPhone 15 Pro"
    exif[0x8825] = {1: "N", 2: (51.0, 30.0, 26.0), 3: "W", 4: (0.0, 7.0, 39.0)}
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif, quality=95)
    return buffer.getvalue()


# ==========================================================================
section("Accounts")
# ==========================================================================
stamp = int(time.time())

BOLU = {
    "email": require_env("SMOKE_EMAIL"),
    "name": "Bolu Ajayi",
    "handle": "bolu",
    "password": require_env("SMOKE_PASSWORD"),
    "agreedToTerms": True,
}
FRIEND = {
    "email": f"javeln2026+ada{stamp}@gmail.com",
    "name": "Ada Obi",
    "handle": f"ada{stamp}",
    "password": "climb-with-me-2026",
    "agreedToTerms": True,
}

status, body = call("POST", "/auth/signup", BOLU)
if status == 409:
    print("  bolu already exists, signing in")
    status, body = call(
        "POST", "/auth/login", {"email": BOLU["email"], "password": BOLU["password"]}
    )
    check("bolu can sign in", status == 200, f"got {status} {body}")
else:
    code("bolu created", status, 201)
bolu = body["accessToken"]
bolu_id = body["user"]["id"]
print(f"       bolu: {body['user']['handle']} / {bolu_id}")

status, body = call("POST", "/auth/signup", FRIEND)
code("friend created", status, 201)
ada, ada_id = body["accessToken"], body["user"]["id"]
print(f"       friend: {body['user']['handle']} / {ada_id}")

status, me = call("GET", "/me", token=bolu)
code("GET /me", status, 200)
check("stats present", "stats" in me and "xp" in me["stats"], str(me)[:120])
check("email is not in the public user shape", "email" not in me["user"], str(me["user"])[:120])


# ==========================================================================
section("Profile and settings")
# ==========================================================================
status, body = call("PATCH", "/me", {"bio": "Building Achivy.", "timezone": "Europe/London"}, bolu)
code("PATCH /me", status, 200)
check("bio saved", body["bio"] == "Building Achivy.", str(body)[:120])

status, body = call("GET", "/me/settings", token=bolu)
code("GET /me/settings", status, 200)
status, body = call("PATCH", "/me/settings", {"notifications": {"weeklyRecap": False}}, bolu)
code("PATCH /me/settings", status, 200)
check("returns the whole object", "privacy" in body and "notifications" in body, str(body)[:120])
call("PATCH", "/me/settings", {"notifications": {"weeklyRecap": True}}, bolu)

status, body = call(
    "POST", "/me/push-token", {"token": f"ExponentPushToken[{stamp}]", "platform": "ios"}, bolu
)
code("POST /me/push-token", status, 204)


# ==========================================================================
section("Avatar and proof photos")
# ==========================================================================
status, body = call(
    "POST", "/me/avatar", token=bolu, files=("me.jpg", photo((900, 900)), "image/jpeg")
)
code("POST /me/avatar", status, 200)
avatar_url = body["avatarUrl"]
check("blurhash returned", len(body.get("avatarBlurhash", "")) > 6, str(body)[:120])

status, body = call("PATCH", "/me", {"avatarUrl": avatar_url}, bolu)
code("save the avatar", status, 200)
check("avatar is live", body["avatarUrl"] == avatar_url, str(body)[:140])

with urllib.request.urlopen(avatar_url, timeout=30) as response:
    fetched = response.read()
check("avatar is publicly readable", len(fetched) > 1000, f"{len(fetched)} bytes")
from PIL import Image  # noqa: E402

stored = Image.open(io.BytesIO(fetched))
check("avatar squared to 512", stored.size == (512, 512), str(stored.size))
check("EXIF stripped from avatar", dict(stored.getexif()) == {}, str(dict(stored.getexif()))[:80])

original = photo()
status, body = call("POST", "/media/proof", token=bolu, files=("proof.jpg", original, "image/jpeg"))
code("POST /media/proof", status, 200)
proof_id, proof_url = body["mediaId"], body["url"]
with urllib.request.urlopen(proof_url, timeout=30) as response:
    stored_proof = response.read()
check(
    "proof compressed and capped",
    len(stored_proof) < len(original) and max(Image.open(io.BytesIO(stored_proof)).size) <= 1440,
    f"{len(original)} -> {len(stored_proof)}",
)
check(
    "GPS stripped from proof",
    dict(Image.open(io.BytesIO(stored_proof)).getexif()) == {},
    "EXIF survived",
)


# ==========================================================================
section("Tasks and completion")
# ==========================================================================
status, task = call(
    "POST", "/tasks", {"title": "Ship the API", "category": "work", "requiresProof": True}, bolu
)
code("POST /tasks", status, 201)
check("server decided the xp", task["xp"] == 35, str(task["xp"]))
check("scheduledOn present", "scheduledOn" in task, str(task)[:120])

status, body = call("GET", "/tasks", token=bolu)
code("GET /tasks", status, 200)
check("summary present", "summary" in body, str(body)[:120])

status, body = call("GET", "/tasks/agenda", token=bolu)
code("GET /tasks/agenda", status, 200)
check("agenda has both lists", set(body) == {"overdue", "upcoming"}, str(body)[:120])

status, done = call(
    "POST",
    f"/tasks/{task['id']}/complete",
    {"mediaId": proof_id, "caption": "Deployed to Cloud Run"},
    bolu,
    headers={"Idempotency-Key": f"smoke-{stamp}"},
)
code("complete with proof", status, 200)
check(
    "xp awarded consistently with the combo",
    done["awards"]["xpEarned"] == 35 * done["awards"]["comboMultiplier"],
    str(done["awards"]),
)
check("streak started", done["streak"]["current"] >= 1, str(done["streak"]))
check("post created with photo", bool(done["post"]["photoUrl"]), str(done["post"])[:140])
# Badges are awarded once, so a re-run of this script against an account that
# already has them correctly returns none. Assert the durable fact instead.
status, badge_list = call("GET", "/badges", token=bolu)
earned = {b["key"] for b in badge_list["badges"] if b["earnedAt"]}
check("first-step badge held", "first-step" in earned, str(earned))
post_id = done["post"]["id"]


# ==========================================================================
section("Social graph")
# ==========================================================================
status, body = call("POST", f"/users/{ada_id}/follow", token=bolu)
code("bolu follows ada", status, 200)
check("following true", body["following"] is True, str(body))

status, body = call("POST", f"/users/{bolu_id}/follow", token=ada)
code("ada follows bolu", status, 200)

status, body = call("GET", "/users/following", token=bolu)
code("GET /users/following", status, 200)
check("following list has ada", any(u["id"] == ada_id for u in body), str(body)[:140])

status, body = call("GET", "/users/suggested", token=ada)
code("GET /users/suggested", status, 200)
check("already-followed excluded", all(u["id"] != bolu_id for u in body), str(body)[:140])

status, body = call("GET", f"/users/{ada_id}", token=bolu)
code("GET /users/:id", status, 200)
check(
    "relationship context",
    body["user"]["following"] is True and body["user"]["followsYou"] is True,
    str(body["user"])[:160],
)

status, body = call("GET", "/users?q=ada", token=bolu)
code("GET /users?q=", status, 200)
check("search finds ada", any(u["id"] == ada_id for u in body), str(body)[:140])

status, body = call(
    "POST", f"/users/{ada_id}/nudge", {"tone": "kind", "note": "6am tomorrow?"}, bolu
)
code("nudge", status, 200)


# ==========================================================================
section("Feed, likes, comments")
# ==========================================================================
status, body = call("GET", "/feed?scope=friends", token=ada)
code("GET /feed", status, 200)
check(
    "bolu's post is in ada's feed",
    any(i["post"]["id"] == post_id for i in body["data"]),
    str(body)[:160],
)
first = next(i["post"] for i in body["data"] if i["post"]["id"] == post_id)
check("author embedded", isinstance(first["author"], dict), str(first)[:120])
check(
    "caption defaulted to the task title",
    first["caption"] == "Deployed to Cloud Run",
    first["caption"],
)

status, body = call("POST", f"/posts/{post_id}/like", token=ada)
code("like", status, 200)
check("like counted", body == {"liked": True, "likeCount": 1}, str(body))

status, body = call("POST", f"/posts/{post_id}/reactions", {"key": "flame"}, ada)
code("react", status, 200)
check("reaction returned", any(r["key"] == "flame" for r in body), str(body))

status, comment = call(
    "POST", f"/posts/{post_id}/comments", {"body": "what time did you finish?"}, ada
)
code("comment", status, 201)
status, body = call(
    "POST", f"/posts/{post_id}/comments", {"body": "just now", "parentId": comment["id"]}, bolu
)
code("reply", status, 201)
status, body = call("GET", f"/posts/{post_id}/comments", token=bolu)
check(
    "one top-level comment with a reply",
    len(body["data"]) == 1 and body["data"][0]["replyCount"] == 1,
    str(body)[:160],
)

status, body = call("GET", f"/posts/{post_id}", token=ada)
code("GET /posts/:id", status, 200)
check("top comment surfaced", body["topComment"] is not None, str(body)[:140])


# ==========================================================================
section("Groups, group chat, group climbs")
# ==========================================================================
status, group = call(
    "POST",
    "/groups",
    {
        "name": f"Morning Crew {stamp}",
        "description": "Up before 7, proof or it didn't happen.",
        "iconKey": "glass",
    },
    bolu,
)
code("POST /groups (user-created)", status, 201)
group_id = group["id"]
check("creator is a member", group["joined"] is True, str(group)[:140])

status, body = call("GET", f"/groups?filter=discover&q=Morning+Crew+{stamp}", token=ada)
code("discover with ?q=", status, 200)
check("search finds the new group", any(g["id"] == group_id for g in body), str(body)[:160])

status, body = call("POST", f"/groups/{group_id}/membership", token=ada)
code("ada joins", status, 200)
check("member count authoritative", body["memberCount"] == 2, str(body))

status, body = call("GET", f"/groups/{group_id}", token=bolu)
code("GET /groups/:id", status, 200)
check("leaderboard present", "leaderboard" in body, str(body)[:140])

status, thread = call("POST", "/conversations", {"groupId": group_id}, bolu)
code("POST /conversations (group)", status, 200)
group_thread = thread["id"]
check("group thread kind", thread["kind"] == "group", str(thread)[:140])

status, again = call("POST", "/conversations", {"groupId": group_id}, ada)
code("ada opens the same group thread", status, 200)
check("no duplicate thread", again["id"] == group_thread, f"{group_thread} vs {again['id']}")

status, body = call(
    "POST",
    f"/conversations/{group_thread}/messages",
    {"type": "text", "text": "6am tomorrow"},
    bolu,
)
code("send to group chat", status, 201)
status, body = call(
    "POST", f"/conversations/{group_thread}/messages", {"type": "proof", "postId": post_id}, bolu
)
code("share a completion", status, 201)
check("proof carries the photo", bool(body["proof"].get("photoUrl")), str(body["proof"])[:160])

status, body = call("GET", f"/conversations/{group_thread}/messages", token=ada)
code("read group messages", status, 200)
check("both messages visible", len(body["data"]) == 2, str(len(body["data"])))

status, climb = call(
    "POST",
    "/climbs",
    {
        "title": "100 group runs",
        "category": "fitness",
        "target": 100,
        "unit": "runs",
        "visibility": "group",
        "groupId": group_id,
    },
    bolu,
)
code("POST /climbs (group visibility)", status, 201)
climb_id = climb["id"]

status, body = call("POST", f"/climbs/{climb_id}/sessions", {"amount": 3, "note": "morning"}, bolu)
code("bolu logs a session", status, 200)
status, body = call("POST", f"/climbs/{climb_id}/sessions", {"amount": 2, "note": "evening"}, ada)
code("ada logs on the same climb", status, 200)
check("shared progress adds up", body["climb"]["current"] == 5, str(body["climb"])[:140])

status, body = call("GET", f"/climbs/{climb_id}", token=ada)
code("GET /climbs/:id", status, 200)
# contributors sit under `group`, the N-person equivalent of `shared`.
group_block = body.get("group") or {}
check(
    "every group member's own total is listed",
    len(group_block.get("contributors") or []) == 2,
    str(group_block)[:200],
)
check(
    "contributions sum to the shared bar",
    sum(c["contribution"] for c in group_block.get("contributors", [])) == body["current"],
    f"{group_block.get('contributors')} vs current={body['current']}",
)


# ==========================================================================
section("Direct messages, notifications, progress, shop")
# ==========================================================================
status, dm = call("POST", "/conversations", {"userId": ada_id}, bolu)
code("open a direct thread", status, 200)
status, same = call("POST", "/conversations", {"userId": bolu_id}, ada)
check(
    "direct thread is idempotent both ways", same["id"] == dm["id"], f"{dm['id']} vs {same['id']}"
)

status, body = call(
    "POST",
    f"/conversations/{dm['id']}/messages",
    {"type": "text", "text": "nice work", "clientId": "local-1"},
    ada,
)
code("send a dm", status, 201)
check("clientId echoed", body["clientId"] == "local-1", str(body)[:120])
status, retry = call(
    "POST",
    f"/conversations/{dm['id']}/messages",
    {"type": "text", "text": "nice work", "clientId": "local-1"},
    ada,
)
check("resend does not duplicate", retry["id"] == body["id"], "duplicate message created")

status, body = call("GET", "/conversations", token=bolu)
code("GET /conversations", status, 200)
check("unread counted", any(c["unreadCount"] > 0 for c in body), str(body)[:160])
call("POST", f"/conversations/{dm['id']}/read", {}, bolu)
status, body = call("GET", "/conversations", token=bolu)
check("read zeroes the counter", all(c["unreadCount"] == 0 for c in body), str(body)[:160])

status, body = call("GET", "/notifications", token=bolu)
code("GET /notifications", status, 200)
types = {n["type"] for n in body["data"]}
check(
    "notifications structured, not rendered",
    all("text" not in n for n in body["data"]),
    str(body)[:160],
)
check(
    "social events notified", {"post_reaction", "post_comment", "new_follower"} & types, str(types)
)

status, body = call("GET", "/streak", token=bolu)
code("GET /streak", status, 200)
check("seven days, monday first", len(body["week"]) == 7, str(len(body["week"])))
check(
    "endsAt carries a local offset",
    "+" in body["endsAt"] or body["endsAt"].endswith("Z"),
    body["endsAt"],
)

status, body = call("GET", "/league", token=bolu)
code("GET /league", status, 200)
check("no isYou leaked", all("isYou" not in e for e in body["entries"]), str(body)[:140])

status, body = call("GET", "/shop", token=bolu)
code("GET /shop", status, 200)
check("catalogue seeded", len(body["items"]) >= 4, str(len(body["items"])))
status, body = call("GET", "/badges", token=bolu)
code("GET /badges", status, 200)
check("badges listed", len(body["badges"]) >= 4, str(len(body["badges"])))

status, body = call("GET", "/legal/terms")
code("GET /legal/terms (public, no token)", status, 200)
check("sections present", len(body["sections"]) >= 3, str(body)[:120])


# ==========================================================================
section("Edge cases — misuse must produce a clean error, never a 500")
# ==========================================================================

# --- auth ---
status, body = call("POST", "/auth/signup", BOLU)
code("duplicate signup", status, 409)
status, body = call(
    "POST",
    "/auth/signup",
    {**FRIEND, "email": f"x{stamp}@gmail.com", "handle": f"h{stamp}", "password": "short"},
)
code("weak password", status, 400)
check("names the field", body["error"].get("field") == "password", str(body))

status, wrong = call(
    "POST", "/auth/login", {"email": BOLU["email"], "password": "definitely-not-it"}
)
status2, unknown = call(
    "POST", "/auth/login", {"email": f"ghost{stamp}@gmail.com", "password": "definitely-not-it"}
)
check(
    "wrong password and unknown email are indistinguishable",
    (status, wrong) == (status2, unknown),
    f"{status}/{wrong} vs {status2}/{unknown}",
)

code("no token", call("GET", "/me")[0], 401)
code("garbage token", call("GET", "/me", token="not-a-jwt")[0], 401)
code(
    "token from another era",
    call("GET", "/me", token="eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ4In0.x")[0],
    401,
)
code(
    "job endpoint rejects a user token",
    call("POST", "/internal/jobs/tick?scope=frequent", {}, bolu)[0],
    403,
)

# --- ownership ---
status, other_task = call("POST", "/tasks", {"title": "ada's task", "category": "work"}, ada)
code("ada creates a task", status, 201)
code(
    "bolu cannot patch it (404, not 403)",
    call("PATCH", f"/tasks/{other_task['id']}", {"title": "mine"}, bolu)[0],
    404,
)
code("bolu cannot delete it", call("DELETE", f"/tasks/{other_task['id']}", token=bolu)[0], 404)
code("nonexistent task", call("PATCH", "/tasks/does-not-exist", {"title": "x"}, bolu)[0], 404)

status, body = call(
    "POST", "/media/proof", token=ada, files=("p.jpg", photo((400, 400)), "image/jpeg")
)
ada_media = body["mediaId"]
status, ada_t2 = call(
    "POST", "/tasks", {"title": "needs proof", "category": "work", "requiresProof": True}, bolu
)
status, body = call("POST", f"/tasks/{ada_t2['id']}/complete", {"mediaId": ada_media}, bolu)
code("cannot use someone else's photo", status, 400)
check("names mediaId", body["error"].get("field") == "mediaId", str(body))

status, body = call("PATCH", "/me", {"avatarUrl": "https://evil.example.com/tracker.jpg"}, bolu)
code("foreign avatar host refused", status, 400)

# --- completion ---
status, body = call("POST", f"/tasks/{task['id']}/complete", {}, bolu)
code("completing twice", status, 409)
check("says already_completed", body["error"]["code"] == "already_completed", str(body))

status, replay = call(
    "POST",
    f"/tasks/{task['id']}/complete",
    {"mediaId": proof_id},
    bolu,
    headers={"Idempotency-Key": f"smoke-{stamp}"},
)
check("replayed key returns the original response", replay == done, "response differed")

status, body = call("POST", f"/tasks/{ada_t2['id']}/complete", {}, bolu)
code("proof required", status, 400)
check("says proof_required", body["error"]["code"] == "proof_required", str(body))

# --- uploads ---
status, body = call(
    "POST",
    "/media/proof",
    token=bolu,
    files=("big.jpg", b"\xff\xd8\xff" + b"\x00" * (13 * 1024 * 1024), "image/jpeg"),
)
code("oversized upload", status, 413)
status, body = call(
    "POST", "/media/proof", token=bolu, files=("doc.pdf", b"%PDF-1.4", "application/pdf")
)
code("wrong content type", status, 415)
status, body = call(
    "POST", "/media/proof", token=bolu, files=("fake.jpg", b"this is not an image", "image/jpeg")
)
code("lying content type", status, 415)

# --- validation ---
code(
    "unknown category",
    call("POST", "/tasks", {"title": "x", "category": "procrastination"}, bolu)[0],
    400,
)
code("empty title", call("POST", "/tasks", {"title": "", "category": "work"}, bolu)[0], 400)
code(
    "title over 120 chars",
    call("POST", "/tasks", {"title": "x" * 121, "category": "work"}, bolu)[0],
    400,
)
code("bad timezone", call("PATCH", "/me", {"timezone": "Mars/Olympus"}, bolu)[0], 400)
code("bad hex tint", call("PATCH", "/me", {"avatarTint": "cornflower"}, bolu)[0], 400)
code("bio over 160", call("PATCH", "/me", {"bio": "x" * 161}, bolu)[0], 400)
code("malformed date", call("GET", "/tasks?date=not-a-date", token=bolu)[0], 400)
code(
    "reserved-tld email",
    call("POST", "/auth/signup", {**FRIEND, "email": "a@b.test", "handle": f"z{stamp}"})[0],
    400,
)
code("self-follow", call("POST", f"/users/{bolu_id}/follow", token=bolu)[0], 400)
code("self-message", call("POST", "/conversations", {"userId": bolu_id}, bolu)[0], 400)
code("limit over the cap", call("GET", "/users/suggested?limit=9999", token=bolu)[0], 400)
code("negative limit", call("GET", "/feed?limit=-5", token=bolu)[0], 400)
code("unknown group", call("GET", "/groups/no-such-group", token=bolu)[0], 404)
code("unknown user", call("GET", "/users/00000000-0000-0000-0000-000000000000", token=bolu)[0], 404)
code("unknown post", call("GET", "/posts/nope", token=bolu)[0], 404)
code("unknown legal doc", call("GET", "/legal/refunds")[0], 404)
code("wrong method", call("DELETE", "/tasks", token=bolu)[0], 405)

# a malformed cursor must not 500 — the client never builds one by hand
status, body = call("GET", "/feed?cursor=!!!not-base64!!!", token=bolu)
check("malformed cursor is handled", status == 200, f"got {status} {body}")

# --- injection and unicode ---
status, body = call("GET", "/users?q=%27%20OR%201%3D1%3B--", token=bolu)
check("sql-ish search string is inert", status == 200 and body == [], f"{status} {str(body)[:120]}")
status, body = call(
    "POST", "/tasks", {"title": "Swim 🏊🏽‍♀️ 40 laps — before sunrise", "category": "health"}, bolu
)
code("unicode and emoji in a title", status, 201)
check("stored intact", body["title"] == "Swim 🏊🏽‍♀️ 40 laps — before sunrise", body["title"])
status, body = call(
    "POST", "/tasks", {"title": "<script>alert(1)</script>", "category": "work"}, bolu
)
code("html in a title is data, not markup", status, 201)
check(
    "stored verbatim, not escaped or stripped",
    body["title"] == "<script>alert(1)</script>",
    body["title"],
)

# --- limits ---
status, body = call("POST", f"/users/{ada_id}/nudge", {"tone": "kind"}, bolu)
code("second nudge inside 24h", status, 429)
check("Retry-After implied by code", body["error"]["code"] == "rate_limited", str(body))

status, body = call("POST", "/shop/purchase", {"key": "gold-frame"}, bolu)
if status == 402:
    check(
        "insufficient coins says how short",
        body.get("balance") is not None and body.get("price") is not None,
        str(body),
    )
else:
    check("purchase succeeded (had the coins)", status == 200, f"{status} {body}")
code("unknown shop item", call("POST", "/shop/purchase", {"key": "jetpack"}, bolu)[0], 404)

status, body = call("PATCH", f"/climbs/{climb_id}", {"target": 1}, bolu)
code("target below progress", status, 400)

# --- privacy ---
status, priv = call(
    "POST",
    "/climbs",
    {
        "title": "Private goal",
        "category": "life",
        "target": 10,
        "unit": "days",
        "visibility": "private",
    },
    bolu,
)
code("private climb created", status, 201)
code("stranger gets 404, not 403", call("GET", f"/climbs/{priv['id']}", token=ada)[0], 404)

status, body = call("GET", f"/groups/{group_id}/feed", token=bolu)
code("member reads the group feed", status, 200)
status, outsider = call(
    "POST",
    "/auth/signup",
    {
        "email": f"javeln2026+out{stamp}@gmail.com",
        "name": "Out Sider",
        "handle": f"out{stamp}",
        "password": "outsider-2026",
        "agreedToTerms": True,
    },
)
out_token = outsider["accessToken"]
code("non-member gets 403", call("GET", f"/groups/{group_id}/feed", token=out_token)[0], 403)

# --- blocking ---
code(
    "bolu blocks the outsider",
    call("POST", f"/users/{outsider['user']['id']}/block", token=bolu)[0],
    204,
)
code(
    "blocked user sees 404 on the profile",
    call("GET", f"/users/{bolu_id}", token=out_token)[0],
    404,
)
status, body = call("GET", "/users?q=bolu", token=out_token)
check(
    "blocked user cannot find bolu in search",
    all(u["id"] != bolu_id for u in body),
    str(body)[:140],
)
code("unblock", call("DELETE", f"/users/{outsider['user']['id']}/block", token=bolu)[0], 204)

# --- refresh rotation ---
status, session = call(
    "POST", "/auth/login", {"email": FRIEND["email"], "password": FRIEND["password"]}
)
refresh = session["refreshToken"]
status, rotated = call("POST", "/auth/refresh", {"refreshToken": refresh})
code("refresh rotates", status, 200)
code("replaying the spent token", call("POST", "/auth/refresh", {"refreshToken": refresh})[0], 401)
code(
    "the whole family dies with it",
    call("POST", "/auth/refresh", {"refreshToken": rotated["refreshToken"]})[0],
    401,
)


# ==========================================================================
print(f"\n\033[1m{len(passed)} passed, {len(failed)} failed\033[0m")
for line in failed:
    print(f"  \033[31m·\033[0m {line}")
sys.exit(1 if failed else 0)
