# Hermosa Beach Code Search

Ask questions about the Hermosa Beach Municipal Code in plain English. Get an
answer that cites the exact sections, with links to each one on the city's
official code site (enCodePlus) so you can read the full text in context.

This project is also a comparison: how does search by meaning (RAG) do
against the keyword search on enCodePlus, measured on real resident and
professional questions?

Not legal advice. The official code on enCodePlus is the source of record.

## Results

On 37 test questions with known answers (details and caveats in
[docs/decisions.md](docs/decisions.md)):

| Search | Correct section first | Correct section in top 5 |
|---|---|---|
| This project (the question as typed) | 81% | 100% |
| enCodePlus keyword search (key words only) | 54% | 70% |

enCodePlus returns nothing for full-sentence questions, so it was given each
question's key words. It misses most when people's words differ from the
code's: "Airbnb" for short-term rental, "styrofoam" for polystyrene.

Answers, on 40 questions with Gemini 4 Hydrogen: 98% of expected facts
stated, no wrong facts, and every quote checked against the section text.
About 10 seconds and $0.02 per answer.

## How it works

1. **Download** the full code as one Word file (`scripts/download_code.py`).
2. **Split** it into sections, keeping each section's number, title, chapter,
   Title and link.
3. **Embed** each section: turn its text into a list of numbers that captures
   its meaning (Google `gemini-embedding-001`).
4. **Search**: find the sections closest to a question, combining meaning
   search with keyword search.
5. **Answer**: a Gemini model writes the answer using only those sections,
   citing each claim.
6. **Evaluate**: score keyword search, meaning search and the combination on
   a fixed set of real questions.

## Status

- [x] Step 1: Download the code
- [x] Step 2: Split into sections, with links to enCodePlus
- [x] Step 3: Embed
- [x] Step 4: Search (meaning + keyword, merged)
- [x] Step 5: Answer (with checked citations)
- [x] Step 6: Evaluate
- [x] Step 7: Put it on the web (https://quantumdynamite.com/hermosa-code)

Decisions and the reasons for them are in [docs/decisions.md](docs/decisions.md).

## Setup

Needs [uv](https://docs.astral.sh/uv/). It installs the right Python version
and packages on first run.

```bash
uv run scripts/download_code.py     # get the Word file
uv run scripts/split_sections.py    # split it into sections
uv run scripts/check_sections.py    # check the sections for problems
uv run scripts/make_chunks.py       # cut sections into searchable pieces
uv run scripts/embed_chunks.py      # embed the pieces (needs Google Cloud login)
uv run scripts/search.py "how tall can my fence be"              # hybrid
uv run scripts/search.py "how tall can my fence be" --mode keyword
uv run scripts/compare_search.py                                 # all three side by side
uv run scripts/answer.py "can I rent out my house on Airbnb"     # a cited answer
uv run scripts/try_answers.py                                    # 11 test questions
uv run uvicorn server:app --app-dir scripts --port 8000           # the web API, on your computer
```

Google Cloud: you need your own project with billing and Vertex AI turned
on. Log in once per computer, and tell the scripts which project to use:

```bash
gcloud auth application-default login
gcloud auth application-default set-quota-project YOUR_PROJECT_ID
export GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID
```

No key files are needed or used. Never commit one: `.gitignore` blocks the
usual names.

## License

MIT. See [LICENSE](LICENSE). The municipal code itself belongs to the City
of Hermosa Beach; the official version is on enCodePlus.
