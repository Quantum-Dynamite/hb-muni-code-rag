"""Turn sections into the pieces ("chunks") that get embedded and searched.

Usage:
    uv run scripts/make_chunks.py

Reads data/processed/sections.jsonl, writes data/processed/chunks.jsonl.

Rules:
- Only sections in force. Repealed and reserved sections stay in
  sections.jsonl for reference but aren't searched.
- A section of up to MAX_WORDS words is one chunk. Nearly all sections fit
  (the median is 93 words).
- A longer section is split into pieces of about TARGET_WORDS words, cut
  between paragraphs, preferring a cut before a top-level subsection such
  as "B." so pieces line up with the code's own structure.
- Every chunk starts with a short header naming the section, chapter and
  Title. A piece cut from the middle of a long definitions section
  otherwise wouldn't say what it's from; with the header, a search for
  "zoning definition of a duplex" can still match it.
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SECTIONS = ROOT / "data" / "processed" / "sections.jsonl"
OUT = ROOT / "data" / "processed" / "chunks.jsonl"

MAX_WORDS = 800
TARGET_WORDS = 450

# A top-level subsection starts at the left margin with a label like "B."
TOP_LEVEL = re.compile(r"^[A-Z]{1,2}\. ")


def words(text: str) -> int:
    return len(text.split())


def split_long(text: str) -> list[str]:
    """Split a long section between paragraphs into ~TARGET_WORDS pieces."""
    pieces, current = [], []
    for line in text.split("\n"):
        size = sum(words(l) for l in current)
        at_subsection = TOP_LEVEL.match(line) is not None
        # Close the piece when it's full, or when it's at least half full
        # and a new top-level subsection is starting.
        if current and (
            size + words(line) > TARGET_WORDS * 1.3
            or (at_subsection and size >= TARGET_WORDS * 0.5)
        ):
            pieces.append("\n".join(current))
            current = []
        current.append(line)
    if current:
        pieces.append("\n".join(current))
    return pieces


def header(section: dict, part: int, parts: int) -> str:
    title = f"Hermosa Beach Municipal Code § {section['id']} {section['heading']}"
    if parts > 1:
        title += f" (part {part} of {parts})"
    return f"{title}\n{section['title']} > {section['chapter']}"


def main() -> None:
    sections = [json.loads(line) for line in SECTIONS.open()]
    chunks = []
    for s in sections:
        if s["status"] != "in_force":
            continue
        pieces = [s["text"]] if s["word_count"] <= MAX_WORDS else split_long(s["text"])
        for i, piece in enumerate(pieces, start=1):
            chunks.append({
                "chunk_id": f"{s['id']}#{i}",
                "section_id": s["id"],
                "part": i,
                "parts": len(pieces),
                "heading": s["heading"],
                "title": s["title"],
                "chapter": s["chapter"],
                "url": s["url"],
                "text": header(s, i, len(pieces)) + "\n\n" + piece,
            })

    OUT.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in chunks))
    split = [c for c in chunks if c["parts"] > 1]
    sizes = sorted(words(c["text"]) for c in chunks)
    print(f"Wrote {len(chunks):,} chunks from "
          f"{len({c['section_id'] for c in chunks}):,} sections to "
          f"{OUT.relative_to(ROOT)}")
    print(f"  sections split into pieces: {len({c['section_id'] for c in split})} "
          f"({len(split)} pieces)")
    print(f"  chunk size in words: median {sizes[len(sizes) // 2]}, "
          f"largest {sizes[-1]}")
    print(f"  total words to embed: {sum(sizes):,}")


if __name__ == "__main__":
    main()
