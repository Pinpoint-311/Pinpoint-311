# Regional 311 hub: one county-wide front door that files each report with
# the right town's own Pinpoint 311.
#
# Build from the REPOSITORY ROOT (the page is the normal portal build of frontend/):
#   docker build -f hub/Dockerfile -t pinpoint-hub .
# hub/Dockerfile.dockerignore keeps the context to what the two stages read.

# ---- the page: the normal resident portal, built exactly as frontend/Dockerfile
# builds it (same node image, `npm ci`, `npm run build`: licence notices,
# typecheck, vite build). The hub switches its location-first mode on through
# /api/system/settings; nothing in the bundle is hub-specific.
FROM node:20-alpine AS web

WORKDIR /app
COPY frontend/package*.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

# ---- the hub
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HUB_CONFIG=/config/config.json \
    HUB_DB_PATH=/data/hub.sqlite3 \
    HUB_WEB_DIR=/app/web \
    PORT=8080 \
    FORWARDED_ALLOW_IPS=127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16

RUN groupadd --system --gid 10001 hub \
 && useradd --system --uid 10001 --gid hub --home-dir /app --shell /usr/sbin/nologin hub \
 && mkdir -p /app /data /config \
 && chown hub:hub /data

WORKDIR /app
COPY hub/requirements.txt .
# --no-deps: requirements.txt pins the whole tree; a missing pin fails the build
# instead of silently resolving whatever is newest.
RUN pip install --no-deps -r requirements.txt && pip check

COPY hub/app ./app
COPY hub/static ./static
# Only the build output: index.html, assets/, icons, manifest, service worker,
# licence notices.
COPY --from=web /app/dist ./web

USER hub
VOLUME ["/data"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import os,urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT','8080'), timeout=4).status == 200 else 1)"

# Access logs come from the app itself (path only, never the query string,
# which can carry an address being searched).
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port \"$PORT\" --proxy-headers --forwarded-allow-ips=\"$FORWARDED_ALLOW_IPS\" --no-access-log --no-server-header"]
