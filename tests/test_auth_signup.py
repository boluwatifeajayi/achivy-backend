async def test_signup_returns_a_live_session(client, signup_payload):
    response = await client.post("/v1/auth/signup", json=signup_payload())

    assert response.status_code == 201
    body = response.json()
    assert body["expiresIn"] == 900
    assert body["accessToken"]
    assert body["refreshToken"].startswith("rt_")
    assert body["user"]["handle"] == "mayao"
    assert body["user"]["name"] == "Maya Okonjo"


async def test_signup_response_holds_no_secrets(client, signup_payload):
    body = (await client.post("/v1/auth/signup", json=signup_payload())).json()

    serialised = str(body)
    assert "password" not in serialised
    assert "email" not in body["user"], "email is not part of the public User shape"


async def test_new_user_sees_their_own_stats(client, signup_payload):
    """Gated fields are present for yourself, and start at zero rather than absent."""
    body = (await client.post("/v1/auth/signup", json=signup_payload())).json()

    assert body["user"]["xp"] == 0
    assert body["user"]["level"] == 1
    assert body["user"]["streak"] == 0
    # Perspective fields are meaningless about yourself, so they are absent.
    assert "following" not in body["user"]
    assert "followsYou" not in body["user"]


async def test_duplicate_handle_is_409(client, signup_payload):
    await client.post("/v1/auth/signup", json=signup_payload())

    response = await client.post("/v1/auth/signup", json=signup_payload(email="other@hey.com"))

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "handle_taken"
    assert response.json()["error"]["field"] == "handle"


async def test_duplicate_email_is_409(client, signup_payload):
    await client.post("/v1/auth/signup", json=signup_payload())

    response = await client.post("/v1/auth/signup", json=signup_payload(handle="other"))

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "email_taken"


async def test_short_password_is_rejected(client, signup_payload):
    response = await client.post("/v1/auth/signup", json=signup_payload(password="short"))

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "validation_failed"
    assert error["field"] == "password"


async def test_terms_must_be_accepted(client, signup_payload):
    response = await client.post("/v1/auth/signup", json=signup_payload(agreedToTerms=False))

    assert response.status_code == 400
    assert response.json()["error"]["field"] == "agreedToTerms"


async def test_handle_is_normalised(client, signup_payload):
    """The client renders the sigil; we store the handle without it."""
    body = (await client.post("/v1/auth/signup", json=signup_payload(handle="@MayaO"))).json()

    assert body["user"]["handle"] == "mayao"


async def test_malformed_handle_is_rejected(client, signup_payload):
    response = await client.post("/v1/auth/signup", json=signup_payload(handle="a b!"))

    assert response.status_code == 400
    assert response.json()["error"]["field"] == "handle"


async def test_handle_availability(client, signup_payload):
    free = await client.get("/v1/auth/handle-available?handle=mayao")
    assert free.json() == {"available": True, "suggestions": []}

    await client.post("/v1/auth/signup", json=signup_payload())

    taken = await client.get("/v1/auth/handle-available?handle=mayao")
    body = taken.json()
    assert body["available"] is False
    assert body["suggestions"], "a taken handle should come with alternatives"


async def test_suggestions_are_themselves_available(client, signup_payload):
    """Offering a taken handle just moves the error one tap later."""
    await client.post("/v1/auth/signup", json=signup_payload())
    await client.post("/v1/auth/signup", json=signup_payload(email="a@b.com", handle="mayao1"))

    suggestions = (await client.get("/v1/auth/handle-available?handle=mayao")).json()["suggestions"]

    assert "mayao1" not in suggestions
