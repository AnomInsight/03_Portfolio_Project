# Settings and per-test state reset live in conftest.py.
from fastapi.testclient import TestClient

from src import api as api


client = TestClient(api.app)


def test_health_is_public():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_chat_is_public_and_ignores_the_legacy_key(monkeypatch):
    """The API is deliberately public; the original frontend still sends x-api-key."""
    monkeypatch.setattr(api, "generate_llm_reply", lambda session_id, user_text: "mocked reply")
    assert client.post("/chat", json={"message": "hi"}).status_code == 200
    assert client.post("/chat", json={"message": "hi"}, headers={"x-api-key": "anything"}).status_code == 200
    assert client.get("/client-key").json() == {"api_key": ""}


def test_chat_with_valid_api_key_no_history(monkeypatch):
    monkeypatch.setattr(api, "generate_llm_reply", lambda session_id, user_text: "mocked reply")

    r = client.post(
        "/chat?include_history=false",
        json={"message": "hello"},
        headers={"x-api-key": "test-backend-key"},
    )

    assert r.status_code == 200
    body = r.json()
    assert body["message"] == "mocked reply"
    assert "session_id" in body
    assert "history" not in body  # excluded because response_model_exclude_none=True


def test_chat_with_valid_api_key_with_history(monkeypatch):
    monkeypatch.setattr(api, "generate_llm_reply", lambda session_id, user_text: "mocked reply")

    r = client.post(
        "/chat?include_history=true",
        json={"message": "hello"},
        headers={"x-api-key": "test-backend-key"},
    )

    assert r.status_code == 200
    body = r.json()
    assert "history" in body
    assert len(body["history"]) == 2
    assert body["history"][0]["role"] == "user"
    assert body["history"][1]["role"] == "assistant"


def test_rate_limit(monkeypatch):
    monkeypatch.setattr(api, "generate_llm_reply", lambda session_id, user_text: "mocked reply")
    monkeypatch.setattr(api, "RATE_LIMIT_COUNT", 1)
    monkeypatch.setattr(api, "RATE_LIMIT_WINDOW_SEC", 60)

    headers = {"x-api-key": "test-backend-key"}

    r1 = client.post("/chat", json={"message": "first"}, headers=headers)
    r2 = client.post("/chat", json={"message": "second"}, headers=headers)

    assert r1.status_code == 200
    assert r2.status_code == 429
    assert r2.json()["detail"] == "Too many requests"


def test_order_counts_ranks_without_exposing_numbers(monkeypatch):
    """The menu badge needs the ordering; it must not leak sales volume."""
    monkeypatch.setattr(
        api, "order_counts", {api.PIZZA_NAMES[2]: 9, api.PIZZA_NAMES[0]: 4}
    )

    r = client.get("/order-counts")

    assert r.status_code == 200
    body = r.json()
    # Only ordered pizzas appear, most-ordered first.
    assert [item["pizza"] for item in body["ranked"]] == [
        api.PIZZA_NAMES[2],
        api.PIZZA_NAMES[0],
    ]
    assert [item["rank"] for item in body["ranked"]] == [1, 2]
    # No count, under any key, anywhere in the payload.
    assert "9" not in r.text and "count" not in r.text.lower()


def test_order_counts_empty_when_nothing_ordered(monkeypatch):
    """No orders must mean no badge, not an arbitrarily crowned pizza."""
    monkeypatch.setattr(api, "order_counts", {})

    r = client.get("/order-counts")

    assert r.status_code == 200
    assert r.json() == {"ranked": []}
