"""Health file shared by the bot (writer) and the sidecar (reader)."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

HEALTH_FILE = Path(os.environ.get("BOT_HEALTH_FILE", "/tmp/ensia_bot.health.json"))
# The bot writes every 10 min; three missed writes means it hung or died.
STALE_AFTER_S = 1800


def write(*, ok: bool, error: str | None) -> None:
    tmp = HEALTH_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"ok": ok, "error": error, "at": time.time()}))
    tmp.replace(HEALTH_FILE)


def read() -> dict:
    try:
        state = json.loads(HEALTH_FILE.read_text())
        age = time.time() - state["at"]
    except Exception:
        return {"ok": False, "error": "bot has not reported yet"}
    if age > STALE_AFTER_S:
        return {"ok": False, "error": f"bot silent for {int(age)}s"}
    return {"ok": bool(state["ok"]), "error": state.get("error"), "age_s": int(age)}
