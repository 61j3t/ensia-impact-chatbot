"""Let the tests run without the multi-GB ML packages: the embedder is faked."""
import sys
import types

import numpy as np
import pytest


class FakeModel:
    calls: list[str] = []

    def __init__(self, *a, **k):
        pass

    def encode(self, texts, **k):
        FakeModel.calls.extend(texts)
        out = []
        for t in texts:
            v = np.full(8, 0.01, dtype=np.float32)
            for word in t.lower().split():
                v[sum(map(ord, word)) % 8] += 1
            out.append(v / np.linalg.norm(v))
        return np.array(out)


torch = types.ModuleType("torch")
torch.cuda = types.SimpleNamespace(is_available=lambda: False)
torch.backends = types.SimpleNamespace(mps=None)
st = types.ModuleType("sentence_transformers")
st.SentenceTransformer = FakeModel
st.CrossEncoder = FakeModel
sys.modules["torch"] = torch
sys.modules["sentence_transformers"] = st


@pytest.fixture
def corpus(tmp_path, monkeypatch):
    """A temp index plus a list of chunks the test can edit."""
    from chatbot import index, retrieve

    chunks: list[dict] = []
    monkeypatch.setattr(index, "DB_PATH", tmp_path / "chroma_db")
    monkeypatch.setattr(index, "all_chunks", lambda: list(chunks))
    monkeypatch.setattr(retrieve, "RELOAD_CHECK_S", 0.0)
    FakeModel.calls = []
    return types.SimpleNamespace(
        chunks=chunks, index=index, retrieve=retrieve,
        path=tmp_path / "chroma_db", model=FakeModel,
    )


def make_chunk(i: int, text: str) -> dict:
    return {"id": f"chat_{i}", "text": text,
            "metadata": {"source_type": "chat", "message_id": i, "topic": None}}
