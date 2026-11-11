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

The page residents see is built from the **town portal's own React
components** (`frontend/`, second Vite entry `frontdoor.html` →
`src/frontdoor/`), so the county front door looks and behaves like a town's
Pinpoint portal: the same header and non-emergency banner, address box and
map (LocationPicker), category cards, form fields, photo picker, redirect
notice and confirmation screen. It is one page served at `/`, `/find` and
`/county`, fed by the hub's API below.

The code is generic. Everything place-specific (county, towns, URLs, road
owners, contacts) comes from a JSON config file and environment variables at
deploy time. `config.example.json` and `example/*.geojson` describe a
**fictional** county used by the tests and for local runs.

## How a report flows

1. **Where.** The portal's LocationPicker: address search, "Use my location",
   or a pin on the map. Map and address search are the front-door member's
   own (its map provider and geocoder, through the relayed `/api/gis/*`
   calls below); answers outside the county bounding box are dropped. Without
   a working map the address box alone is enough.
2. **Resolve.** Point-in-polygon against the municipalities GeoJSON.
   - Inside a **member** town: "*Town* will handle this."
   - Inside a **non-member** town: that town's contacts (phone, website, its
     own reporting tool, email, note). If the pin is within `road_distance_m`
     (25 m) of a road whose owner is a member (a county road), the resident is
     also offered that member's road categories.
   - Outside every municipality: "outside the county".
3. **What.** The member's categories, fetched live from its Pinpoint
   (`services.json` plus `services/{code}.json` for custom questions), cached 5
   minutes; a stale copy is served if the town is briefly down.
4. **Road check** (`POST /api/route`). Only when the chosen category is one of
   that member's `road_categories`: the nearest road within 25 m decides.
   Its owner code is looked up in `road_owners`:
   - owner is a **member** (e.g. the county) → the report goes to that member,
     with the category mapped through `category_map` ("This is a county road,
     so the county will handle it");
   - owner is an **agency** (state DOT, toll authority) → a redirect screen with
     the agency's contacts; nothing is filed;
   - otherwise the town keeps it.
5. **Details.** Description (10–4000 characters; Pinpoint's own minimum is
   10), the category's questions by datatype (the portal's question fields),
   up to 3 photos (checked and blurred at pick time by the front-door member,
   like the portal; sent resized in the browser to 1600 px JPEG, and screened
   again by the town that files them), optional name, email and phone,
   language.
6. **Submit.** The hub re-runs the location and road rules itself, validates
   answers and photos, and makes **one** server-to-server
   `POST {base_url}/api/open311/v2/requests.json` with the member's api_key.
   It never retries (a retry after a timeout could file a duplicate).
7. **Done.** The town's reference number and a link to
   `{public_url}/#track/{id}` on the town's own portal. The hub records only
   `service_request_id → member, created_at` for "Find my request".

`/find` looks a reference number up in that index, and falls back to asking
each member's GeoReport token endpoint (which reveals only that the id exists)
so reports filed directly with a town are found too.

`/county` shows requests from members that share them (map, list, counts by
town, category and status; filters for towns, category, status and dates; last
90 days by default) through each member's partner endpoint. A town that has
turned sharing off is shown as **Not shared**, and the page says it is that
town's choice.

## API

| Method | Path | Notes |
| --- | --- | --- |
| GET | `/health` | 200 + last-known reachability per member (refreshed in the background every 5 min). No secrets. |
| GET | `/api/config` | Public config: county, members (names, colours, public URLs, phones), non-members' contacts, agencies, string overrides. |
| GET | `/api/municipalities` | Simplified municipality outlines (GeoJSON), tagged member / non-member. |
| GET | `/api/geocode?q=` | Census geocoder, filtered to the bbox. 30/min per IP. |
| GET | `/api/resolve?lat=&lng=` | `status` member / non_member / outside, `road`, `road_offer`. |
| GET | `/api/services/{member}[?scope=road]` | Categories with their questions. |
| POST | `/api/route` | `{lat,lng,member,service_code}` → `{action: file, member, service_code, service, changed, reason}` or `{action: agency, agency}`. |
| POST | `/api/submit` | See below. 6/min per IP, body ≤ 10 MB. |
| GET | `/api/find?id=[&redirect=true]` | JSON with the tracking URL, or 302 to it. |
| GET | `/api/overview?towns=a,b&category=&status=open,closed&from=YYYY-MM-DD&to=` | County view data. |
| GET | `/api/gis/config` | Relayed to the front-door member: its public map settings (provider, browser key). |
| GET | `/api/gis/geocode?address=` | Relayed; an answer outside the bbox becomes 404. 30/min per IP. |
| GET | `/api/gis/reverse-geocode?lat=&lng=` | Relayed; only inside the bbox. 30/min per IP. |
| POST | `/api/open311/v2/photos/screen` | Relayed (multipart, ≤ 13 MB): the portal's pick-time photo check. 12/min per IP. |

