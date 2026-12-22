# FirstPR web app (v2). Build: docker build -t firstpr .
# Run:   docker run -p 8000:8000 -e ANTHROPIC_API_KEY=sk-ant-... firstpr
FROM python:3.12-slim

# git: the agent clones repos. No compilers or other tools: the web app never runs project code.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Run as an unprivileged user; clones go to its home (~/.firstpr) and temp folders.
RUN useradd --create-home --uid 10001 firstpr
WORKDIR /app

COPY pyproject.toml README.md ./
COPY firstpr ./firstpr
RUN pip install --no-cache-dir ".[web]"

USER firstpr
ENV PYTHONUNBUFFERED=1 \
    PORT=8000 \
    FIRSTPR_MEMORY=off
EXPOSE 8000

# Hosting platforms set $PORT. Shell form so it expands; exec so the server gets SIGTERM directly
# and shuts down within seconds on redeploys, even with pages open (docs/design/v2-web-app.md).
CMD exec firstpr web --host 0.0.0.0 --port ${PORT}
