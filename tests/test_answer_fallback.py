import types

import pytest

from chatbot import answer as mod


class BrokenRetriever:
    def search(self, *a, **k):
        raise RuntimeError("index gone")


def reply(text, stream):
    if stream:
        d = types.SimpleNamespace(delta=types.SimpleNamespace(content=text))
        return [types.SimpleNamespace(choices=[d])]
    m = types.SimpleNamespace(message=types.SimpleNamespace(content=text))
    return types.SimpleNamespace(choices=[m])


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(mod, "_model_cooldown_until", {})
    monkeypatch.setattr(mod, "FALLBACK_MODELS", ["backup"])
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)


@pytest.mark.parametrize("stream", [None, lambda d, f: None])
@pytest.mark.parametrize("primary", ["raises", "empty"])
def test_backup_model_answers(monkeypatch, stream, primary):
    def completion(model, stream=False, **k):
        if model == "main":
            if primary == "raises":
                raise ValueError("odd provider error")
            return reply("", stream)
        return reply("hello", stream)
    monkeypatch.setattr(mod.litellm, "completion", completion)
    out = mod.answer("hi", model="main", retriever=BrokenRetriever(), stream_callback=stream)
    assert (out["answer"], out["model_used"]) == ("hello", "backup")


def test_all_models_down_gives_polite_reply(monkeypatch):
    def completion(**k):
        raise ValueError("down")
    monkeypatch.setattr(mod.litellm, "completion", completion)
    out = mod.answer("hi", model="main", retriever=BrokenRetriever())
    assert out["refused"] and out["answer"]
    assert mod.ping_llm() is False
