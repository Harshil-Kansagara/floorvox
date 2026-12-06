FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /srv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

# Install dependencies first (cached layer), without the project itself
COPY pyproject.toml uv.lock* ./
RUN uv sync --no-default-groups --no-install-project

COPY app ./app
COPY web ./web
COPY knowledge ./knowledge

ENV PATH="/srv/.venv/bin:$PATH" PORT=8080 APP_ENV=cloud
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
