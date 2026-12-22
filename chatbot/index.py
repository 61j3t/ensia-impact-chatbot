"""Build the ChromaDB index from all chunks (chat + PDFs + OCR).

Embedding model: BAAI/bge-m3 via sentence-transformers. Embeddings are
L2-normalized so the collection's cosine distance is equivalent to
dot-product. BGE-M3 doesn't require any input prefix.

The model is cached under ~/.cache/huggingface after first download.

Run:
    .venv/bin/python -m chatbot.index            # re-embed only changed text
    .venv/bin/python -m chatbot.index --rebuild  # re-embed everything

The new index is built next to the live one and swapped in only when it
is complete. A crash halfway leaves the live index as it was.
"""

from __future__ import annotations

import argparse
import fcntl
import shutil
import time
from contextlib import contextmanager
from pathlib import Path

import chromadb
import numpy as np
from sentence_transformers import SentenceTransformer

from chatbot.chunks import all_chunks
from chatbot.retrieve import read_collection

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "chatbot/chroma_db"
COLLECTION_NAME = "ensia"
MODEL_NAME = "BAAI/bge-m3"
# A new index with fewer than this share of the old chunks means a scrape
# or export went wrong, so we keep the old one.
MIN_KEEP_RATIO = 0.5
ADD_BATCH = 500
EMBED_BATCH = 8  # bge-m3 is ~5x heavier than e5-small; use a smaller batch


def _sanitize(meta: dict) -> dict:
    """ChromaDB rejects None metadata values — convert to empty string."""
    return {k: (v if v is not None else "") for k, v in meta.items()}


def load_model() -> SentenceTransformer:
    from chatbot.retrieve import _best_device
    device = _best_device()
    print(f"Loading {MODEL_NAME} on {device}…")
    t0 = time.time()
    model = SentenceTransformer(MODEL_NAME, device=device)
    print(f"  loaded in {time.time() - t0:.1f}s")
    return model


def _side_path(suffix: str) -> Path:
    return DB_PATH.with_name(DB_PATH.name + suffix)


@contextmanager
def _build_lock():
    """One build at a time: the boot refresh and a sync can overlap."""
    with _side_path(".lock").open("w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _read_live() -> dict | None:
    if not DB_PATH.exists():
        return None
    try:
        return read_collection(DB_PATH)
    except Exception as e:
        print(f"Live index unreadable ({type(e).__name__}: {e}) — building from scratch")
        return None


def _embed_texts(texts: list[str]) -> list[np.ndarray]:
    model = load_model()
    out: list[np.ndarray] = []
    t0 = time.time()
    for start in range(0, len(texts), EMBED_BATCH):
        out.extend(model.encode(
            texts[start : start + EMBED_BATCH],
            batch_size=EMBED_BATCH,
            normalize_embeddings=True,
            show_progress_bar=False,
        ))
        rate = len(out) / max(time.time() - t0, 1e-6)
        print(f"  [{len(out)}/{len(texts)}] {rate:.1f} chunks/s, ETA {(len(texts) - len(out)) / rate:.0f}s")
    return out


def _swap_in(new: Path) -> None:
    """Replace the live index with `new`.

    Docker's overlayfs refuses to rename a folder that shipped with the
    image, so move the contents: vector folders first (they have unique
    names), then chroma.sqlite3. That one atomic file replace is what makes
    the new index live. The old vector folders go last."""
    DB_PATH.mkdir(exist_ok=True)
    fresh = {p.name for p in new.iterdir() if p.is_dir()}
    for name in fresh:
        (new / name).rename(DB_PATH / name)
    (new / "chroma.sqlite3").replace(DB_PATH / "chroma.sqlite3")
    for p in DB_PATH.iterdir():
        if p.is_dir() and p.name not in fresh:
            shutil.rmtree(p, ignore_errors=True)
    shutil.rmtree(new, ignore_errors=True)


def build_index(rebuild: bool = False) -> None:
    with _build_lock():
        _build_index(rebuild)


def _build_index(rebuild: bool) -> None:
    # Later duplicates of an id are dropped; Chroma rejects them.
    chunks = list({c["id"]: c for c in reversed(all_chunks())}.values())[::-1]
    metas = [_sanitize(c["metadata"]) for c in chunks]
    print(f"Loaded {len(chunks)} chunks")
    if not chunks:
        raise SystemExit("No chunks found — keeping the live index.")

    live = _read_live()
    if live is not None and not rebuild:
        n_live = len(live["ids"])
        if len(chunks) < n_live * MIN_KEEP_RATIO:
            raise SystemExit(
                f"Only {len(chunks)} chunks vs {n_live} in the live index — "
                "keeping the live index. Use --rebuild if this is intended."
            )
        on_disk = {
            i: (d, m) for i, d, m in zip(live["ids"], live["documents"], live["metadatas"])
        }
        if on_disk == {c["id"]: (c["text"], m) for c, m in zip(chunks, metas)}:
            print("Index already up to date — nothing to do.")
            return

    vectors: dict[str, np.ndarray] = {}
    if live is not None and not rebuild:
        vectors = dict(zip(live["documents"], live["embeddings"]))
    todo = list(dict.fromkeys(c["text"] for c in chunks if c["text"] not in vectors))
    print(f"Embedding {len(todo)} new texts (reusing the rest)")
    if todo:
        vectors.update(zip(todo, _embed_texts(todo)))

    # Unique name: Chroma caches clients by path within a process.
    new = _side_path(f".new-{time.time_ns()}")
    for stale in DB_PATH.parent.glob(DB_PATH.name + ".new-*"):
        shutil.rmtree(stale, ignore_errors=True)
    client = chromadb.PersistentClient(path=str(new))
    collection = client.create_collection(
        name=COLLECTION_NAME, metadata={"hnsw:space": "cosine"},
    )
    for start in range(0, len(chunks), ADD_BATCH):
        part = chunks[start : start + ADD_BATCH]
        collection.add(
            ids=[c["id"] for c in part],
            embeddings=[np.asarray(vectors[c["text"]]).tolist() for c in part],
            documents=[c["text"] for c in part],
            metadatas=metas[start : start + ADD_BATCH],
        )
    count = collection.count()
    if count != len(chunks):
        raise RuntimeError(f"new index has {count} chunks, expected {len(chunks)}")
    close = getattr(client, "close", None)
    if close:
        close()
    _swap_in(new)
    print(f"\nDone. Index contains {count} chunks at {DB_PATH.name}/")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--rebuild", action="store_true", help="Re-embed everything from scratch")
    args = parser.parse_args()
    build_index(rebuild=args.rebuild)
