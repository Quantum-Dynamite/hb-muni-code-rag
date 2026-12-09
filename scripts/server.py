"""Web API for the Hermosa Beach code search (Step 7).

The web page sends a question here and gets back the answer, its citations
and a link to every cited section. The answering is the same answer.py the
evaluations tested; this file only adds what a public service needs: limits,
input checks, short retries, logging and permission for the website to call it.

Run it on your computer:
    uv run uvicorn server:app --app-dir scripts --port 8000

Then, in another terminal:
    curl -s localhost:8000/ask -H 'content-type: application/json' \\
         -d '{"question": "how tall can my fence be"}'

Endpoints:
    GET  /     health check: code date and number of sections
    POST /ask  {"question": "..."} -> answer (see to_public for the fields)
"""

import json
import logging
import re
import sys
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

import limits
import settings
from answer import answer, load_sections
from retrieval import Index

# A visitor shouldn't wait minutes while Google is busy: try 3 times (about
# 5 + 10 seconds of waiting) and then say so, instead of 12 like the scripts.
settings.RETRY_ATTEMPTS = 3

# Loaded once when the server starts, then shared by every request.
index = Index()
sections = load_sections()
client = settings.genai_client(settings.ANSWER_LOCATION)
usage = limits.make_usage()

# One JSON line per event. Cloud Run sends these to Cloud Logging, which
# reads "severity" and "message". Questions are logged (to learn what people
# ask and find gaps); IP addresses are not.
logging.basicConfig(stream=sys.stdout, level=logging.INFO, format="%(message)s")
log = logging.getLogger("hermosa")


def log_event(severity: str, message: str, **fields) -> None:
    log.info(json.dumps({"severity": severity, "message": message, **fields}))


app = FastAPI(title="Hermosa Beach code search", docs_url=None, redoc_url=None)
# Browsers only let a web page call an API on another domain if the API says
# that page is allowed. The list is ALLOWED_ORIGINS in settings.py.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["content-type"],
)


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=500)


def visitor_ip(request: Request) -> str:
    # On Cloud Run, Google adds the real address to the END of
    # X-Forwarded-For. Anything before it was sent by the visitor and could
    # be faked to dodge the limit, so take the last one.
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def to_public(reply: dict, remaining: int) -> dict:
    """The fields the web page needs, with a link for every cited section."""
    cited = list(dict.fromkeys(
        re.findall(r"\[(\d+\.\d+\.\d+)", reply["answer"])
        + [c["section"].lstrip("§ ").strip() for c in reply["citations"]]
    ))
    sources = [
        {"section": sid, "heading": sections[sid]["heading"],
         "url": sections[sid]["url"], "status": sections[sid]["status"]}
        for sid in cited if sid in sections
    ]
    # City maps that the cited sections refer to but the code doesn't contain.
    cited_text = " ".join(sections[s["section"]]["text"] for s in sources).lower()
    maps = [
        {"title": m["title"], "url": m["url"]}
        for m in settings.CITY_MAPS if re.search(m["mentions"], cited_text)
    ]
    return {
        "status": reply["status"],  # answered, partial or not_in_code
        "answer": reply["answer"],  # plain text with [17.46.130(B)] citations
        "follow_up": reply.get("follow_up", ""),
        "citations": [
            {"section": c["section"].lstrip("§ ").strip(),
             "subsection": c.get("subsection", ""), "quote": c["quote"]}
            for c in reply["citations"]
        ],
        "sources": sources,
        "maps": maps,  # [{title, url}] for maps the cited sections point to
        "verified": not reply["problems"],  # every citation and quote checked
        "problems": reply["problems"],
        "code_as_of": reply["code_as_of"],
        "model": reply["model"],
        "remaining_today": remaining,
    }


@app.get("/")
def health() -> dict:
    return {"ok": True, "code_as_of": settings.code_as_of(), "sections": len(sections)}


# A plain "def" (not "async def") makes FastAPI run each question in its own
# thread, so one slow answer doesn't hold up the others.
@app.post("/ask")
def ask(body: Question, request: Request) -> dict:
    question = " ".join(body.question.split())
    if len(question) < 3:
        raise HTTPException(422, "Type a question.")
    try:
        remaining = usage.take(limits.visitor_key(visitor_ip(request)))
    except limits.LimitReached as e:
        log_event("NOTICE", "limit reached", reason=e.message)
        raise HTTPException(429, e.message)

    start = time.time()
    try:
        reply = answer(question, index, sections, client)
    except Exception as e:
        log_event("ERROR", "answer failed", question=question, error=repr(e)[:500])
        raise HTTPException(503, "The answering service is busy. Try again in a minute.")

    seconds = round(time.time() - start, 1)
    log_event(
        "INFO", "answered", question=question, status=reply["status"],
        verified=not reply["problems"], seconds=seconds, cost=round(reply["cost"], 5),
        sections=[c["section"] for c in reply["context"]],
    )
    return to_public(reply, remaining)
