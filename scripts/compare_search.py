"""Run the same questions through all three searches and show them side by side.

Usage:
    uv run scripts/compare_search.py
    uv run scripts/compare_search.py "my own question" "another question"

A quick visual check, not a score. Step 6 replaces it with a test set and
real numbers.
"""

import sys

from retrieval import Index

QUESTIONS = [
    "can I rent out my house on Airbnb",
    "how tall can my fence be",
    "can I bring my dog to the beach",
    "what time do construction workers have to stop making noise",
    "do I need a permit to cut down a tree",
    "minimum front yard setback in the R-1 zone",
    "is smoking allowed on the pier",
]
TOP = 5
WIDTH = 44


def label(result) -> str:
    text = f"{result.section_id} {result.chunk['heading']}"
    return text if len(text) <= WIDTH else text[:WIDTH - 1] + "…"


def main() -> None:
    questions = sys.argv[1:] or QUESTIONS
    index = Index()
    for question in questions:
        columns = {
            "semantic": index.semantic(question)[:TOP],
            "keyword": index.keyword(question)[:TOP],
            "hybrid": index.hybrid(question)[:TOP],
        }
        print(f'\n"{question}"')
        print("  ".join(f"{name:<{WIDTH}}" for name in columns))
        for row in range(TOP):
            cells = [label(col[row]) if row < len(col) else "" for col in columns.values()]
            print("  ".join(f"{cell:<{WIDTH}}" for cell in cells))


if __name__ == "__main__":
    main()
