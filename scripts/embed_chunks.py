"""Embed every chunk with Google's embedding model.

Usage:
    uv run scripts/embed_chunks.py

Reads data/processed/chunks.jsonl and writes:
    data/processed/embedding_cache.jsonl  one line per chunk embedded so far
    data/processed/index.npz              all embeddings plus chunk ids, for search

The cache is keyed by a fingerprint of each chunk's text, model and size. If
the run stops halfway, running it again picks up where it left off. If only
a few sections change after the city updates the code, only those chunks are
embedded (and paid for) again.
"""

import hashlib
import json
import time

import numpy as np
from google.genai import errors, types

import settings

CHUNKS = settings.PROCESSED / "chunks.jsonl"
CACHE = settings.PROCESSED / "embedding_cache.jsonl"
INDEX = settings.PROCESSED / "index.npz"

BATCH_SIZE = 20


def fingerprint(text: str) -> str:
    key = f"{settings.EMBED_MODEL}|{settings.EMBED_DIM}|{text}"
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def embed(client, texts: list[str]) -> list[list[float]]:
    """Embed texts as documents, waiting and retrying if rate-limited."""
    for attempt in range(6):
        try:
            response = client.models.embed_content(
                model=settings.EMBED_MODEL,
                contents=texts,
                config=types.EmbedContentConfig(
                    task_type="RETRIEVAL_DOCUMENT",
                    output_dimensionality=settings.EMBED_DIM,
                ),
            )
            return [e.values for e in response.embeddings]
        except errors.APIError as e:
            if e.code in (429, 500, 503) and attempt < 5:
                wait = 2 ** attempt * 5
                print(f"  {e.code} from Google, waiting {wait}s and retrying")
                time.sleep(wait)
                continue
            raise
    raise RuntimeError("unreachable")


def main() -> None:
    chunks = [json.loads(line) for line in CHUNKS.open()]
    cache = {}
    if CACHE.exists():
        for line in CACHE.open():
            row = json.loads(line)
            cache[row["fingerprint"]] = row["vector"]

    todo = [c for c in chunks if fingerprint(c["text"]) not in cache]
    words = sum(len(c["text"].split()) for c in todo)
    print(f"{len(chunks):,} chunks, {len(chunks) - len(todo):,} already embedded, "
          f"{len(todo):,} to embed (~{int(words * 1.35):,} tokens)")

    client = settings.genai_client()
    with CACHE.open("a") as cache_file:
        for start in range(0, len(todo), BATCH_SIZE):
            batch = todo[start:start + BATCH_SIZE]
            vectors = embed(client, [c["text"] for c in batch])
            for chunk, vector in zip(batch, vectors):
                fp = fingerprint(chunk["text"])
                cache[fp] = vector
                cache_file.write(json.dumps({
                    "fingerprint": fp, "chunk_id": chunk["chunk_id"], "vector": vector,
                }) + "\n")
            cache_file.flush()
            done = min(start + BATCH_SIZE, len(todo))
            if done % 200 < BATCH_SIZE or done == len(todo):
                print(f"  embedded {done:,} / {len(todo):,}")

    # Drop cached embeddings for text that no longer exists (for example,
    # after a section changes), so the cache doesn't grow forever.
    live = {fingerprint(c["text"]) for c in chunks}
    rows = [line for line in CACHE.open() if json.loads(line)["fingerprint"] in live]
    CACHE.write_text("".join(rows))

    # Search compares directions, not lengths, so scale every vector to
    # length 1. Then a plain dot product gives cosine similarity.
    matrix = np.array([cache[fingerprint(c["text"])] for c in chunks], dtype=np.float32)
    matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
    np.savez(INDEX, vectors=matrix, chunk_ids=np.array([c["chunk_id"] for c in chunks]))
    print(f"Saved index of {matrix.shape[0]:,} x {matrix.shape[1]} to "
          f"{INDEX.relative_to(settings.ROOT)}")


if __name__ == "__main__":
    main()
