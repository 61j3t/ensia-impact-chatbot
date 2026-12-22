import time

from chatbot import health


def test_health_states(tmp_path, monkeypatch):
    monkeypatch.setattr(health, "HEALTH_FILE", tmp_path / "h.json")
    assert not health.read()["ok"]
    health.write(ok=True, error=None)
    assert health.read()["ok"]
    health.write(ok=False, error="search")
    assert not health.read()["ok"]
    health.write(ok=True, error=None)
    now = time.time()
    monkeypatch.setattr(health.time, "time", lambda: now + 3600)
    assert not health.read()["ok"]
