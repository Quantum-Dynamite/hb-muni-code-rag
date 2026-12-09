"""Answer a question about the Hermosa Beach code, with checked citations.

Usage:
    uv run scripts/answer.py "how tall can my fence be"
    uv run scripts/answer.py "can I rent out my house on Airbnb" --show-context

How an answer is made:
1. Search for the top sections (settings.SEARCH_MODE).
2. Add related sections the model may need:
   - sections the top results cite by number ("see Section 17.46.210"), and
   - the next section in the same chapter for the top results. Rules are
     often split across neighbors: 5.84.020 bans short-term rentals "except
     in the Coastal Zone", and the coastal-zone rule is the next section,
     5.84.030, which no search found.
3. Send the question and those sections to Gemini with strict instructions:
   answer only from these sections, cite every claim, quote exact wording,
   say so when the code doesn't answer, ask when the answer depends on a
   fact we don't have (like the property's zone).
4. Check the reply: every cited section must be one we sent, and every quote
   must appear word for word in that section. Anything that fails is flagged,
   not hidden.
"""

import argparse
import json
import re

from google.genai import types

import settings
from retrieval import Index

TOP_SECTIONS = 10       # from search
CITED_FROM_TOP = 10     # follow cross-references from this many top results...
CITED_MAX_RANK = 50     # ...but only to sections that rank this high themselves
NEIGHBORS_FROM_TOP = 3  # add the next section in the chapter for this many
MAX_SECTIONS = 16
LONG_SECTION_WORDS = 1500  # longer sections are sent as matched pieces only
PIECE_MAX_RANK = 30        # ...every piece ranked this high among all 2,096

INSTRUCTIONS = """\
You answer questions about the Hermosa Beach, California Municipal Code for
residents and for professionals such as architects, contractors and realtors.

Use ONLY the code sections provided below. Do not use outside knowledge about
Hermosa Beach, other cities, state law or general practice. If the sections
don't answer the question, say so plainly and set status to "not_in_code".
Never guess.

How to write the answer:
- Start with a one- or two-sentence plain-English answer.
- Then give the specifics a professional needs: exact numbers, conditions,
  exceptions and which zone or situation each applies to. Put them after a
  blank line, as a list: each specific on its own line, starting with "- ".
- After every statement drawn from the code, cite it in square brackets with
  the section and, when there is one, the subsection, e.g. [17.46.130(B)] or
  [17.46.130(B)(2)]. Use only section numbers from the provided sections.
- If the answer depends on something the question doesn't say (for example
  the zone, whether the property is in the Coastal Zone, the lot size, or
  whether it's residential or commercial), explain how the answer differs
  and put one short clarifying question in follow_up.
- Mention exceptions and cross-references the sections contain, such as
  "see Chapter 17.46", when they could change the answer.
- Some sections say a requirement is shown on a city map (such as the map
  entitled "Front Yard Requirements" or the official zoning map). You don't
  have the maps, but the reader gets a link to the city's zoning map, which
  shows them. Say it plainly, e.g. "The front setback is set by the city's
  zoning map", and give any minimum the section itself states. Don't guess
  what the map shows, and don't say the map is missing or "not provided".
- Some sections say the details are in a document "on file with the city"
  (such as the parking lot design standards). Say that plainly, e.g. "Stall
  widths for open parking are set by the city's parking lot design
  standards, available from the city", instead of saying a section is
  missing.
- If something the question asks isn't in the sections, say "The code
  sections this search found don't state..." rather than "the provided
  sections".
- If a provided section is only loosely related, ignore it.
- Keep it under about 250 words. No legal advice language beyond the facts.

citations: list each section you cited, with a short exact quote (copied
word for word from that section, at most about 30 words) that supports what
you said.

status: "answered" if the sections fully answer it, "partial" if they answer
part of it or it depends on facts not given, "not_in_code" if they don't
address it.
"""

ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["answered", "partial", "not_in_code"]},
        "answer": {
            "type": "string",
            "description": "Plain text. A one- or two-sentence answer, a blank line, "
                           "then one line per specific, each starting with \"- \".",
        },
        "follow_up": {"type": "string", "description": "A clarifying question, or empty."},
        "citations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "section": {"type": "string"},
                    "subsection": {"type": "string"},
                    "quote": {"type": "string"},
                },
                "required": ["section", "quote"],
            },
        },
    },
    "required": ["status", "answer", "citations"],
}


