import shutil

import pytest
from conftest import make_chunk


def seed(c, n=10):
    c.chunks[:] = [make_chunk(i, f"topic{i} text") for i in range(n)]
    c.index.build_index()


def ids(r, q):
    return [h["id"] for h in r.search(q, k=3, rerank=False)]


def test_search_survives_sync_and_sees_new_data(corpus):
    seed(corpus)
    r = corpus.retrieve.Retriever(db_path=corpus.path)
    assert "chat_3" in ids(r, "topic3")
    for n in range(20, 23):  # several syncs in one process lifetime
        corpus.chunks.append(make_chunk(n, f"fresh{n} news"))
        corpus.index.build_index()
        assert ids(r, f"fresh{n}")[0] == f"chat_{n}"


def test_search_survives_deleted_or_corrupt_index(corpus):
    seed(corpus)
    r = corpus.retrieve.Retriever(db_path=corpus.path)
    shutil.rmtree(corpus.path)
    assert ids(r, "topic3")
    corpus.path.mkdir()
    (corpus.path / "chroma.sqlite3").write_text("garbage")
    assert ids(r, "topic3")


def test_only_changed_text_is_embedded(corpus):
    seed(corpus)
    corpus.model.calls = []
    corpus.index.build_index()
    assert corpus.model.calls == []
    corpus.chunks[0] = make_chunk(0, "edited")
    corpus.index.build_index()
    assert corpus.model.calls == ["edited"]


def test_failed_build_keeps_live_index(corpus, monkeypatch):
    seed(corpus)
    corpus.chunks.append(make_chunk(99, "new"))

    def boom(texts):
        raise MemoryError
    monkeypatch.setattr(corpus.index, "_embed_texts", boom)
    with pytest.raises(MemoryError):
        corpus.index.build_index()
    assert "chat_3" in ids(corpus.retrieve.Retriever(db_path=corpus.path), "topic3")


def test_suspiciously_small_corpus_is_rejected(corpus):
    seed(corpus)
    del corpus.chunks[2:]
    with pytest.raises(SystemExit):
        corpus.index.build_index()
    assert "chat_3" in ids(corpus.retrieve.Retriever(db_path=corpus.path), "topic3")


def test_keyword_search_when_embedding_fails(corpus, monkeypatch):
    seed(corpus)
    r = corpus.retrieve.Retriever(db_path=corpus.path)

    def boom(q):
        raise RuntimeError
    monkeypatch.setattr(r, "_embed", boom)
    assert ids(r, "topic3") == ["chat_3"]


def test_filter(corpus):
    seed(corpus)
    r = corpus.retrieve.Retriever(db_path=corpus.path)
    assert r.search("topic3", rerank=False, source_type="pdf") == []


def test_swap_never_renames_the_live_folder(corpus, monkeypatch):
    """overlayfs (Docker) raises EXDEV when an image folder is renamed."""
    from pathlib import Path
    seed(corpus)
    shipped = {corpus.path, *(p for p in corpus.path.iterdir() if p.is_dir())}
    real = Path.rename

    def rename(self, target):
        if self in shipped:
            raise OSError(18, "Invalid cross-device link")
        return real(self, target)
    monkeypatch.setattr(Path, "rename", rename)
    corpus.chunks.append(make_chunk(20, "fresh20 news"))
    corpus.index.build_index()
    assert ids(corpus.retrieve.Retriever(db_path=corpus.path), "fresh20")[0] == "chat_20"
    assert len([p for p in corpus.path.iterdir() if p.is_dir()]) == 1
    assert [p.name for p in corpus.path.parent.glob("chroma_db.*")] == ["chroma_db.lock"]
