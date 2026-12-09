"""Search the code and print the top sections.

Usage:
    uv run scripts/search.py "can I rent out my house on Airbnb"
    uv run scripts/search.py "how tall can my fence be" --mode keyword
    uv run scripts/search.py "R-1 front yard setback" --mode semantic --top 10

Modes: hybrid (default) combines meaning and keyword search; semantic and
keyword run one search alone, for comparison.
"""

import argparse

from retrieval import Index


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("question")
    parser.add_argument("--mode", choices=["hybrid", "semantic", "keyword"], default="hybrid")
    parser.add_argument("--top", type=int, default=5)
    args = parser.parse_args()

    index = Index()
    results = getattr(index, args.mode)(args.question)[:args.top]

    print(f'\n"{args.question}"  ({args.mode})\n')
    for r in results:
        c = r.chunk
        part = f" (part {c['part']}/{c['parts']})" if c["parts"] > 1 else ""
        score = "  named" if r.score == float("inf") else f"{r.score:7.3f}"
        print(f"{score}  § {r.section_id} {c['heading']}{part}")
        print(f"         {c['chapter']}")
        print(f"         {c['url']}")


if __name__ == "__main__":
    main()