def load_sections() -> dict[str, dict]:
    return {
        s["id"]: s
        for s in map(json.loads, (settings.PROCESSED / "sections.jsonl").open())
    }


def gather_context(question: str, index: Index, sections: dict) -> list[dict]:
    """Pick the sections to show the model, each tagged with why it's there."""
    ranked = index.search(question)
    results = ranked[:TOP_SECTIONS]
    chosen = {r.section_id: {"why": "search", "chunk_ids": set()} for r in results}

    # Long sections are sent as the pieces that match: their best piece, plus
    # any other piece that ranks high for the question on its own. (A
    # question about sidewalk dining asks about the permit, the clear walkway
    # and insurance, which are in different pieces of 12.16.090.)
    piece_rank = index.piece_ranks(question)
    for r in results:
        chosen[r.section_id]["chunk_ids"].add(r.chunk["chunk_id"])
    for c in index.chunks:
        if c["section_id"] in chosen and piece_rank[c["chunk_id"]] <= PIECE_MAX_RANK:
            chosen[c["section_id"]]["chunk_ids"].add(c["chunk_id"])

    # How each section ranks for this question. A "see Section X" is followed
    # only when X is itself somewhat relevant: "parking spaces" follows
    # 17.44.090 to the stall-size rules in 17.44.130, but R-1 permitted uses
    # doesn't drag in the day care sections it mentions.
    rank = {}
    for r in ranked:
        rank.setdefault(r.section_id, len(rank) + 1)

    def add(section_id: str, why: str):
        s = sections.get(section_id)
        if (len(chosen) < MAX_SECTIONS and s and s["status"] == "in_force"
                and section_id not in chosen):
            chosen[section_id] = {"why": why, "chunk_ids": set()}

    order = list(sections)  # sections in code order
    for r in results[:CITED_FROM_TOP]:
        for ref in re.findall(r"\b(\d+\.\d+\.\d+)\b", sections[r.section_id]["text"]):
            if rank.get(ref, 10**6) <= CITED_MAX_RANK:
                add(ref, f"cited by {r.section_id}")
    for r in results[:NEIGHBORS_FROM_TOP]:
        position = order.index(r.section_id)
        if position + 1 < len(order):
            following = order[position + 1]
            if following.rsplit(".", 1)[0] == r.section_id.rsplit(".", 1)[0]:
                add(following, f"follows {r.section_id}")

    context = []
    for section_id, info in chosen.items():
        s = sections[section_id]
        text = s["text"]
        if s["word_count"] > LONG_SECTION_WORDS and info["chunk_ids"]:
            pieces = [c for c in index.chunks if c["chunk_id"] in info["chunk_ids"]]
            text = "\n...\n".join(c["text"].split("\n\n", 1)[1] for c in pieces)
        context.append({"section": s, "text": text, "why": info["why"]})
    return context


def format_context(context: list[dict]) -> str:
    blocks = []
    for item in context:
        s = item["section"]
        effective = f" (effective {s['effective']})" if s["effective"] else ""
        blocks.append(
            f"<section number=\"{s['id']}\">\n"
            f"§ {s['id']} {s['heading']}{effective}\n"
            f"{s['title']} > {s['chapter']}\n\n"
            f"{item['text']}\n</section>"
        )
    return "\n\n".join(blocks)


def squash(text: str) -> str:
    """Lowercase and collapse spaces and quote styles, for quote checking."""
    text = text.lower().replace("“", '"').replace("”", '"').replace("’", "'")
    return re.sub(r"\s+", " ", text).strip()


