# The web API as a container for Cloud Run (Step 7).
# Built by Cloud Build when you run the deploy command in docs/deploy.md.
FROM python:3.13-slim

# uv installs the exact package versions in uv.lock.
COPY --from=ghcr.io/astral-sh/uv:0.9.17 /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Only what answering needs: the code, the search index, the sections and
# the date the code was downloaded. Not the Word file or embedding cache.
COPY scripts/ scripts/
COPY data/processed/index.npz data/processed/chunks.jsonl data/processed/sections.jsonl data/processed/
COPY data/raw/SOURCE.txt data/raw/

ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
# Cloud Run says which port to listen on in $PORT.
CMD exec uvicorn server:app --app-dir scripts --host 0.0.0.0 --port ${PORT:-8080}
