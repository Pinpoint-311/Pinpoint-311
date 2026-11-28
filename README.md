<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="frontend/public/pinpoint311_logo_dark_transparent.png">
    <img src="frontend/public/pinpoint311_logo_light.png" alt="Pinpoint 311" height="60">
  </picture>
</h1>

<p align="center"><strong>Open-source, self-hosted 311 for small and mid-size towns.</strong></p>

<p align="center">
  <a href="https://pinpoint311.org"><img src="https://img.shields.io/badge/Website-pinpoint311.org-6366f1.svg" alt="Website"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT"></a>
  <a href="https://hcb.hackclub.com/pinpoint-311"><img src="https://img.shields.io/badge/Fiscal%20Sponsor-Hack%20Club-ec3750.svg" alt="Fiscally Sponsored by Hack Club"></a>
  <a href="https://github.com/Pinpoint-311/Pinpoint-311/actions/workflows/build-publish.yml"><img src="https://github.com/Pinpoint-311/Pinpoint-311/actions/workflows/build-publish.yml/badge.svg" alt="Build status"></a>
  <a href="https://github.com/Pinpoint-311/Pinpoint-311/actions/workflows/accessibility.yml"><img src="https://github.com/Pinpoint-311/Pinpoint-311/actions/workflows/accessibility.yml/badge.svg" alt="Accessibility audit"></a>
</p>

<p align="center">
  <a href="https://demo.pinpoint311.org">Live demo</a> &middot;
  <a href="#at-a-glance">At a glance</a> &middot;
  <a href="#who-its-for">Who it's for</a> &middot;
  <a href="#features">Features</a> &middot;
  <a href="#try-it">Try it</a> &middot;
  <a href="#how-it-works">How it works</a> &middot;
  <a href="#documentation">Docs</a>
</p>

Residents report non-emergency problems (a pothole, a broken streetlight, a
missed pickup) without creating an account. Staff triage, route and close them
from one dashboard, and administrators configure everything in the browser. The
town runs it on its own server and owns the database. MIT-licensed, no per-seat
fees, and it keeps working when any optional cloud service is off.

Pinpoint 311 is software only. The town, or its IT, runs the servers. This
README describes release **1.9.0-rc26**.

## At a glance

<table>
  <tr>
    <td width="33%" valign="top"><strong>No-account reporting</strong><br>Pick a category, drop a pin, add up to three photos, and follow the report through a private link.</td>
    <td width="33%" valign="top"><strong>One staff queue</strong><br>List, map, and detail views. Assigned to Me, My Departments, and All Departments for admins.</td>
    <td width="33%" valign="top"><strong>Configured in the browser</strong><br>Branding, users, departments, categories, routing, and every provider credential.</td>
  </tr>
  <tr>
    <td valign="top"><strong>Photo privacy</strong><br>Faces and license plates are blurred, and EXIF and GPS data stripped, before a photo is stored. Plates are found by a model that runs on your server.</td>
    <td valign="top"><strong>Content moderation</strong><br>Explicit text and images are refused. Milder language is flagged for staff. A photo that cannot be checked is held for review.</td>
    <td valign="top"><strong>Optional AI, never in charge</strong><br>Suggests a priority, a summary and safety flags, and records which model wrote them. It never routes, assigns, or closes a report.</td>
  </tr>
  <tr>
    <td valign="top"><strong>Maps and GIS layers</strong><br>Google Maps, Esri ArcGIS, Azure Maps or Apple MapKit. Point layers, parcel and zone polygons, and layers imported from an ArcGIS link.</td>
    <td valign="top"><strong>Triage context</strong><br>Nearby similar reports, critical sites nearby, weather, asset history, and the parcel or zone, shown to staff on every report.</td>
    <td valign="top"><strong>Road-based routing</strong><br>A report on a road another agency maintains shows that agency's contacts instead of a form.</td>
  </tr>
  <tr>
    <td valign="top"><strong>Work orders, notes and SLA</strong><br>Printable work orders, public replies and internal notes with @-tags, and an optional response-time target per category.</td>
    <td valign="top"><strong>Public map and tracker</strong><br>Community map and list with personal details removed. Private tracking links for each report.</td>
    <td valign="top"><strong>More than 100 languages</strong><br>Interface, categories, and resident text, with translation turned on and under a daily and monthly budget.</td>
  </tr>
  <tr>
    <td valign="top"><strong>Connects to town systems</strong><br>Accela, Esri ArcGIS, Tyler, any Open311 endpoint, or a generic REST API, with retries and a backlog.</td>
    <td valign="top"><strong>Open311 API</strong><br>GeoReport v2 in JSON and XML, with keys the town issues and can revoke.</td>
    <td valign="top"><strong>Staff sign-in and secrets</strong><br>Auth0, Microsoft Entra ID, Okta or generic OIDC. Secrets in the database, Google Secret Manager, AWS Secrets Manager or Azure Key Vault.</td>
  </tr>
  <tr>
    <td valign="top"><strong>Encrypted resident data</strong><br>Contact details are encrypted at rest, with keys wrapped by Google Cloud KMS, AWS KMS, Azure Key Vault or a local key.</td>
    <td valign="top"><strong>Records and audit</strong><br>Retention set by the clerk, legal holds, recoverable deletions, and tamper-evident, hash-chained audit logs with an integrity check.</td>
    <td valign="top"><strong>Signed, approved upgrades</strong><br>Signed images pinned by digest, upgraded from the console with a second admin's approval, after a verified backup.</td>
  </tr>
  <tr>
    <td valign="top"><strong>Backups and health</strong><br>Daily encrypted backups to S3-compatible storage, a 15-minute health scan, and email alerts to admins.</td>
    <td valign="top"><strong>Research Lab</strong><br>An optional module with aggregate analytics and CSV and GeoJSON exports that leave out free text and contact details.</td>
    <td valign="top"><strong>One front door for a county</strong><br>An optional <a href="hub/README.md">hub</a>: residents give a place and a problem, and the report is filed with the town that covers it.</td>
  </tr>