The four relayed paths are the only Pinpoint paths the shared portal
components call on the front door. They are explicit routes, so nothing else
is forwarded: every other `/api/` path is the hub's own or a 404. The relay
sends the parameters the route accepted (and the photo body) to
`frontdoor.member`'s `base_url`, with the hub's User-Agent and the resident's
address as the only `X-Forwarded-For` entry (so the town's per-caller limits
count residents, not the hub). It never forwards the browser's cookies,
`Authorization` or other headers, and never an api_key. Only a JSON answer is
passed back (`Cache-Control: no-store`); anything else is a 502.

`POST /api/submit` takes the category the resident **picked**
(`member`, `service_code`) plus `target_member` / `target_service_code` (what
the browser was shown after the road check). If the hub's own decision differs
it answers `409 {"outcome": "route_changed"}` and files nothing. Outcomes:

| HTTP | `outcome` | Meaning |
| --- | --- | --- |
| 201 | `filed` | `service_request_id`, `track_url` |
| 409 | `redirected` | The town's Pinpoint refused it for that spot; `message`, `contacts` |
| 409 | `agency` | State/authority road; contacts, nothing filed |
| 400 | `rejected` | The town's validation messages |
| 422 | `invalid` | Hub validation (`fields`: description, attribute:CODE, photos, …) |
| 502 | `error` | Town refused the hub's key (401/403) or no key configured; logged |
| 503 | `busy` | Town rate-limited the hub |
| 504 | `unavailable` | Timeout (10 s), connection error or 5xx: "*Town*'s system didn't respond. Your report wasn't sent." |

Every API error is JSON. Validation errors name the field, never echo values.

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
      "road_categories": ["POTHOLE"]            // categories that trigger the road check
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
  "strings": {"en": {"key": "override"}, "es": {}},  // any key in frontend/src/frontdoor/strings.ts
  "frontdoor": {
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
| `HUB_WEB_DIR` | `/app/web` | the built front door (`frontdoor.html`, `assets/`) |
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
(cd frontend && npm ci && npx vite build --config vite.frontdoor.config.ts)
cd hub
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
HUB_CONFIG=config.example.json HUB_DB_PATH=./hub.sqlite3 HUB_WEB_DIR=../frontend/dist-frontdoor \
  .venv/bin/uvicorn app.main:app --port 8080
.venv/bin/python -m pytest -q        # offline; no network needed
```

For page work, `npx vite --config vite.frontdoor.config.ts` (in `frontend/`)
serves `http://localhost:5174/frontdoor.html` with hot reload and proxies
`/api` to the hub on :8080. Page tests: `npx vitest run src/frontdoor`.

Docker, from the **repository root** (the image builds the page from
`frontend/` in a node stage; `hub/Dockerfile.dockerignore` limits the context):

```sh
docker build -f hub/Dockerfile -t pinpoint-hub .
docker run -d --name hub -p 127.0.0.1:8080:8080 \
  -v /srv/hub/config:/config:ro -v hub-data:/data \
  -e HUB_KEY_COUNTY=… -e HUB_KEY_TOWN_A=… pinpoint-hub
```

Put it behind the same reverse proxy as the towns (TLS, HSTS, request-body
limit ~11 MB). On a shared Docker network use the towns' internal service
names as `base_url` so reports never leave the host.

## Security notes

- **Secrets**: api keys only come from env vars named in the config; they are
  never logged, never returned (`/api/config`, `/health` and every error are
  key-free) and only sent to the member they belong to. The partner endpoint
  takes the key as a query parameter by contract, so httpx's URL logging is
  turned off.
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
- **Rate limits** per client IP, in memory (sliding window): submit 6/min,
  geocode 30/min, other API 120/min; 429 with `Retry-After`.
  `X-Forwarded-For` is believed only when the peer is in
  `proxy_trusted_cidrs`, walking from the right past trusted hops.
  Run a single process (the limiter and caches are per process).
- **Headers** on every response: CSP `default-src 'self'`, no inline script,
  fonts bundled (self). With `frontdoor.map_provider` set, that one vendor's
  SDK, tile, font and API hosts are added (the same hosts the town portal's
  Caddyfile policy admits for it), plus `'unsafe-eval'` for the SDK, inline
  styles (the SDKs inject `<style>`; the shared map popups use style
  attributes) and `worker-src blob:`. Without a map provider: self only,
  `worker-src 'none'`. `frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`,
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
