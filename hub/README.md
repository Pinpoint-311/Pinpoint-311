# Regional 311 hub

One public site for a whole county. A resident drops a pin (or types an
address), and the report is filed in the **right town's own Pinpoint 311**:
each participating town keeps its own Pinpoint instance, database, categories
and staff. The hub stores no report contents and no personal information.

```
resident ── hub ──┬── Town A's Pinpoint   (Open311 GeoReport v2 + api_key)
                  ├── Town B's Pinpoint
                  └── County's Pinpoint   (county roads, from every town)
```

The page residents see is the **normal Pinpoint portal build** (`frontend/`,
the same `index.html` bundle every town serves). The hub answers the portal's
own `/api/*` calls on the towns' behalf and switches on its one generic
**location-first** mode (`location_first` in `/api/system/settings`; towns
never turn it on): the same "How can we help?" home, then "Where is the
problem?" with the county outline and every participating town's outline on
the map, a "This falls within *Town*" card, that spot's problems in the same
category grid, the same form, the same confirmation and the same tracker,
fed by every sharing town. There is no staff side: `/staff`, `/admin`,
`/login` and their APIs are 404s. `/county` and `/find` redirect to the
tracker (`/#track`).

The code is generic. Everything place-specific (county, towns, URLs, road
owners, contacts) comes from a JSON config file and environment variables at
deploy time. `config.example.json` and `example/*.geojson` describe a
**fictional** county used by the tests and for local runs.

## How a report flows

1. **Where.** The portal's LocationPicker (address search, "Use my location"
   or a pin). Map settings, address search and the photo check come from the
   front-door member (`frontdoor.member`, the county by default).
2. **The spot.** `GET /api/resolve-location`: point-in-polygon against the
   municipalities GeoJSON. A member town gets the "falls within" card (name,
   colour, `seal_path` image). A non-member town gets the portal's redirect
   notice with that town's contacts. Outside every town: nothing is offered.
