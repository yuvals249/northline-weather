# Northline hub weather risk API (D50). No snapshot, config or secret is in the image: the
# snapshots and config are mounted read-only and secrets come from env_file (compose.yaml, D51).

# ---- build: install the locked dependencies and the package into /app/.venv
FROM python:3.13-slim-bookworm AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.2 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0
WORKDIR /app
COPY pyproject.toml uv.lock .python-version README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable

# ---- run: the virtual environment only, as a non-root user
FROM python:3.13-slim-bookworm
RUN groupadd --system --gid 10001 northline \
    && useradd --system --uid 10001 --gid northline --no-create-home --shell /usr/sbin/nologin northline
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
# The audit folder belongs to the app user, so a new named volume mounted on it does too.
RUN mkdir -p /app/var/audit /app/var/cache && chown -R northline:northline /app/var
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER northline
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('NORTHLINE_PORT', '8000') + '/healthz', timeout=4)"]
# One process: conversations and daily limits are kept in memory (D50).
CMD ["northline", "serve"]
