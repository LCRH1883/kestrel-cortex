# Application and worker image. The same image runs the Django app and the
# Django Q2 worker. Document tools are installed here so the host Mac needs
# nothing beyond Docker.
FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# OCR, PDF tooling, LibreOffice (headless Writer) and fonts incl. Korean.
# Heavy layer first so code changes rebuild quickly.
RUN apt-get update && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-eng tesseract-ocr-kor \
        ghostscript qpdf pngquant unpaper \
        libreoffice-writer-nogui \
        pandoc \
        libmagic1 \
        fonts-dejavu fonts-liberation fonts-noto-cjk \
        curl \
    && rm -rf /var/lib/apt/lists/*

# PostgreSQL 17 client tools (pg_dump/pg_restore) for `manage.py upgrade` restore points. They come
# from the PostgreSQL apt repo because Debian bookworm ships 15, which cannot dump a 17 server.
# A separate layer so the heavy tool layer above stays cached.
RUN install -d /usr/share/postgresql-common/pgdg \
    && curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
        https://www.postgresql.org/media/keys/ACCC4CF8.asc \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" \
        > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends postgresql-client-17 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

ARG REQUIREMENTS=requirements-dev.txt
COPY apps/legal/backend/requirements.txt apps/legal/backend/requirements-dev.txt ./
RUN pip install -r ${REQUIREMENTS}

# Run as an unprivileged user; vault and LibreOffice profiles live in volumes. /agent-data holds the AI
# agents' homes and scratch, beside the vault and never in it (the sandbox needs no extra package: Landlock).
RUN useradd --create-home --uid 1000 caseapp \
    && mkdir -p /vault /tmp/caseapp /models /agent-data /run/case-backup \
    && chown -R caseapp:caseapp /vault /tmp/caseapp /models /agent-data /run/case-backup \
    && chmod 700 /run/case-backup
USER caseapp

COPY --chown=caseapp:caseapp core ./core
COPY --chown=caseapp:caseapp modules/legal ./modules/legal
COPY --chown=caseapp:caseapp apps/legal/backend ./apps/legal/backend
COPY --chown=caseapp:caseapp apps/legal/VERSION ./apps/legal/VERSION
COPY --chown=caseapp:caseapp apps/legal/product.toml ./apps/legal/product.toml

ENV PYTHONPATH="/app/apps/legal/backend:/app/core:/app/modules/legal" \
    DJANGO_SETTINGS_MODULE="config.settings"
WORKDIR /app/apps/legal/backend

ARG GIT_COMMIT=unknown
ENV GIT_COMMIT=${GIT_COMMIT}
EXPOSE 8000
CMD ["sh", "-c", "python manage.py migrate --noinput && python manage.py createcachetable && python manage.py runserver 0.0.0.0:8000"]
