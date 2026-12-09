"""Check data/processed/sections.jsonl for problems and print a report.

Usage:
    uv run scripts/check_sections.py

Run it after every change to split_sections.py. "Problems" are things that
would hurt search later: missing or duplicate sections, empty text, sections
filed under the wrong chapter, and sections too long to embed in one piece.
"""

import json
import re
import statistics
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SECTIONS = ROOT / "data" / "processed" / "sections.jsonl"

# gemini-embedding-001 reads up to 2,048 tokens per piece. One word is about
# 1.35 tokens in this text, so roughly 1,500 words is the limit.
EMBED_WORD_LIMIT = 1500


def main() -> None:
    sections = [json.loads(line) for line in SECTIONS.open()]
    problems = 0

    def problem(message):
        nonlocal problems
        problems += 1
        print(f"  PROBLEM: {message}")

    print(f"Sections: {len(sections):,}")
    active = [s for s in sections if s["status"] == "in_force"]
    print("  " + "   ".join(f"{k}: {v:,}" for k, v in Counter(s["status"] for s in sections).items()))

    print("\nBy Title:")
    for title, count in sorted(
        Counter(s["title"] for s in sections).items(),
        key=lambda item: int(item[0].split()[1]),
    ):
        print(f"  {count:>4}  {title}")

    print("\nChecks:")
    ids = Counter(s["id"] for s in sections)
    for section_id, count in ids.items():
        if count > 1:
            problem(f"{section_id} appears {count} times")

    for s in sections:
        chapter_number = re.search(r"Chapter (\d+\.\d+)", s["chapter"] or "")
        section_chapter = s["id"].rsplit(".", 1)[0]
        if not chapter_number or chapter_number.group(1) != section_chapter:
            problem(f"{s['id']} is filed under {s['chapter']!r}")
        if not s["id"].startswith(f"{s['title_number']}."):
            problem(f"{s['id']} is filed under {s['title']}")
        if not s["text"] and s["status"] == "in_force":
            problem(f"{s['id']} is in force but has no text")
        if not s["url"]:
            problem(f"{s['id']} has no link to enCodePlus")
        if not s["chapter_url"]:
            problem(f"{s['id']} has no chapter link")

    # Every section the site lists should be in the Word file, and the
    # site's [Repealed] marks should agree with our status.
    site = {}
    for line in (ROOT / "data" / "raw" / "toc-links.txt").open():
        if not line.startswith("#"):
            for token in line.split():
                key, secid = token.split("=")
                if key[0].isdigit():
                    site.setdefault(key, secid.endswith("R"))
    ours = {s["id"]: s for s in sections}
    for section_id in site.keys() - ours.keys():
        problem(f"{section_id} is on the site but not in the Word file")
    for section_id, repealed_on_site in site.items():
        if repealed_on_site and section_id in ours and ours[section_id]["status"] != "repealed":
            problem(f"{section_id} is repealed on the site but not in our data")
    print(f"  sections on the site: {len(site):,}   in the Word file: {len(ours):,}")

    no_date = [s["id"] for s in active if not s["effective"]]
    no_history = [s["id"] for s in active if not s["history"]]
    print(f"  in-force sections without an effective date: {len(no_date)}"
          f"{'  e.g. ' + ', '.join(no_date[:5]) if no_date else ''}")
    print(f"  in-force sections without ordinance history: {len(no_history)}"
          f"{'  e.g. ' + ', '.join(no_history[:5]) if no_history else ''}")
    if problems == 0:
        print("  No problems found.")

    words = [s["word_count"] for s in active]
    print("\nLength of in-force sections (words):")
    print(f"  median {statistics.median(words):.0f}   "
          f"mean {statistics.mean(words):.0f}   max {max(words):,}   "
          f"total {sum(words):,}")
    print(f"  under 50 words: {sum(w < 50 for w in words)}")
    too_long = sorted((s for s in active if s["word_count"] > EMBED_WORD_LIMIT),
                      key=lambda s: -s["word_count"])
    print(f"  over {EMBED_WORD_LIMIT:,} words (need splitting before embedding): "
          f"{len(too_long)}")
    for s in too_long[:10]:
        print(f"    {s['word_count']:>6,}  {s['id']} {s['heading']}")

    with_tables = [s for s in sections if s["table_count"]]
    print(f"\nSections containing tables: {len(with_tables)} "
          f"({sum(s['table_count'] for s in with_tables)} tables)")


if __name__ == "__main__":
    main()