def quote_matches(quote: str, section_text: str) -> bool:
    """True if the quote appears word for word, allowing "..." for omissions.

    "It shall be unlawful ... for thirty (30) days" passes when both pieces
    appear in the section in that order.
    """
    position = 0
    for piece in re.split(r"\.\.\.|…|\[\.\.\.\]", quote):
        piece = squash(piece).strip(' ."\',;:')
        if not piece:
            continue
        found = section_text.find(piece, position)
        if found < 0:
            return False
        position = found + len(piece)
    return True


def check(reply: dict, context: list[dict]) -> list[str]:
    """Return a list of problems with the reply's citations."""
    sent = {item["section"]["id"]: squash(item["section"]["text"]) for item in context}
    problems = []
    cited_inline = set(re.findall(r"\[(\d+\.\d+\.\d+)", reply["answer"]))
    for section_id in cited_inline - sent.keys():
        problems.append(f"answer cites § {section_id}, which wasn't provided")
    for citation in reply["citations"]:
        section_id = citation["section"].lstrip("§ ").strip()
        if section_id not in sent:
            problems.append(f"citation § {section_id} wasn't provided")
        elif not quote_matches(citation["quote"], sent[section_id]):
            problems.append(f"quote from § {section_id} isn't word for word: "
                            f"\"{citation['quote']}\"")
    return problems


def answer(question: str, index: Index, sections: dict, client=None,
           model: str | None = None) -> dict:
    model = model or settings.ANSWER_MODEL
    client = client or settings.genai_client(settings.ANSWER_LOCATION)
    context = gather_context(question, index, sections)
    prompt = (
        f"Code sections (Hermosa Beach Municipal Code as of {settings.code_as_of()}):\n\n"
        f"{format_context(context)}\n\nQuestion: {question}"
    )
    response = settings.generate(
        client,
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=INSTRUCTIONS,
            response_mime_type="application/json",
            response_schema=ANSWER_SCHEMA,
            thinking_config=types.ThinkingConfig(thinking_level=settings.THINKING_LEVEL),
            temperature=0,
        ),
    )
    reply = json.loads(response.text)
    usage = response.usage_metadata
    output_tokens = (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)
    price_in, price_out = settings.PRICES.get(model, (0, 0))
    reply.update({
        "question": question,
        "problems": check(reply, context),
        "context": [{"section": c["section"]["id"], "why": c["why"]} for c in context],
        "tokens_in": usage.prompt_token_count,
        "tokens_out": output_tokens,
        "cost": (usage.prompt_token_count * price_in + output_tokens * price_out) / 1e6,
        "model": model,
        "code_as_of": settings.code_as_of(),
    })
    return reply


def render(reply: dict, sections: dict) -> str:
    """Format a reply for the terminal, with links for every cited section."""
    lines = [f"\nQ: {reply['question']}", f"[{reply['status']}]\n", reply["answer"]]
    if reply.get("follow_up"):
        lines += ["", f"To answer more precisely: {reply['follow_up']}"]
    cited = list(dict.fromkeys(
        re.findall(r"\[(\d+\.\d+\.\d+)", reply["answer"])
        + [c["section"].lstrip("§ ").strip() for c in reply["citations"]]
    ))
    if cited:
        lines += ["", "Sources:"]
        for section_id in cited:
            s = sections.get(section_id)
            if s:
                lines.append(f"  § {section_id} {s['heading']}\n    {s['url']}")
    if reply["problems"]:
        lines += ["", "CITATION CHECK FAILED:"] + [f"  - {p}" for p in reply["problems"]]
    else:
        lines += ["", "Citation check: every cited section was provided and every quote matches."]
    lines.append(
        f"\nCode as of {reply['code_as_of']} · {reply['model']} · "
        f"{reply['tokens_in']:,} tokens in, {reply['tokens_out']:,} out · "
        f"${reply['cost']:.4f} · Not legal advice."
    )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("question")
    parser.add_argument("--show-context", action="store_true",
                        help="list the sections sent to the model and why")
    args = parser.parse_args()

    index, sections = Index(), load_sections()
    reply = answer(args.question, index, sections)
    if args.show_context:
        print("\nSections sent to the model:")
        for c in reply["context"]:
            print(f"  § {c['section']:<10} {c['why']}")
    print(render(reply, sections))


if __name__ == "__main__":
    main()
