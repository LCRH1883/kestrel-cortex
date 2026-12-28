FROM python:3.13-slim-bookworm AS backend
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /opt/osint
COPY apps/osint/backend/requirements.txt /tmp/osint-requirements.txt
# Compile the pinned Pillow fix with image codecs, then remove the build tools.
RUN set -eu; \
    build_deps="gcc libc6-dev zlib1g-dev libjpeg62-turbo-dev libwebp-dev libtiff-dev libopenjp2-7-dev libfreetype6-dev liblcms2-dev"; \
    apt-get update; \
    apt-get install -y --no-install-recommends $build_deps \
        zlib1g libjpeg62-turbo libwebp7 libwebpdemux2 libwebpmux3 libtiff6 libopenjp2-7 libfreetype6 liblcms2-2; \
    pip install --no-cache-dir -r /tmp/osint-requirements.txt; \
    apt-get purge -y --auto-remove $build_deps; \
    rm -rf /var/lib/apt/lists/*; \
    python -c "from PIL import Image, ImageMath, ImageCms, ImageFont, WebPImagePlugin"; \
    useradd --create-home --uid 10001 osint
# On-demand recognition uses only the installed languages and the locally rendered page.
RUN apt-get update && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-eng tesseract-ocr-kor \
    && rm -rf /var/lib/apt/lists/*

FROM node:22-bookworm-slim AS web-dependencies
WORKDIR /src
COPY package.json package-lock.json ./
COPY apps/osint/web/package.json apps/osint/web/
COPY modules/osint/web/package.json modules/osint/web/
COPY shared/api-client/package.json shared/api-client/
COPY shared/ui/package.json shared/ui/
COPY shared/viewers/package.json shared/viewers/
RUN npm ci --workspace apps/osint/web --workspace modules/osint/web --include-workspace-root=false --no-fund --no-audit

FROM web-dependencies AS web
COPY shared/api-client shared/api-client
COPY shared/ui shared/ui
COPY shared/viewers/package.json shared/viewers/
COPY shared/viewers/src/source/mediaKeys.ts shared/viewers/src/source/mediaWords.ts shared/viewers/src/source/
COPY modules/osint/web modules/osint/web
COPY apps/osint/web apps/osint/web
RUN npm run build --workspace apps/osint/web

FROM backend
COPY core/caseorg_core/__init__.py core/caseorg_core/
COPY core/caseorg_core/workspaces core/caseorg_core/workspaces
COPY core/caseorg_core/chats/__init__.py core/caseorg_core/chats/
COPY core/caseorg_core/chats/services/__init__.py core/caseorg_core/chats/services/speech_engine.py core/caseorg_core/chats/services/speech_fetch.py core/caseorg_core/chats/services/
COPY core/caseorg_core/documents/media_sound.py core/caseorg_core/documents/
COPY core/caseorg_core/documents/__init__.py core/caseorg_core/documents/csv_export.py core/caseorg_core/documents/errors.py core/caseorg_core/documents/workbooks.py core/caseorg_core/documents/
COPY core/caseorg_core/extraction/__init__.py core/caseorg_core/extraction/sections.py core/caseorg_core/extraction/docx_sections.py core/caseorg_core/extraction/xlsx_rows.py core/caseorg_core/extraction/
COPY core/caseorg_core/extraction/page_ocr.py core/caseorg_core/extraction/html_encoding.py core/caseorg_core/extraction/html_layout.py core/caseorg_core/extraction/
COPY core/caseorg_core/correspondence/__init__.py core/caseorg_core/correspondence/msg_builder.py core/caseorg_core/correspondence/
COPY core/caseorg_core/correspondence/parsers/__init__.py core/caseorg_core/correspondence/parsers/eml.py core/caseorg_core/correspondence/parsers/html_text.py core/caseorg_core/correspondence/parsers/mail_encoding.py core/caseorg_core/correspondence/parsers/msg.py core/caseorg_core/correspondence/parsers/
COPY core/caseorg_core/platform/fonts core/caseorg_core/platform/fonts
COPY core/caseorg_core/platform/__init__.py core/caseorg_core/platform/headers.py core/caseorg_core/platform/loopback.py core/caseorg_core/platform/desktop_config.py core/caseorg_core/platform/spa.py core/caseorg_core/platform/
COPY modules/osint/caseorg_osint modules/osint/caseorg_osint
COPY apps/osint/backend backend
COPY apps/osint/browser/manifest.json apps/osint/browser/popup.html apps/osint/browser/popup.css apps/osint/browser/popup.js apps/osint/browser/handoff.js ./browser/
COPY apps/osint/product.toml apps/osint/VERSION ./
COPY --from=web /src/apps/osint/web/dist ./web
ENV HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 \
    PYTHONPATH=/opt/osint/core:/opt/osint/modules/osint:/opt/osint/backend \
    DJANGO_SETTINGS_MODULE=osint_config.settings CASEORG_WEB_DIST_DIR=/opt/osint/web
WORKDIR /opt/osint/backend
USER osint
EXPOSE 8000
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "8", "osint_config.wsgi:application"]
