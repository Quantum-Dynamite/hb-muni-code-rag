"""Answer a batch of questions and save the full replies for review.

Usage:
    uv run scripts/try_answers.py
    uv run scripts/try_answers.py "question one" "question two"

Prints a one-screen summary per question and saves everything to
data/processed/answers.jsonl, so answers can be read and compared later
(for example, after changing the model or the prompt).
"""

import json
import sys

import settings
from answer import answer, load_sections, render
from retrieval import Index

QUESTIONS = [
    # The seven from Steps 3 and 4
    "can I rent out my house on Airbnb",
    "how tall can my fence be",
    "can I bring my dog to the beach",
    "what time do construction workers have to stop making noise",
    "do I need a permit to cut down a tree",
    "minimum front yard setback in the R-1 zone",
    "is smoking allowed on the pier",
    # Edge cases
    "what does 17.46.130 say",                         # a section number
    "how tall can I build my house",                    # depends on the zone
    "what is the best restaurant on Pier Avenue",       # not in the code
    "what is the speed limit on the Strand for e-bikes",  # specific, may be partial
]


def main() -> None:
    questions = sys.argv[1:] or QUESTIONS
    index, sections = Index(), load_sections()
    client = settings.genai_client(settings.ANSWER_LOCATION)
    out = settings.PROCESSED / "answers.jsonl"
    total = 0.0
    with out.open("w") as f:
        for question in questions:
            reply = answer(question, index, sections, client)
            f.write(json.dumps(reply, ensure_ascii=False) + "\n")
            total += reply["cost"]
            print(render(reply, sections))
            print("-" * 78)
    print(f"\n{len(questions)} answers, total ${total:.3f}, saved to "
          f"{out.relative_to(settings.ROOT)}")


if __name__ == "__main__":
    main()