3. **What.** `GET /api/services/?lat=&lng=` is **one merged list**: the town's
   own categories (its `GET /api/services/`, so icons and custom questions are
   the town's), then the county member's categories the town does not already
   have. Codes match as-is or through `category_aliases`. County categories
   listed in its `road_categories` appear only within `road_distance_m` of a
   road the county owns (`road_owners`); the rest always appear. A non-member
   town gets the county's list alone. Nothing says who handles a tile.
4. **Who handles it** (`POST /api/road-check` when a tile is picked, and again
   at submit):
   1. the owning member's **own routing rules** (its `POST /api/road-check`).
      A redirect to a participating member (by display name, municipality or
      `aliases`) is filed with that member silently, under its matching
      category (same code, alias, `road_owners` category maps). A redirect
      anywhere else is shown with its contacts.
   2. no rule there: the hub's **road data** (`routing.decide`): a road
      category on a member's road goes to that member; on an agency's road
      (state highway, toll road) the resident sees the agency's contacts.
   3. otherwise the owning member keeps it. If the member does not answer, the
      hub's road data decides (fail open, as Pinpoint does).
5. **Submit.** `POST /api/open311/v2/portal/requests` (the portal's own call)
   becomes **one** keyed `POST {base_url}/api/open311/v2/requests.json` with
   description, location, contact fields, `preferred_language`, custom answers
   (label → `attribute[<question id>]`) and photos. A photo checked at pick
   time travels as its handle when the front-door member files it, as the
   redacted copy that check returned otherwise; with neither, the portal
   resends it (409 `stale_photo_handles`). Never retried.
6. **Done.** The portal's confirmation, saying who has the report ("*Mercer
   County* has your report"). The hub keeps only `service_request_id → member`.
7. **Track.** `GET /api/open311/v2/public/requests` merges every member's
   public list, except members whose partner sharing is off. A request's
   detail, comments (read and post) and history are relayed to the member that
   has it (from that list, the index, or each member's token endpoint).

## API

The portal's calls (shapes as in `frontend/src/services/api.ts`):

| Method | Path | Answer |
| --- | --- | --- |
| GET | `/api/system/settings` | County name; the front-door member's colours, hero, legal texts; `location_first: true`; `modules: {}` |
| GET | `/api/system/config` | `translation_enabled` |
| GET | `/api/gis/config` | Front-door member's map config (its boundary = the county outline) + `region_outlines` |
| GET | `/api/map-layers/` | `[]` |
| GET | `/api/resolve-location?lat=&lng=` | `{status, key, place, notice}` |
| GET | `/api/services/?lat=&lng=` | The merged list for the spot, `ServiceDefinition` shape (`[]` without a spot) |
| POST | `/api/road-check` | Redirect only when no participant can take it |
| POST | `/api/open311/v2/portal/requests` | 201 `{service_request_id, photos_pending_review, handled_by}`; errors as `{"detail": …}`. 6/min per IP |
| POST | `/api/open311/v2/photos/screen` | Relayed to the front-door member (≤ 13 MB). 12/min per IP |
| GET | `/api/gis/geocode`, `/api/gis/reverse-geocode` | Relayed; only inside the bbox. 30/min per IP |
| GET/POST | `/api/system/translate/languages`, `/api/system/translate/batch` | Relayed to the front-door member |
| GET | `/api/open311/v2/public/requests` | Merged from sharing members |
| GET | `/api/open311/v2/public/requests/{id}`, `…/comments`, `…/audit-log` | Relayed to the owning member |
| POST | `/api/open311/v2/public/requests/{id}/comments` | `{content}` relayed to the owning member |
| POST | `/api/feedback/platform`, `/api/redirect-ended`, `/api/system/client-errors`, `/api/system/disclaimer/acknowledge` | Accepted and dropped |
| GET | `/brand/seal/{member}`, `/brand/logo` | `seal_path` / `frontdoor.logo_path` images (PNG, JPEG, WebP) |

Explicit routes only; every other `/api/` path is a 404. A relayed call sends
only the fields the route read, with the hub's User-Agent and the resident's
address as the single `X-Forwarded-For` entry. Never the browser's cookies,
`Authorization` or other headers, and never an api_key (only the server-side
filing carries the member's key). Query strings are never logged.

The hub's earlier JSON API is unchanged for other clients: `/health`,
`/api/config`, `/api/municipalities`, `/api/geocode`, `/api/resolve`,
`/api/services/{member}`, `/api/route`, `/api/submit`, `/api/find`,
`/api/overview`.

## Configuration

`HUB_CONFIG` points at the JSON file (default `/config/config.json` in the
image). Relative geodata paths are resolved against the config file's folder.

```jsonc
{
  "county": {
    "name": "…", "short_name": "…",
    "bbox": [minLng, minLat, maxLng, maxLat],   // every lat/lng the API accepts is inside this
    "center": [lat, lng], "zoom": 11,
    "demo_banner": "string or null",           // yellow banner on every page
    "languages": ["en", "es"]
  },
  "geodata": {
    "municipalities_path": "…geojson",          // Polygon/MultiPolygon features
    "municipality_name_property": "name",
    "roads_path": "…geojson",                   // LineString/MultiLineString features (optional)
    "road_owner_property": "owner",             // jurisdiction code, looked up in road_owners
    "road_name_property": "name",
    "road_distance_m": 25
  },
  "members": {
    "<id>": {
      "display_name": "…",
      "municipality": "name as in the geodata, or null for the county",
      "is_county": false,
      "base_url": "http://internal-host:8000",  // the hub calls this
      "public_url": "https://town.example.org", // residents' portal (tracking links)
      "api_key_env": "HUB_KEY_TOWN",            // NAME of the env var holding the key
      "color": "#22c55e", "phone": "…",
      "road_categories": ["POTHOLE"],           // categories that trigger the road check; for the
                                                // county member, the ones shown only near its roads
      "aliases": ["County of …"],               // other names a town's routing rule may use for it
      "seal_path": "seals/town.png"             // optional, for the "falls within" card
    }
  },
  "non_members": {
    "<municipality name>": {"display_name", "phone", "website", "tool_name", "tool_url", "email", "note"}
  },
  "agencies": { "<id>": {"name", "phone", "url", "note"} },
  "road_owners": {
    "C":  {"member": "county", "category_map": {"<town code>": "<county code>"}, "default_category": "POTHOLE",
           "category_map_by_member": {"<member id>": {"<town code>": "<county code>"}}},
    "S":  {"agency": "state_dot"},
    "HA": {"agency": "toll_authority"}
  },
  "proxy_trusted_cidrs": ["127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::1/128", "fc00::/7"],
  "noindex": false,          // true: X-Robots-Tag noindex + robots.txt Disallow /
  "overview_days": 90,
  "strings": {},             // unused by the portal page (kept for older configs)
  "category_aliases": {"ROAD": "POTHOLE"},   // codes that are the same problem, for de-duplication
  "frontdoor": {
    "logo_path": "logo.png",   // optional header logo; else the front-door member's inline logo
    "member": "<id>",          // whose public Pinpoint endpoints the page's map, address search and
                               // photo check use (default: the county member, else the first)
    "map_provider": "esri"     // google | esri | azure | apple | null: the map vendor the CSP admits.
                               // Must match that member's provider (the hub logs a warning if not);
                               // null = no map, the address box still works.
  }
}
```

Mapping rules: `category_map_by_member[town]` is checked first, then
`category_map`, then `default_category`. A mapped code the owner does not
actually offer is logged as a config error and the report stays with the
town rather than being lost.

Environment:

| Variable | Default | |
| --- | --- | --- |
| `HUB_CONFIG` | `/config/config.json` | config file |
| `HUB_DB_PATH` | `/data/hub.sqlite3` | reference-number index |
| `HUB_WEB_DIR` | `/app/web` | the portal build (`index.html`, `assets/`, …) |
| `HUB_KEY_*` | — | one per member, named by `api_key_env` |
| `FORWARDED_ALLOW_IPS` | Docker/private ranges | uvicorn `--forwarded-allow-ips` |
| `PORT` | `8080` | |
| `HUB_LOG_LEVEL` | `INFO` | |

Each member needs an Open311 API key created in its Pinpoint admin
(Open311 settings) and its partner sharing switched on for the county view.

The front-door member's map key is used from the hub's domain: if it is
restricted by HTTP referrer (Google) or origin (Apple MapKit token, Esri key
referrers), add the hub's domain to that allow-list.

## Running

Local, against the fictional example (towns will be "unavailable" unless you
point `base_url`s at real or fake Pinpoints):

```sh
(cd frontend && npm ci && npm run build)
cd hub
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
HUB_CONFIG=config.example.json HUB_DB_PATH=./hub.sqlite3 HUB_WEB_DIR=../frontend/dist \
  .venv/bin/uvicorn app.main:app --port 8080
.venv/bin/python -m pytest -q        # offline; no network needed
```

The page is the portal (`frontend/src/pages/ResidentPortal.tsx`, location-first
mode). Its tests: `npx vitest run src/pages/ResidentPortal.locationFirst.test.tsx`.

Docker, from the **repository root** (the image builds the page from
`frontend/` in a node stage; `hub/Dockerfile.dockerignore` limits the context):

```sh
docker build -f hub/Dockerfile -t pinpoint-hub .
docker run -d --name hub -p 127.0.0.1:8080:8080 \
  -v /srv/hub/config:/config:ro -v hub-data:/data \
  -e HUB_KEY_COUNTY=… -e HUB_KEY_TOWN_A=… pinpoint-hub
```

Put it behind the same reverse proxy as the towns (TLS, HSTS, request-body
limit 13 MB, the towns' own cap on a report with its photos). On a shared Docker network use the towns' internal service
names as `base_url` so reports never leave the host.

## Security notes

- **Secrets**: api keys only come from env vars named in the config; they are
  never logged, never returned (`/api/config`, `/health` and every error are
  key-free) and only sent to the member they belong to: in the filing's JSON
  body, and as an `X-API-Key` header to the partner endpoint (never in a URL,
  which would land in the town's access logs). `/health` answers
  `{"status": "ok"}` to everyone; the per-town detail only to a loopback
  caller with no `X-Forwarded-For` (Docker's healthcheck, `docker exec`).
- **No PII at rest**: the SQLite index has three columns
  (`service_request_id, member, created_at`). Logs are one JSON object per
  line with method, path (no query string), status and timings; request
  bodies are never logged. uvicorn's own access log is off.
- **Input**: pydantic models with `extra="forbid"`; lat/lng must be inside the
  bbox; bodies capped (10 MB submit, 64 KB elsewhere, checked against
  Content-Length and while streaming). Photos: data URIs only, ≤ 3, ≤ 2.5 MB
  decoded, type taken from the magic bytes (JPEG, PNG, WebP), re-encoded.
  Category answers are checked against the town's definition (required,
  list values, numbers, dates) before anything is sent.
- **Location rules are server-side**: the browser's route is advisory; the
  hub re-decides the destination at submit time and refuses a member that
  doesn't cover the point.
- **Rate limits** per client IP (an IPv6 client by its /64), in memory
  (sliding window): submit 6/min, geocode 30/min, other API 120/min; 429
  with `Retry-After`. Past 50,000 clients the least recently seen are dropped.
  `X-Forwarded-For` is believed only when the peer is in
  `proxy_trusted_cidrs`, walking from the right past trusted hops.
  Run a single process (the limiter and caches are per process).
- **Headers** on every response: CSP `default-src 'self'`, no inline script beyond the hash of the build's own service-worker registration,
  fonts bundled (self). With `frontdoor.map_provider` set, that one vendor's
  SDK, tile, font and API hosts are added (the same hosts the town portal's
  Caddyfile policy admits for it), plus `'unsafe-eval'` for the SDK, inline
  styles (the SDKs inject `<style>`; the shared map popups use style
  attributes) and `worker-src 'self' blob:`. Without a map provider: self only,
  `worker-src 'self'` (the portal's service worker). `frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: strict-origin-when-cross-origin`,
  `Permissions-Policy: geolocation=(self)`, optional `X-Robots-Tag: noindex`.
  HSTS is left to the proxy.
- **No duplicate filing**: one POST per submit, no automatic retry; a 2xx
  without an id is reported as "may have been received, call before retrying".
- **Frontend**: React (the portal's components), so upstream text is rendered
  as text; links from upstream data are limited to http(s).

## Accessibility

The page inherits the town portal's accessibility work with its components
(labelled controls, the address combobox as the map alternative, the photo
picker's focus handling, the redirect notice, reduced motion). On top of
that: landmarks, a skip link, one `h1` per step with focus moved to it on every
step change, steps and results announced through the shared live region, and
an error summary that receives focus and links to each field.
