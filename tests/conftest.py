"""Shared test setup: the API reads its settings at import time, so they are set
here once, before any test module imports it. No real key, no network."""
import os
import sys
from pathlib import Path

os.environ["GROQ_API_KEY"] = "gsk_SYNTHETIC_PROVIDER_SECRET_do_not_leak"
os.environ["RATE_LIMIT_COUNT"] = "20"
os.environ["RATE_LIMIT_WINDOW_SEC"] = "60"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from src import api  # noqa: E402


@pytest.fixture(autouse=True)
def reset_api_state(monkeypatch):
    for store in (api.histories, api.session_seen, api.request_log, api.order_request_log, api.llm_call_log):
        store.clear()
    api.daily_usage.update(day=None, calls=0, tokens=0)
    monkeypatch.setattr(api, "save_order_counts", lambda counts: None)  # never touch data/
    yield
