"""Score answers from each Gemini 4 model on the test set.

Usage:
    uv run scripts/eval_answers.py                      # all three models
    uv run scripts/eval_answers.py gemini-4-hydrogen    # one model

For each model, every test question is answered with the full pipeline
(answer.py), then scored:

Checked by code (exact):
    citations ok   every cited section was provided and every quote matches
    cites gold     the answer cites at least one known correct section
    status ok      "not_in_code" exactly when the answer isn't in the code

Checked by a grader model (judgment):
    facts          share of the expected facts the answer states correctly
    all facts      the answer states every expected fact, with none wrong
    wrong          the answer contradicts the code on an expected fact

The grader is gemini-4-carbon, shown the question, the correct sections'
text, the expected facts and the answer. A grader from the same family as
the models it grades may favor them, so a sample should be checked by hand.

Writes data/eval/results/answers-<model>.jsonl and prints a summary.
Cost: roughly $5-8 for all three models plus grading.
"""

import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from google.genai import types

import settings
from answer import answer, load_sections
from retrieval import Index

QUESTIONS = settings.ROOT / "data" / "eval" / "questions.jsonl"
RESULTS = settings.ROOT / "data" / "eval" / "results"
MODELS = ["gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"]
GRADER = "gemini-4-carbon"
# Requests at a time. Gemini 4 runs on shared capacity that returns "429
# resource exhausted" when busy, so this is kept at 1.
WORKERS = 1

GRADER_INSTRUCTIONS = """\
You grade answers about a city's municipal code. You are given the question,
the text of the code sections that answer it, a list of expected facts, and
an answer to grade.

For each expected fact, decide:
- "stated": the answer states it correctly (wording can differ; numbers,
  limits and conditions must match the code)
- "missing": the answer doesn't state it
- "wrong": the answer states something that contradicts the fact or the code

Judge only against the code text and facts given. Extra correct detail is
fine. Note in "notes" anything in the answer that contradicts the code text,
in one or two sentences, or leave it empty.
"""

GRADER_SCHEMA = {
    "type": "object",
    "properties": {
        "facts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "fact": {"type": "string"},
                    "verdict": {"type": "string", "enum": ["stated", "missing", "wrong"]},
                },
                "required": ["fact", "verdict"],
            },
        },
        "notes": {"type": "string"},
    },
    "required": ["facts", "notes"],
}


def grade(client, q: dict, reply: dict, sections: dict) -> dict:
    gold_text = "\n\n".join(
        f"§ {sid} {sections[sid]['heading']}\n{sections[sid]['text']}" for sid in q["gold"]
    )
    facts = "\n".join(f"- {f}" for f in q["facts"])
    prompt = (f"Question: {q['question']}\n\nCode sections:\n{gold_text}\n\n"
              f"Expected facts:\n{facts}\n\nAnswer to grade:\n{reply['answer']}")
    response = settings.generate(
        client,
        model=GRADER,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=GRADER_INSTRUCTIONS,
            response_mime_type="application/json",
            response_schema=GRADER_SCHEMA,
            thinking_config=types.ThinkingConfig(thinking_level="medium"),
            temperature=0,
        ),
    )
    result = json.loads(response.text)
    usage = response.usage_metadata
    out = (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)
    price_in, price_out = settings.PRICES[GRADER]
    result["cost"] = (usage.prompt_token_count * price_in + out * price_out) / 1e6
    return result


def run_one(q, model, index, sections, client):
    start = time.time()
    reply = answer(q["question"], index, sections, client, model=model)
    seconds = time.time() - start
    cited = {c["section"].lstrip("§ ").strip() for c in reply["citations"]}
    row = {
        "id": q["id"], "type": q["type"], "question": q["question"], "model": model,
        "status": reply["status"], "answer": reply["answer"],
        "follow_up": reply.get("follow_up", ""), "cited": sorted(cited),
        "citations_ok": not reply["problems"], "problems": reply["problems"],
        "seconds": round(seconds, 1), "cost": reply["cost"],
    }
    if q["type"] == "not_in_code":
        row["status_ok"] = reply["status"] == "not_in_code"
        row["cites_gold"] = None
        row["grade"] = None
    else:
        row["status_ok"] = reply["status"] != "not_in_code"
        row["cites_gold"] = bool(cited & set(q["gold"]))
        row["grade"] = grade(client, q, reply, sections)
    return row


