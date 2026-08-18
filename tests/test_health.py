async def test_health_is_shallow_by_default(client):
    """The default path must not touch storage: an uptime check every minute
    would otherwise spend most of the monthly free Class B allowance."""
    response = await client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["checks"] == {"database": "ok"}
    assert body["env"] == "test"


async def test_deep_health_probes_storage(client):
    response = await client.get("/health?deep=true")

    assert response.status_code == 200
    assert response.json()["checks"] == {"database": "ok", "storage": "ok"}


async def test_unknown_route_uses_the_error_envelope(client):
    response = await client.get("/nope")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_wrong_method_is_not_reported_as_not_found(client):
    response = await client.delete("/health")

    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"
