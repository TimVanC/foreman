# Foreman worker. Railway runs it as a cron job: process the queue, then exit.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    FOREMAN_DATA_DIR=/data

# Playwright's bundled Node driver needs libatomic, which slim images leave out.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libatomic1 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
# Editable install so prompts/ and migrations/ resolve next to the source in /app.
RUN pip install -e ".[browser]" \
 && python -m playwright install --with-deps --only-shell chromium

COPY migrations ./migrations
COPY prompts ./prompts
COPY config ./config

CMD ["foreman", "run", "--no-export", "--workers", "4"]
