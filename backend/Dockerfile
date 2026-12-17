# Build from the repository root with -f backend/Dockerfile.
FROM python:3.11-slim-bookworm AS deps
ENV POETRY_VIRTUALENVS_IN_PROJECT=true
WORKDIR /workspace/backend
RUN python -m pip install --no-cache-dir poetry==2.5.1
COPY backend/poetry.lock backend/pyproject.toml backend/README.md ./
RUN poetry install --only main --no-root --no-interaction --no-ansi

FROM python:3.11-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libpq5 ca-certificates \
    && rm -rf /var/lib/apt/lists/* && useradd --create-home app
WORKDIR /workspace
ENV PATH="/workspace/backend/.venv/bin:$PATH" \
    PYTHONPATH="/workspace:/workspace/backend" \
    PYTHONDONTWRITEBYTECODE=1
COPY --from=deps /workspace/backend/.venv ./backend/.venv
COPY backend/app ./backend/app
COPY backend/assets ./backend/assets
COPY backend/scripts ./backend/scripts
COPY backend/bootstrap ./backend/bootstrap
COPY backend/supabase ./backend/supabase
COPY tools/verification ./tools/verification
COPY ops/sql ./ops/sql
USER app
CMD ["python", "-m", "backend.bootstrap.run_server"]
