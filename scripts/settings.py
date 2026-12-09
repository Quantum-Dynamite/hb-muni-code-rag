"""Settings shared by the scripts. Change models here, not in the scripts."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROCESSED = ROOT / "data" / "processed"

# Your Google Cloud project, with billing and Vertex AI turned on. Set it in
# the GOOGLE_CLOUD_PROJECT environment variable; it is never stored here.
# Scripts log in with your own gcloud login
# (`gcloud auth application-default login`), so no key file is needed.
GCP_PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT", "")
GCP_LOCATION = "us-central1"

# Embedding model and the size of each embedding (a list of this many
# numbers). gemini-embedding-001 makes 3,072 by default; 768 keeps the index
# small with little loss in quality. Changing either means embedding again.
EMBED_MODEL = "gemini-embedding-001"
EMBED_DIM = 768


# Which search feeds the answering model: "semantic_plus" (meaning search
# plus named-section lookup) or "hybrid" (meaning + keyword). Chosen from the
# Step 6 test set; see docs/decisions.md.
SEARCH_MODE = "semantic_plus"

# Model that writes answers. All three Gemini 4 models work in this project
# through the "global" endpoint only (not us-central1). Hydrogen is the
# cheapest; Step 6 compares it with Neon and Carbon on the test set.
ANSWER_MODEL = "gemini-4-hydrogen"
ANSWER_LOCATION = "global"
# How much the model "thinks" before answering: low, medium or high.
# Thinking is billed as output, so higher levels cost more per question.
THINKING_LEVEL = "low"

# Price per million tokens (input, output), for the cost shown with each
# answer. From Google's published prices; check them before relying on this.
PRICES = {
    "gemini-4-hydrogen": (1.50, 7.50),
    "gemini-4-neon": (3.00, 15.00),
    "gemini-4-carbon": (4.00, 20.00),
}

# How many times generate() tries when Google is busy. Batch scripts can wait
# minutes; the web server lowers this so a visitor isn't left waiting.
RETRY_ATTEMPTS = 12

# Web API (Step 7). Limits cap the worst-case bill if the page gets popular
# or someone scripts it. At about $0.015 an answer with Hydrogen, 50 a day
# is at most about $0.75 a day, or $23 a month.
DAILY_LIMIT = 50           # answers per day, for all visitors together
PER_VISITOR_LIMIT = 15     # answers per day from one visitor (IP address)
LIMIT_TIMEZONE = "America/Los_Angeles"  # the day resets at midnight here
# Web pages allowed to call the API from a browser: a comma-separated list in
# the ALLOWED_ORIGINS environment variable, e.g.
# "https://example.com,https://www.example.com". Local development only if unset.
ALLOWED_ORIGINS = [
    o.strip()
    for o in os.environ.get("ALLOWED_ORIGINS", "http://localhost:4321").split(",")
    if o.strip()
]

def code_as_of() -> str:
    """The date the code was downloaded, from data/raw/SOURCE.txt."""
    for line in (ROOT / "data" / "raw" / "SOURCE.txt").open():
        if line.startswith("downloaded:"):
            return line.split(":", 1)[1].strip().split()[0]
    return "unknown"


def genai_client(location: str = GCP_LOCATION):
    from google import genai

    if not GCP_PROJECT:
        raise SystemExit(
            "Set GOOGLE_CLOUD_PROJECT to your Google Cloud project id, e.g.\n"
            "  export GOOGLE_CLOUD_PROJECT=your-project-id"
        )

    return genai.Client(vertexai=True, project=GCP_PROJECT, location=location)


def generate(client, **kwargs):
    """client.models.generate_content, waiting and retrying when Google says
    "429 resource exhausted" (too many requests at once) or has a brief outage.
    New projects start with low per-minute limits, especially for Carbon.
    """
    import random
    import time

    from google.genai import errors

    for attempt in range(RETRY_ATTEMPTS):
        try:
            return client.models.generate_content(**kwargs)
        except errors.APIError as e:
            if e.code in (429, 500, 503) and attempt < RETRY_ATTEMPTS - 1:
                time.sleep(min(120, 5 * 2 ** attempt) * (0.5 + random.random()))
                continue
            raise

# Maps the code adopts but doesn't contain (the downloaded code has only the
# sentence that refers to them). When a cited section matches "mentions",
# the answer links the map. The city puts a new address on each upload, so
# check https://www.hermosabeach.gov/services/maps when the code is refreshed.
CITY_MAPS = [
    {
        "title": "Hermosa Beach zoning map (PDF, August 2024)",
        "url": "https://www.hermosabeach.gov/home/showpublisheddocument/812/638620783357870000",
        # R-3 and R-P point to the "Front Yard Requirements" map; R-2, R-2A
        # and R-2B to the official zoning map. Both are shown on the zoning map.
        "mentions": r"front yard requirements|zoning map",
    },
]
