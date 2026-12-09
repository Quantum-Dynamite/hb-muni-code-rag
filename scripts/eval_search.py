"""Score each search method on the test set in data/eval/questions.jsonl.

Usage:
    uv run scripts/eval_search.py

For every question with known correct sections ("gold"), and each method:
    hit@1     the top result is a gold section
    hit@5     at least one gold section is in the top 5
    all@10    every gold section is in the top 10 (some questions need two)
    MRR       mean reciprocal rank: 1 if the first gold section is #1, 1/2 if
              #2, 1/3 if #3 ... averaged; higher is better, max 1.0
    context   every gold section is among what the answering model reads
              (hybrid top 8 + cited and neighboring sections, from answer.py)

Questions whose answer isn't in the code are skipped here; they're scored in
eval_answers.py.
"""

import json
from collections import defaultdict

import settings
from answer import gather_context, load_sections
from retrieval import Index

QUESTIONS = settings.ROOT / "data" / "eval" / "questions.jsonl"


def main() -> None:
    questions = [q for q in map(json.loads, QUESTIONS.open()) if q["gold"]]
    index, sections = Index(), load_sections()
    methods = {
        "semantic": index.semantic,
        "semantic + named": index.semantic_plus,
        "keyword": index.keyword,
        "hybrid (kw 1.0)": lambda q: index.hybrid(q, keyword_weight=1.0),
        "hybrid (kw 0.5)": lambda q: index.hybrid(q, keyword_weight=0.5),
        "hybrid (kw 0.3)": lambda q: index.hybrid(q, keyword_weight=0.3),
    }

    totals = defaultdict(lambda: defaultdict(float))
    by_type = defaultdict(lambda: defaultdict(lambda: defaultdict(float)))
    misses = defaultdict(list)
    for q in questions:
        gold = set(q["gold"])
        for name, search in methods.items():
            ranked = [r.section_id for r in search(q["question"])[:20]]
            first = next((i + 1 for i, sid in enumerate(ranked) if sid in gold), None)
            scores = {
                "hit@1": float(bool(ranked) and ranked[0] in gold),
                "hit@5": float(first is not None and first <= 5),
                "all@10": float(gold <= set(ranked[:10])),
                "MRR": 1 / first if first else 0.0,
            }
            for metric, value in scores.items():
                totals[name][metric] += value
                by_type[q["type"]][name][metric] += value
            if not scores["hit@5"]:
                misses[name].append(q["id"])
        context = {c["section"]["id"] for c in gather_context(q["question"], index, sections)}
        covered = float(gold <= context)
        totals["context"]["covered"] += covered
        by_type[q["type"]]["context"]["covered"] += covered
        if not covered:
            misses["context"].append(f"{q['id']} (missing {', '.join(sorted(gold - context))})")

    n = len(questions)
    metrics = ["hit@1", "hit@5", "all@10", "MRR"]
    print(f"\nSearch scores on {n} questions with known answers\n")
    print(f"{'method':<18}" + "".join(f"{m:>9}" for m in metrics))
    for name in methods:
        print(f"{name:<18}" + "".join(f"{totals[name][m] / n:>9.2f}" for m in metrics))

    print("\nhit@5 by question type")
    types = sorted(by_type)
    counts = {t: sum(1 for q in questions if q["type"] == t) for t in types}
    print(f"{'method':<18}" + "".join(f"{t + f' ({counts[t]})':>18}" for t in types))
    for name in methods:
        print(f"{name:<18}" + "".join(
            f"{by_type[t][name]['hit@5'] / counts[t]:>18.2f}" for t in types))

    print(f"\nWhat the answering model reads: every gold section included for "
          f"{int(totals['context']['covered'])} of {n} questions")
    print("\nMisses (no gold section in top 5):")
    for name, ids in misses.items():
        print(f"  {name:<18} {', '.join(ids) or 'none'}")


if __name__ == "__main__":
    main()