</table>

## Screenshots

From the public pages of the [generic demo](https://demo.pinpoint311.org). Street
addresses in the tracker are blurred.

<table>
  <tr>
    <td width="50%"><img src="docs/images/resident-home.png" alt="Resident portal home page: a 'How can we help?' heading, a service search box, and a grid of eight category cards such as Pothole, Street Light, and Trash / Litter, under a non-emergency banner that says to call 911 for emergencies."></td>
    <td width="50%"><img src="docs/images/report-form.png" alt="Report form for the Pothole category: a description box, an address search field, and a satellite map with the township boundary outlined where the resident drops a pin."></td>
  </tr>
  <tr>
    <td align="center"><em>Residents start by choosing a category.</em></td>
    <td align="center"><em>The report form: describe, locate, attach photos.</em></td>
  </tr>
  <tr>
    <td><img src="docs/images/public-map.png" alt="Community Requests Map: a satellite map of the township with clustered request markers, beside a filter panel listing 69 plotted requests and checkboxes for Open, In Progress, and Closed."></td>
    <td><img src="docs/images/request-tracker.png" alt="Track Requests page: a search box, status filter buttons, counts of 62 open, 6 in progress, and 4 resolved requests, and request cards showing category, request ID, status badge, description, and date, with addresses blurred."></td>
  </tr>
  <tr>
    <td align="center"><em>The public map, with personal details removed.</em></td>
    <td align="center"><em>Anyone can follow the status of community reports.</em></td>
  </tr>
</table>

<details>
<summary>Mobile view</summary>

<p align="center"><img src="docs/images/resident-home-mobile.png" width="300" alt="Resident portal home page on a phone-width screen: the non-emergency banner, a language selector, the 'How can we help?' heading, a service search box, and category cards stacked in one column."></p>

</details>

## Who it's for

Each person sees the part of Pinpoint that fits their job.

### Residents

*Say what is wrong and where, then get on with your day.*

- Report without an account. Choose a category, drop a pin or type an address, describe the problem, and add up to three photos.
- Follow the report through a private tracking link, with email or text updates if you leave contact details.
- If the problem belongs to another agency, such as a state road, you are shown who to contact instead of a form.
- Use it in more than 100 languages with translation turned on, on a phone, or with a screen reader.
- Browse what others have reported on the public map and list. Personal details are removed.
- Faces and license plates in your photos are blurred before the photo is stored.

### Town staff

*Your work first, your departments next.*

- Open the queue on **Assigned to Me**, **My Departments**, or, for admins, **All Departments**, as a list, a map, or a detail view, with search, filters and sort.
- Work a report: status, assignment, a public reply to the resident, or an internal note.
- **@-tag** a colleague or a department in an internal note. They are notified and can open the report even if it belongs to another department.
- Log a phone, email or walk-in report with **Log a request**. It goes through the same routing and notifications as a resident report.
- Read the triage panel: nearby similar reports, schools, hospitals and other critical sites, weather, asset history, the parcel or zone, and, when AI is on, a suggested priority and which model wrote it.
- Print a work order with the map, a QR code, the conversation, and **History at this location**.
- Review photos held back by screening, and see a "Possibly AI-generated" or "Possibly AI-altered" note when a photo carries an AI label.
- Choose which emails and texts you get, and receive a weekly digest of open requests.

### Department heads and administrators

*Set it up once, in the browser, and change it when the town changes.*

- Branding, legal pages, users, roles and departments in the Admin Console.
- Categories with routing (handled by a department, sent to an outside agency, or routed by who maintains the road at the pin), custom questions, icons, a location rule (required, optional or not collected), and public visibility.
- An optional response-time target (SLA hours) per category, with SLA performance and backlog age on the dashboard.
- Redirect statistics: who residents were sent to, for which roads, and whether they followed through.
- Setup and Integration: secret store, staff sign-in, AI, translation, email, text messaging, maps, backups, crash reporting, Open311 keys and town-system connections.
- A health page and email alerts when a provider or connection stops working.

### Clerks and records officers

*Records you can stand behind.*

- Retention in days, set by the clerk, with anonymize-or-delete at expiry. If none is set, nothing is purged.
- Legal holds on individual reports, and recoverable deletions.
- Two hash-chained audit logs (one per report, one for sign-ins and admin actions) with an integrity check in the console.
- Editable Privacy Policy, Terms of Service and Accessibility Statement.
- Public archival: reports can age off the public map and list while staying on file.
- Research exports that leave out free text and contact details.

### Town IT and security

*A small stack you control, upgraded only when you say so.*

- A Docker Compose stack with one public listener (Caddy). Every other port is bound to loopback.
- Staff sign-in through your identity provider: Auth0, Microsoft Entra ID, Okta or generic OIDC. Signing out revokes every session the account holds.
- Resident PII is encrypted under Google Cloud KMS, AWS KMS, Azure Key Vault or a local key. Credentials live in the secret store you choose.
- Signed images pinned by digest, upgraded by a host updater outside the stack, with a second admin's approval and a verified backup first.
- Daily encrypted backups to S3-compatible storage. Each upgrade first takes a backup and restores it to a scratch database to check it. Crash reporting through Sentry if you turn it on.
- Every cloud service is optional and can stay off.

### Researchers and analysts

*Patterns, without people.*

- An optional Research Lab for users with the `researcher` role: request volume, response times, geographic patterns and a spatial-bias check.
- CSV and GeoJSON exports with a data dictionary and code snippets. Free text and contact details are left out, coordinates are snapped to a grid, and every access is logged.
- Research packs (Social Equity, Environmental Context, Bureaucratic Friction, AI/ML, Sentiment and Trust, Moderation) that an admin turns on one at a time. A pack that is off is not computed.
- A Data Assistant chat on the town's AI provider.

### Counties and regions

*One place for residents to start. Each town keeps its own system.*

- The [hub](hub/README.md) is an optional front door for a county or region. A resident gives a pin or address, sees which town covers the spot, picks a problem, and the report is filed in that town's own Pinpoint through its Open311 API. Residents never pick the agency.
- Each town keeps its own instance, database, categories and staff. The hub stores only a request-number index and no report contents or personal data.
- A merged public tracker shows the reports of every town that has turned on partner sharing.
- Routing follows the pin and the category: the town's own rules first, then road data. A road another agency owns shows that agency's contacts. A town that does not take part shows its contacts.
- Places, towns, roads and contacts come from a config file. The hub has no staff side.

### Developers and integrators

*Standard interfaces, readable code.*

- Open311 GeoReport v2 (JSON and XML), with submission keys the town issues and separate read access for partners ([API](docs/API.md)).
- Connectors for Accela, Esri ArcGIS, Tyler, Open311 and generic REST, with field mapping, retries and a backlog ([Integrations](docs/INTEGRATIONS.md)).
- FastAPI, React and PostgreSQL with PostGIS. pytest, Vitest and axe-core suites ([Development](docs/DEVELOPMENT.md)).

### Anyone evaluating

*See it, read it, run it.*

- Open the public [demo](https://demo.pinpoint311.org), or run it locally with Docker Compose ([Try it](#try-it)).
- MIT-licensed. Costs, the security model, the privacy assessment and third-party licenses are written down ([COST](COST.md), [SECURITY_MODEL](docs/SECURITY_MODEL.md), [PRIVACY_ASSESSMENT](docs/PRIVACY_ASSESSMENT.md), [THIRD-PARTY-NOTICES](THIRD-PARTY-NOTICES.md)).
- Report vulnerabilities privately ([below](#reporting-security-vulnerabilities)).

## Features

<details open>
<summary><strong>Reporting</strong></summary>

- No-account reports: category, pin or address, description, up to three photos.
- Per-category location rule (required, optional or not collected), enforced on every intake path.
- Custom questions per category, published as Open311 service attributes.
- Road-based routing: a report on a road another agency maintains shows that agency's contacts instead of a form, checked on the server too.
- Private tracking links with the report, photos, replies and history. Status updates by email or text.
- Public map and list with personal details removed. Unlisted reports (optional module), hidden categories and archived reports stay off them but open from their link.
- A one-time non-emergency notice and a persistent "call 911" banner, each acknowledgment recorded.
- More than 100 languages with translation turned on, under a daily and monthly budget. Over budget, residents see the original text.
- Editable privacy policy, terms and accessibility statement.
- An optional one-question ease-of-use survey (Platform Feedback module).

</details>

<details>
<summary><strong>Photos and content moderation</strong></summary>

- Explicit text and images are refused. Milder language is flagged for staff. A local profanity check runs first, then a cloud moderator (Google, Azure or AWS) when one is set up.
- Faces and license plates are blurred, and EXIF and GPS data stripped, before a photo is stored. No unblurred original is kept.
- Plates come from a YOLOv9 model that runs inside the backend (ONNX). Faces come from Google Cloud Vision, AWS Rekognition or Azure AI, with an on-server YuNet fallback.
- A photo that cannot be checked or blurred is withheld for staff review, never published.
- When an upload carries an AI label from the tool that made it (Content Credentials or IPTC metadata), staff see "Possibly AI-generated" or "Possibly AI-altered". It never blocks a report, and a photo without a label proves nothing.
- Model files are downloaded by each town. An optional GPU sidecar ([redactor](redactor/README.md), experimental) can run Meta's EgoBlur instead.

> [!NOTE]
> Face and plate detection is a mitigation, not a guarantee.

</details>

<details>
<summary><strong>Staff dashboard</strong></summary>

- Assigned to Me, My Departments (each department listed for staff in more than one), and All Departments for admins. List, map and detail views.
- Status (open, in progress, closed as resolved, no action needed or referred), assignment, and a completion photo.
- Public replies, which are emailed to the resident, and internal notes, with @-tags for people and departments.
- Priority from 1 to 10. With AI on, its suggestion applies until staff set one. Every change is audited.
- Triage panel: nearby similar reports, critical sites nearby, current weather, asset history, and the parcel or zone.
- Manual intake for phone, email and walk-in reports.
- Printable work orders: map, QR code, location context, the conversation by kind, history at the location, and the analyzing model.
- Held-photo review queue, optional resident-history lookups (every lookup audited), and an Analytics Advisor chat over aggregated data.
- SLA performance, backlog age, redirect statistics and a weekly digest email.
- Per-person notification settings for email and text.

</details>

<details>
<summary><strong>Triage context and optional AI</strong></summary>

- Critical sites (hospitals, schools, fire stations and similar) come from a local copy of public OpenStreetMap data, refreshed weekly, plus the town's own map layers. The per-report check is a local distance query, so no report location is sent out for it. `OVERPASS_URLS` sets the fallback servers.
- Weather comes from the free Open-Meteo service. The report's coordinates are sent in that request.
- AI runs on the town's provider: Google Vertex AI, Azure OpenAI or AWS Bedrock.
- It suggests a priority, a plain-language summary and safety flags. It never routes, assigns or closes a report.
- Each report records which provider and model analyzed it, shown on the request, in its history and on the work order.

</details>

<details>
<summary><strong>Maps, GIS and ArcGIS</strong></summary>

- Google Maps, Esri ArcGIS, Azure Maps or Apple MapKit, with the municipal boundary. Address search uses the same provider.
- Point layers (hydrants, streetlights, storm drains) from GeoJSON that residents and staff can pick on the map.
- Polygon layers up to 200,000 features (parcels, zones), stored in PostGIS. A report records the parcel or zone it falls in, as it was when it came in.
- Import a layer from an ArcGIS link (a FeatureServer layer, an ArcGIS Online item or a Hub page), with optional daily or weekly sync. A sync that fails the guardrails is held for review and shows on the health panel.
- Admins choose which layer fields staff see. Owner names and addresses in a file are used for matching only.
- Road data from state or Census sources decides which agency maintains the road at a pin. Refreshed monthly, with alerts only when something needs a decision.
- The Esri ArcGIS connector also writes reports, with photo attachments, to a hosted feature layer (see Integrations).

</details>

<details>
<summary><strong>Admin Console</strong></summary>

- Branding and setup: secret store, staff sign-in, AI, translation and its budget, email (SMTP, Amazon SES or Azure Communication Services), text messaging (Twilio, Amazon SNS, Azure Communication Services or a generic gateway), PII encryption, photo redaction, maps, backups, crash reporting, Open311 keys and partner sharing, town-system connections.
- Organization: users and roles (admin, staff, researcher), staff invitations, departments, categories and routing.
- System and compliance: feature modules, map layers, public archival, health checks and alert muting, retention, legal holds, deletions, backups, and the audit log.
- Version Control: the running release, verified releases, and upgrade, rollback and restart requests with live progress.
- Per-category response-time target (SLA hours).

</details>

<details>
<summary><strong>Accessibility</strong></summary>

- Built toward WCAG 2.1 Level AA: a skip link, keyboard navigation, labeled controls, and a contrast target.
- Component tests with axe-core checks and keyboard tests run in CI, with a separate accessibility workflow.
- A public Accessibility Statement page the town can edit.
- A phone-width layout and a language selector on the resident portal.
- Independent screen-reader testing and a third-party audit are not done ([COMPLIANCE.md](COMPLIANCE.md#4-accessibility)).

</details>

<details>
<summary><strong>Records, audit and security</strong></summary>

- Retention set by the clerk. Anonymize or delete at expiry. Legal holds. Recoverable deletions.
- Hash-chained audit logs for every report change and for sign-ins, admin actions and writes, anchored nightly, with an integrity check in the console.
- Resident PII encrypted with AES-256-GCM; data keys wrapped by Google Cloud KMS, AWS KMS, Azure Key Vault or a local key.
- Secrets in the encrypted database, Google Secret Manager, AWS Secrets Manager or Azure Key Vault.
- Staff sign-in through Auth0, Microsoft Entra ID, Okta or generic OIDC. Signing out revokes every session.
- Rate limits, a 13 MB request limit, security headers and a content security policy at Caddy and in the backend.
- Crash reporting through Sentry, optional.

</details>

<details>
<summary><strong>Open311 and town-system integrations</strong></summary>

- Open311 GeoReport v2 reads without a key. Submissions use a town-issued, revocable key. A key can also be allowed to read the shared list when the town turns partner sharing on.
- Connectors for Accela, Esri ArcGIS, Tyler, Open311 (including a SeeClickFix Open311 endpoint) and generic REST push new reports, status changes and public comments, and pull updates back every 15 minutes. Failed syncs are retried every 10 minutes. Asset sync, health probes and alerts for connector problems.

</details>

<details>
<summary><strong>Upgrades, backups and operations</strong></summary>

- Signed images pinned by digest in `release.lock`. A host updater (outside the stack, no listening port) verifies the signature, takes a verified backup, migrates, recreates and health-checks, then commits or rolls back.
- A second admin approves upgrades and rollbacks by default. Restarts need one admin.
- Daily GPG-encrypted backups to S3-compatible storage, and a 15-minute health scan that emails admins.
- Uptime sampling, proactive health checks, and a client-error panel.

</details>

<details>
<summary><strong>Research Lab (optional module)</strong></summary>

- Aggregate analytics, a spatial-bias check, CSV and GeoJSON exports with a data dictionary, and a Data Assistant chat.
- Exports omit free text and contact details, snap coordinates to a grid, and log every access.
- Six packs an admin switches on one by one. A pack that is off is not computed.
- Census-tract context from the CDC Social Vulnerability Index and Census income data.

</details>

<details>
<summary><strong>County front door ([hub](hub/README.md))</strong></summary>

- The normal resident portal in a location-first mode: place, covering town, problem, form, confirmation.
- Files each report in the covering town's own Pinpoint through its Open311 API. Residents never pick the agency.
- Merged public tracker from every town with partner sharing on. Details, comments and history are relayed to the town that owns the request.
- Routes by the pin and category: the town's own rules first, then road data, with agency contacts for roads other agencies own and for towns that do not take part.
- Stores only a request-number index. No staff side.

</details>

More detail on each feature is in [docs/FEATURES.md](docs/FEATURES.md). Deployment values live in
`.env`; everything else is set in the Admin Console, and every optional service can
stay off ([docs/CONFIGURATION.md](docs/CONFIGURATION.md)).

## Try it

On a Linux host with Docker Engine and the Compose plugin:

```bash
git clone https://github.com/Pinpoint-311/Pinpoint-311.git
cd Pinpoint-311
cp .env.example .env    # then set DB_PASSWORD, SECRET_KEY, and INITIAL_ADMIN_PASSWORD
scripts/build-release.sh --latest   # or use the published images, see Quick start
docker compose up -d
docker compose logs -f backend
```

Then open `https://<your DOMAIN>` (or `https://localhost`) and choose
**Staff Login > Enter Admin Console**. Read the [Quick start](#quick-start)
before going live.

## How it works

**System architecture.** Caddy is the only public listener; the host updater runs outside the stack and reaches the backend on loopback.

<details>
<summary>System architecture</summary>

```mermaid
flowchart LR
    updater["Host updater<br/>systemd, outside the stack"]
    subgraph stack["Docker Compose stack"]
        caddy["caddy<br/>TLS, headers, CSP<br/>only public listener, 80 and 443"]
        frontend["frontend<br/>nginx serving the React app"]
        subgraph be["backend"]
            api["FastAPI: REST API, Open311,<br/>migrations on start"]
            onnx["On-server ONNX models<br/>YOLOv9 plates, YuNet faces"]
        end
        worker["worker<br/>Celery worker and beat"]
        redis[("redis<br/>queue and caches")]
        db[("db<br/>PostgreSQL 15 and PostGIS")]
    end
    users(["Residents, staff, Open311 clients"]) --> caddy
    caddy -->|"/api/*"| api
    caddy -->|"everything else"| frontend
    api --- onnx
    api --> db
    api -->|"enqueue"| redis --> worker --> db
    updater -->|"loopback port, token"| api
    updater -->|"pull by digest, recreate"| stack
    api -.-> idp["Identity: Auth0, Entra ID, Okta, OIDC"] & kms["Secret store and KMS"] & vision["Cloud face detection"] & maps["Maps and geocoding"] & tr["Translation"]
    worker -.-> ai["AI: Vertex, Azure OpenAI, Bedrock"] & msg["Email and SMS"] & towns["Town systems"] & tr
```

</details>

**Request lifecycle.** The resident portal and an Open311 `POST` with an API key share one intake path (`backend/app/api/open311.py`).

<details>
<summary>Request lifecycle</summary>

```mermaid
flowchart TD
    portal["Resident portal"] & o311["Open311 POST with api_key"] --> code
    code{"Active service code?"} -->|"no"| refused["Refused with a reason to fix"]
    code --> loc{"Category location rule:<br/>required, optional or hidden"}
    loc -->|"required and missing"| refused
    loc --> text{"Text moderation"}
    text -->|"explicit"| refused
    text --> photo["Photo screening and redaction<br/>cloud faces, YOLO plates, YuNet fallback"]
    photo -->|"explicit image"| refused
    photo -.->|"cannot be checked"| held["Photo withheld for staff review"]
    photo --> road{"Third-party road at the pin?"}
    road -->|"yes"| redirect["Redirected to the responsible agency"]
    road --> route["Route to a department"]
    route --> save["Saved with a parcel and zone snapshot"]
    save --> audit["Mild language flagged,<br/>entry in the hash-chained audit log"]
    audit --> triage["AI triage, if enabled"]
    triage -->|"when triage finishes"| push["Push to connected town systems"]
    audit -.->|"90 s safety net"| push
    audit --> confirm["Confirmation email or SMS,<br/>translated within the budget"]
    audit --> staff["Department notified,<br/>staff assign and set in progress"]
    staff --> closed["Closed: resolved, no action, or referred"]
    closed --> notify["Status email or SMS to the resident,<br/>mirrored to town systems"]
    save --> listed{"Unlisted, hidden category or archived?"}
    listed -->|"no"| public["Public map and Open311 GET"]
    listed -->|"yes"| private["Tracking link and staff only"]
```

</details>

**Photo privacy.** Faces and plates are blurred on the full-size photo before it is stored, and the pipeline fails closed ([details](docs/PHOTO_REDACTION_MODELS.md)).

<details>
<summary>Photo privacy pipeline</summary>

```mermaid
flowchart TD
    src["Photo, up to three per report"] --> cloud["Cloud provider: explicit-image check and faces<br/>Google Vision, Rekognition or Azure AI"]
    src --> plate["YOLOv9-s plate model<br/>ONNX, inside the backend"]
    cloud -->|"explicit"| refused["Report refused"]
    cloud -->|"provider down, failing or not configured"| yunet["YuNet face model on the server"]
    cloud --> blur["Blur faces and plates, strip EXIF and GPS"]
    yunet --> blur
    plate --> blur
    yunet -->|"off or failed"| held["Withheld for staff review"]
    plate -->|"model missing, error or timeout"| held
    blur -->|"blur failed"| held
    blur --> stored["Stored, no unblurred original kept"]
    held --> review["Staff release or discard, audited"]
```

</details>

**Town-system sync.** Pushes and pulls run in the worker; a failed sync goes to a backlog and is retried ([details](docs/INTEGRATIONS.md)).

<details>
<summary>Town-system sync</summary>

```mermaid
flowchart LR
    subgraph pp["Pinpoint 311"]
        create["New report"]
        status["Status change"]
        comment["Public comment"]
        prio["Priority change"]
        backlog[("Failed syncs backlog")]
    end
    town["Town system<br/>Accela, ArcGIS, Tyler, Open311, REST"]
    create -->|"push after triage"| town
    status & comment -->|"push"| town
    prio -->|"push, where supported"| town
    town -->|"pull every 15 min: status,<br/>comments, work-order fields"| pp
    town -->|"inbound webhook"| pp
    create & status & comment & prio -.->|"on failure"| backlog
    backlog -.->|"retry every 10 min"| town
```

</details>

**Secure upgrades.** Admins request and approve in the console; only the host updater touches Docker ([details](docs/OPERATIONS.md#upgrades)).

<details>
<summary>Secure upgrades</summary>

```mermaid
flowchart TD
    req["Admin requests a signed, schema-compatible release"] --> two{"Two-person approval on?"}
    two -->|"yes"| second["A second admin approves"]
    two -->|"no"| claim
    second --> claim["Host updater claims it on its next poll"]
    claim --> pre{"Preflight: cosign signature,<br/>schema window, disk"}
    pre -->|"fails"| stop["Refused, nothing changed"]
    pre --> backup{"Verified backup:<br/>restored to scratch and compared"}
    backup -->|"fails"| stop
    backup --> pull["Pull both images by digest"]
    pull --> migrate{"Migrate in a one-off container"}
    migrate -->|"destructive"| hold["On hold for approval,<br/>old version serving"]
    migrate --> recreate["Recreate backend, worker, frontend"]
    recreate --> health{"Health check"}
    health -->|"healthy"| commit["Commit release.lock"]
    health -->|"unhealthy"| rollback["Roll back to previous digests"]
    claim -.- live["Each step reports live to the console.<br/>Heartbeats renew the lease, and silence fails the run."]
```

</details>

## Quick start

You need a Linux host with Docker and the Compose plugin (2 vCPUs, 4 GB RAM) and,
for HTTPS, a DNS name pointing at it with ports 80 and 443 open.

1. **Create `.env`** from `.env.example`: set `DB_PASSWORD`, `SECRET_KEY` (`openssl rand -hex 32`), `INITIAL_ADMIN_PASSWORD`, `DOMAIN`, and `TENANT_CADDY_PATH` ([all variables](docs/CONFIGURATION.md)).
2. **Edit the `Caddyfile`**: delete every site block after `{$DOMAIN:localhost}` except the `import /etc/caddy/tenants/*.caddy` line, and remove `import noindex` if the portal should be indexed by search engines.
3. **Start the stack** with `scripts/build-release.sh --latest && docker compose up -d`, or the published images (`-f docker-compose.yml -f docker-compose.prod.yml pull`, then `up -d`). In production, pin a signed release in `release.lock` ([docs/RELEASES.md](docs/RELEASES.md)).
4. **Sign in** with **Enter Admin Console** and `INITIAL_ADMIN_PASSWORD`. This bootstrap login stops working once an identity provider is saved.
5. **Finish setup** under **Admin Console > Setup & Integration**: secret store (encrypted database, Google Secret Manager, AWS Secrets Manager or Azure Key Vault), staff sign-in (Auth0, Microsoft Entra ID, Okta or generic OIDC), map provider and boundary, optional services, then users, departments and categories.

> [!IMPORTANT]
> `SECRET_KEY` signs staff sessions and derives the local encryption key. Keep a
> copy somewhere other than the server, and do not change it after launch.

## Security model

Caddy is the only public listener, and every other port is bound to `127.0.0.1`.
Staff sign in through your identity provider, and signing out revokes every
session the account holds. Resident PII is envelope-encrypted under a cloud KMS
or a local key. Audit logs are hash-chained, anchored nightly and verifiable
from the console. Images are signed in CI and pinned by digest. Details and a
diagram: [docs/SECURITY_MODEL.md](docs/SECURITY_MODEL.md).

> [!WARNING]
> Redis has no password and must stay on loopback. Docker's iptables rules
> bypass host firewalls such as `ufw`, so never publish its port.

> [!WARNING]
> Never mount the Docker socket into the backend. It is equivalent to root on the host.

> [!CAUTION]
> If the cloud KMS key that wraps resident PII is destroyed, that data cannot be
> recovered from any backup. See [docs/DISASTER_RECOVERY.md](docs/DISASTER_RECOVERY.md).

## Operations

**Upgrades.** Nothing updates itself, and the old in-app git-based version
switcher is gone. With the [host updater](updater/README.md) installed, an admin
requests an upgrade in **Version Control** and a second admin approves it. By
hand: Take a backup first, pin the release in `release.lock`, then run
`docker compose --env-file .env --env-file release.lock pull` and `up -d`. To
track the newest images instead, use `docker compose pull` with
`docker-compose.prod.yml`.

**Backups and health.** Daily GPG-encrypted backups go to S3-compatible storage
(keep the passphrase off the server; back up `uploads_data` separately), and a
15-minute health scan emails admins. More: [docs/OPERATIONS.md](docs/OPERATIONS.md).

## Integrations, development and accessibility

- **Town systems**: Accela, Esri ArcGIS, Tyler, generic Open311 and generic REST ([docs/INTEGRATIONS.md](docs/INTEGRATIONS.md)).
- **County front door**: an optional [hub](hub/README.md) that files reports in each town's own instance.
- **API**: Open311 GeoReport v2 plus the staff API ([docs/API.md](docs/API.md)).
- **Development**: `docker-compose.dev.yml` runs from source with reload; pytest, Vitest and axe suites ([docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)).
- **Centralized hosting** (optional): a state, county or agency can run one instance per town with [Pinpoint-311/centralizedhosting](https://github.com/Pinpoint-311/centralizedhosting). Each town keeps its own database, key and secrets; this repository only carries the hooks, behind `MANAGED_MODE` (off by default). See [docs/VISION.md](docs/VISION.md).
- **Accessibility**: built toward WCAG 2.1 Level AA, with keyboard-navigation tests and an axe-core audit in CI. This is a design target, not an independent audit ([COMPLIANCE.md](COMPLIANCE.md#4-accessibility)).

## Reporting security vulnerabilities

> [!IMPORTANT]
> Do not open a public issue for a security vulnerability.

Use **Report a vulnerability** on the [Security tab](https://github.com/Pinpoint-311/Pinpoint-311/security).
We aim to acknowledge reports within 48 hours.

## Documentation

| Document | Contents |
| --- | --- |
| [FEATURES](docs/FEATURES.md), [CONFIGURATION](docs/CONFIGURATION.md) | What everything does, and how to set it |
| [OPERATIONS](docs/OPERATIONS.md), [RELEASES](docs/RELEASES.md), [updater](updater/README.md) | Upgrades, signed releases, the host updater, backups, health |
| [SECURITY_MODEL](docs/SECURITY_MODEL.md), [SECURITY_PLAN](docs/SECURITY_PLAN.md), [PRIVACY_ASSESSMENT](docs/PRIVACY_ASSESSMENT.md), [COMPLIANCE](COMPLIANCE.md) | Security and privacy |
| [PHOTO_REDACTION_MODELS](docs/PHOTO_REDACTION_MODELS.md) | Plate and face models, install, licenses |
| [API](docs/API.md), [INTEGRATIONS](docs/INTEGRATIONS.md), [DEVELOPMENT](docs/DEVELOPMENT.md) | For integrators and contributors |
| [DISASTER_RECOVERY](docs/DISASTER_RECOVERY.md), [SENTRY_SETUP](docs/SENTRY_SETUP.md) | Restore, key loss, crash reporting |
| [COST](COST.md), [deploy/templates](deploy/templates/README.md), [THIRD-PARTY-NOTICES](THIRD-PARTY-NOTICES.md) | Costs, cloud templates, licenses |

## Sustainability and continuity

A town keeps control of its deployment. The full source is MIT-licensed, so it
can be run, modified or forked independently; the data stays in the town's own
PostgreSQL database; updates are applied only when the operator chooses; and a
standalone instance never needs the centralized-hosting control plane.

## License and fiscal sponsorship

Pinpoint 311 is licensed under the [MIT License](LICENSE).

Pinpoint 311 is fiscally sponsored by
[The Hack Foundation](https://hackclub.com/fiscal-sponsorship/) (d.b.a. Hack
Club), a 501(c)(3) public charity (EIN: 81-2908499). Donations made through
[Hack Club Bank](https://hcb.hackclub.com/pinpoint-311) are tax-deductible to the
extent permitted by law.

Pinpoint 311 is also organized as Pinpoint 311 LLC.
