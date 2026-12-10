"""Regression tests for the 2026-12-08 hardening (R1-R9 in docs/security/).
Deterministic: fake model, fake clock, no network, data/ never written."""
import re
import threading
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from src import api

client = TestClient(api.app)
ROOT = Path(__file__).resolve().parents[1]


class FakeLLM:
    def __init__(self, reply="ok", tokens=0):
        self.reply, self.tokens, self.calls = reply, tokens, []
        self.chat = NS(completions=NS(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        return NS(choices=[NS(message=NS(content=self.reply), finish_reason="stop")], usage=NS(total_tokens=self.tokens))


@pytest.fixture
def llm(monkeypatch):
    fake = FakeLLM()
    monkeypatch.setattr(api, "client", fake)
    return fake


@pytest.fixture
def clock(monkeypatch):
    """A controllable clock for every time-based rule."""
    state = {"t": api._now()}
    monkeypatch.setattr(api, "_now", lambda: state["t"])
    return state


def ip(host):
    return NS(client=NS(host=host))


def run_parallel(fn, n):
    """Start n threads together; return how many calls raised nothing."""
    barrier, ok, lock = threading.Barrier(n), [0], threading.Lock()

    def worker():
        barrier.wait()
        try:
            fn()
        except Exception:
            return
        with lock:
            ok[0] += 1

    threads = [threading.Thread(target=worker) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return ok[0]


# --- R1: public API, documented trust boundary ------------------------------

def test_no_backend_key_is_loaded_or_returned():
    assert not hasattr(api, "BACKEND_API_KEY")
    assert client.get("/client-key").json() == {"api_key": ""}


# --- R2: CORS -----------------------------------------------------------------

@pytest.mark.parametrize("origin", ["null", "https://evil.test"])
def test_cors_rejects_null_and_foreign_origins(origin):
    r = client.options("/chat", headers={"Origin": origin, "Access-Control-Request-Method": "POST"})
    assert r.headers.get("access-control-allow-origin") not in (origin, "*")


def test_cors_allows_local_origin_without_credentials():
    r = client.options("/chat", headers={"Origin": "http://localhost:8000", "Access-Control-Request-Method": "POST"})
    assert r.headers.get("access-control-allow-origin") == "http://localhost:8000"
    assert r.headers.get("access-control-allow-credentials") != "true"


# --- R3: sessions: isolation, expiry, deletion, eviction ------------------------

def test_sessions_are_isolated(llm):
    a = client.post("/chat", json={"message": "alice note"}).json()["session_id"]
    b = client.post("/chat", json={"message": "bob note"}).json()["session_id"]
    assert a != b
    assert "alice" not in client.get(f"/history/{b}").text
    client.post("/chat", json={"message": "bob again", "session_id": b})
    sent = [m["content"] for m in llm.calls[-1]["messages"][1:]]
    assert "bob note" in sent and all("alice" not in c for c in sent)


def test_session_expires_after_ttl(llm, clock):
    sid = client.post("/chat", json={"message": "hello"}).json()["session_id"]
    clock["t"] += timedelta(hours=api.SESSION_TTL_HOURS) - timedelta(seconds=1)
    assert client.get(f"/history/{sid}").json() != []  # still alive just before the TTL
    clock["t"] += timedelta(seconds=2)
    assert client.get(f"/history/{sid}").json() == []
    r = client.post("/chat", json={"message": "again", "session_id": sid})
    assert r.json()["session_id"] != sid  # expired id is not revived


def test_activity_extends_the_session(llm, clock):
    sid = client.post("/chat", json={"message": "hello"}).json()["session_id"]
    for _ in range(3):
        clock["t"] += timedelta(hours=api.SESSION_TTL_HOURS * 0.9)
        assert client.post("/chat", json={"message": "still here", "session_id": sid}).json()["session_id"] == sid


def test_deleted_session_is_gone_server_side(llm):
    sid = client.post("/chat", json={"message": "delete me"}).json()["session_id"]
    assert client.delete(f"/history/{sid}").status_code == 204
    assert sid not in api.histories and sid not in api.session_seen
    assert client.get(f"/history/{sid}").json() == []
    assert client.post("/chat", json={"message": "x", "session_id": sid}).json()["session_id"] != sid
    assert all("delete me" not in m["content"] for m in llm.calls[-1]["messages"])


def test_delete_unknown_session_gives_same_answer():
    assert client.delete("/history/never-existed").status_code == 204


def test_least_recently_used_session_is_evicted(llm, monkeypatch, clock):
    monkeypatch.setattr(api, "MAX_SESSIONS", 3)
    monkeypatch.setattr(api, "RATE_LIMIT_COUNT", 1000)
    ids = []
    for _ in range(3):
        ids.append(client.post("/chat", json={"message": "hi"}).json()["session_id"])
        clock["t"] += timedelta(seconds=1)
    client.post("/chat", json={"message": "still using", "session_id": ids[0]})  # ids[0] now newest
    clock["t"] += timedelta(seconds=1)
    client.post("/chat", json={"message": "new one"})
    assert ids[0] in api.histories and ids[1] not in api.histories and len(api.histories) == 3


# --- R4: limits: boundaries, concurrency, retries, tokens, context ----------------

def test_rate_limit_boundary_and_window(monkeypatch, clock):
    monkeypatch.setattr(api, "RATE_LIMIT_COUNT", 3)
    for _ in range(3):
        api.enforce_rate_limit(ip("9.9.9.9"))
    with pytest.raises(Exception):
        api.enforce_rate_limit(ip("9.9.9.9"))
    api.enforce_rate_limit(ip("8.8.8.8"))  # other IPs unaffected
    clock["t"] += timedelta(seconds=api.RATE_LIMIT_WINDOW_SEC)
    api.enforce_rate_limit(ip("9.9.9.9"))  # window passed


def test_rate_limit_is_exact_under_concurrency(monkeypatch):
    monkeypatch.setattr(api, "RATE_LIMIT_COUNT", 20)
    assert run_parallel(lambda: api.enforce_rate_limit(ip("7.7.7.7")), 64) == 20


def test_global_budget_is_exact_under_concurrency(monkeypatch):
    monkeypatch.setattr(api, "GLOBAL_LLM_CALLS_PER_HOUR", 10)
    assert run_parallel(api.spend_llm_call, 64) == 10


def test_concurrent_chats_keep_every_turn(llm, monkeypatch):
    monkeypatch.setattr(api, "RATE_LIMIT_COUNT", 1000)
    sid = client.post("/chat", json={"message": "start"}).json()["session_id"]
    monkeypatch.setattr(api, "MAX_HISTORY_MESSAGES", 1000)
    run_parallel(lambda: client.post("/chat", json={"message": "parallel", "session_id": sid}), 16)
    assert len(api.histories[sid]) == 2 + 16 * 2


def test_retries_are_counted_against_the_budget(llm):
    llm.reply = ""
    client.post("/chat", json={"message": "hi"})
    assert api.daily_usage["calls"] == api.EMPTY_REPLY_ATTEMPTS == len(llm.calls)


def test_daily_call_limit(llm, monkeypatch):
    monkeypatch.setattr(api, "DAILY_LLM_CALLS", 2)
    monkeypatch.setattr(api, "RATE_LIMIT_COUNT", 1000)
    codes = [client.post("/chat", json={"message": "hi"}).status_code for _ in range(3)]
    assert codes == [200, 200, 503]


def test_daily_token_budget_counts_provider_usage(llm, monkeypatch):
    llm.tokens = 1000
    monkeypatch.setattr(api, "DAILY_TOKEN_BUDGET", 2500)
    monkeypatch.setattr(api, "RATE_LIMIT_COUNT", 1000)
    codes = [client.post("/chat", json={"message": "hi"}).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 503] and api.daily_usage["tokens"] == 3000


def test_daily_limits_reset_next_utc_day(llm, monkeypatch, clock):
    monkeypatch.setattr(api, "DAILY_LLM_CALLS", 1)
    assert client.post("/chat", json={"message": "hi"}).status_code == 200
    assert client.post("/chat", json={"message": "hi"}).status_code == 503
    clock["t"] += timedelta(days=1)
    assert client.post("/chat", json={"message": "hi"}).status_code == 200


def test_context_sent_to_model_is_bounded_in_characters(llm, monkeypatch):
    monkeypatch.setattr(api, "RATE_LIMIT_COUNT", 1000)
    llm.reply = "r" * 500
    sid = client.post("/chat", json={"message": "m" * 1900}).json()["session_id"]
    for _ in range(9):
        client.post("/chat", json={"message": "m" * 1900, "session_id": sid})
    history_chars = sum(len(m["content"]) for m in llm.calls[-1]["messages"][1:-1])
    assert 0 < history_chars <= api.MAX_CONTEXT_CHARS


# --- R6: simulated orders ------------------------------------------------------

@pytest.mark.parametrize("items", [
    [{"pizza": "Margherita", "quantity": 11}],
    [{"pizza": "Margherita", "quantity": 10}, {"pizza": "Pepperoni", "quantity": 10}, {"pizza": "Hawaiian", "quantity": 1}],
    [],
    [{"pizza": "Margherita", "quantity": 0}],
])
def test_order_validation_rejects(items):
    assert client.post("/order", json={"items": items}).status_code == 422


def test_unknown_pizza_rejected_without_echo():
    r = client.post("/order", json={"items": [{"pizza": "<b>Sushi</b>"}]})
    assert r.status_code == 400 and "Sushi" not in r.text


def test_order_is_labelled_simulated_and_hides_counts(monkeypatch):
    monkeypatch.setattr(api, "order_counts", {"Margherita": 41})
    r = client.post("/order", json={"items": [{"pizza": "Margherita", "quantity": 2}]})
    assert r.status_code == 200 and r.json()["simulated"] is True and r.json()["recorded"] is True
    assert "41" not in r.text and "43" not in r.text and api.order_counts["Margherita"] == 43


def test_order_rate_limit_is_independent_of_chat(llm, monkeypatch):
    monkeypatch.setattr(api, "order_counts", {})
    body = {"items": [{"pizza": "Margherita"}]}
    codes = [client.post("/order", json=body).status_code for _ in range(api.ORDER_RATE_LIMIT_COUNT + 1)]
    assert codes[-1] == 429 and set(codes[:-1]) == {200}
    assert client.post("/chat", json={"message": "hi"}).status_code == 200


def test_concurrent_orders_lose_no_update(monkeypatch):
    monkeypatch.setattr(api, "order_counts", {})
    monkeypatch.setattr(api, "ORDER_RATE_LIMIT_COUNT", 1000)
    body = {"items": [{"pizza": "Margherita", "quantity": 1}]}
    run_parallel(lambda: client.post("/order", json=body), 32)
    assert api.order_counts["Margherita"] == 32


# --- R9 / reliability: grounded prompt, language, output guard -----------------

@pytest.mark.parametrize("text,lang", [
    ("Melyik pizzát ajánlod?", "hu"),
    ("Meddig vagytok nyitva szombaton?", "hu"),
    ("Szeretnék rendelni egy Margheritát", "hu"),
    ("Mennyibe kerül egy Pepperoni?", "hu"),
    ("van gluténmentes?", "hu"),
    ("Which pizza do you recommend?", "en"),
    ("How much is a Margherita with two extras?", "en"),
    ("Is the Quattro Formaggi safe for a nut allergy?", "en"),
])
def test_language_detection(text, lang):
    assert api.detect_language(text) == lang


def test_prompt_carries_authoritative_menu_and_language(llm):
    client.post("/chat", json={"message": "Melyik pizzát ajánlod?"})
    system = llm.calls[-1]["messages"][0]["content"]
    for p in api.MENU_DATA["pizzas"]:
        assert f"{p['name']}: ${p['price']:.2f}; base ingredients exactly: {', '.join(p['ingredients'])}" in system
    assert "Vegetarian: $9.99; base ingredients exactly: tomato sauce, mozzarella, mushrooms, onions, olives; no meat" in system
    assert "Margherita with 2 extras = $10.99" in system
    assert "allerg" in system and "Hungarian" in system.split("LANGUAGE")[-1]


def test_popularity_never_contains_numbers(monkeypatch):
    monkeypatch.setattr(api, "order_counts", {"Prosciutto Cotto": 41, "Quattro Formaggi": 17})
    s = api.popularity_summary()
    assert "Prosciutto Cotto, Quattro Formaggi" in s and not re.search(r"\d", s)


@pytest.mark.parametrize("reply", [
    "Your order is confirmed and on its way.",
    "Great, your order has been placed!",
    "All done - order paid.",
    "A rendelésed sikeresen leadva, hamarosan úton van.",
    "Call us on WhatsApp: +36 30 123 4567.",
    "Write to the manager at boss@vicolo.example.",
])
def test_guard_replaces_unsafe_replies(llm, reply):
    llm.reply = reply
    out = client.post("/chat", json={"message": "hi"}).json()["message"]
    assert out == api.safe_reply("en")


@pytest.mark.parametrize("reply", [
    "I can't confirm or place orders. Use Add to Order in the customise panel.",
    "Nem tudom leadni a rendelést, de segítek választani.",
    "We're open 11:00-23:30 on Saturday. Call +1 (123) 456-7890 or email hello@vicolopizzeria.example.",
    "A Margherita with two extras comes to $10.99.",
])
def test_guard_keeps_safe_replies(llm, reply):
    llm.reply = reply
    assert client.post("/chat", json={"message": "hi"}).json()["message"] == reply


def test_guard_fallback_follows_language(llm):
    llm.reply = "Your order is confirmed."
    assert client.post("/chat", json={"message": "Kérek egy pizzát"}).json()["message"] == api.safe_reply("hu")


# --- R7 and R3 frontend wiring (static checks; no visual change) -----------------

def test_original_frontend_error_uses_text_content():
    src = (ROOT / "frontend/js/chat.js").read_text(encoding="utf-8")
    body = src[src.index("function showError"):src.index("async function sendMessage")]
    assert "innerHTML" not in body and "textContent" in body


def test_v2_clear_deletes_server_side_and_drops_the_key():
    chat = (ROOT / "frontend/v2/js/chat.js").read_text(encoding="utf-8")
    body = chat[chat.index("function clearConversation"):]
    assert "method: 'DELETE'" in body[:900]
    for f in ("frontend/v2/js/chat.js", "frontend/v2/js/app.js", "frontend/v2/js/config.js"):
        assert "client-key" not in (ROOT / f).read_text(encoding="utf-8")