def summarize(rows: list[dict]) -> dict:
    graded = [r for r in rows if r["grade"]]
    verdicts = [f["verdict"] for r in graded for f in r["grade"]["facts"]]
    return {
        "facts": verdicts.count("stated") / len(verdicts),
        "all facts": sum(all(f["verdict"] == "stated" for f in r["grade"]["facts"])
                         for r in graded) / len(graded),
        "wrong": sum(any(f["verdict"] == "wrong" for f in r["grade"]["facts"])
                     for r in graded) / len(graded),
        "citations ok": sum(r["citations_ok"] for r in rows) / len(rows),
        "cites gold": sum(r["cites_gold"] for r in graded) / len(graded),
        "status ok": sum(r["status_ok"] for r in rows) / len(rows),
        "sec/answer": sum(r["seconds"] for r in rows) / len(rows),
        "$/answer": sum(r["cost"] for r in rows) / len(rows),
        "grading $": sum(r["grade"]["cost"] for r in graded),
    }


def main() -> None:
    models = sys.argv[1:] or MODELS
    questions = [json.loads(line) for line in QUESTIONS.open()]
    index, sections = Index(), load_sections()
    client = settings.genai_client(settings.ANSWER_LOCATION)
    index.semantic("warm up")  # load the embedding client once, before threads
    RESULTS.mkdir(parents=True, exist_ok=True)

    summaries = {}
    for model in models:
        # Each finished answer is saved right away, and questions already in
        # the file are skipped, so a stopped run picks up where it left off.
        path = RESULTS / f"answers-{model}.jsonl"
        done = {json.loads(l)["id"] for l in path.open()} if path.exists() else set()
        todo = [q for q in questions if q["id"] not in done]
        print(f"{model}: {len(done)} already done, answering {len(todo)}...")
        lock = threading.Lock()

        def work(q):
            row = run_one(q, model, index, sections, client)
            with lock, path.open("a") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")

        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            list(pool.map(work, todo))
        rows = [json.loads(l) for l in path.open()]
        order = {q["id"]: i for i, q in enumerate(questions)}
        rows.sort(key=lambda r: order[r["id"]])
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        summaries[model] = summarize(rows)

    metrics = list(next(iter(summaries.values())))
    print(f"\n{'':<20}" + "".join(f"{m:>13}" for m in metrics))
    for model, s in summaries.items():
        cells = []
        for m in metrics:
            if m.startswith("$") or m == "grading $":
                cells.append(f"{s[m]:>13.4f}")
            elif m == "sec/answer":
                cells.append(f"{s[m]:>13.1f}")
            else:
                cells.append(f"{s[m]:>13.0%}")
        print(f"{model:<20}" + "".join(cells))

    for model in models:
        rows = [json.loads(l) for l in (RESULTS / f"answers-{model}.jsonl").open()]
        print(f"\n{model}: questions not fully right")
        for r in rows:
            issues = []
            if not r["status_ok"]:
                issues.append(f"status {r['status']}")
            if not r["citations_ok"]:
                issues.append("citation check failed")
            if r["grade"]:
                bad = [f"{f['verdict']}: {f['fact']}" for f in r["grade"]["facts"]
                       if f["verdict"] != "stated"]
                issues += bad
            if issues:
                print(f"  {r['id']} {r['question'][:50]}")
                for issue in issues:
                    print(f"      - {issue}")


if __name__ == "__main__":
    main()
