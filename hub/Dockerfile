# Regional 311 hub: one county-wide front door that files each report with
# the right town's own Pinpoint 311.
#
# Build from the REPOSITORY ROOT (the page is built from frontend/):
#   docker build -f hub/Dockerfile -t pinpoint-hub .
# hub/Dockerfile.dockerignore keeps the context to what the two stages read.

# ---- the page: the town portal's own components, built as a second entry
# (frontend/frontdoor.html). Same node image and `npm ci` as frontend/Dockerfile.
FROM node:20-alpine AS web

WORKDIR /app
COPY frontend/package*.json ./
RUN npm ci

COPY frontend/ ./
# Typecheck like the portal's build, then only the front-door entry. The
# licence notices for everything bundled ship beside it.
RUN mkdir -p public \
 && node scripts/generate-licenses.mjs \
 && npx tsc --noEmit -p tsconfig.json \
 && npx vite build --config vite.frontdoor.config.ts \
 && cp public/third-party-licenses.txt dist-frontdoor/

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
# Only the front door's build output: frontdoor.html, assets/, licence notices.
COPY --from=web /app/dist-frontdoor ./web

USER hub
VOLUME ["/data"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import os,urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT','8080'), timeout=4).status == 200 else 1)"

# Access logs come from the app itself (path only, never the query string,
# which can carry an address being searched).
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port \"$PORT\" --proxy-headers --forwarded-allow-ips=\"$FORWARDED_ALLOW_IPS\" --no-access-log --no-server-header"]
