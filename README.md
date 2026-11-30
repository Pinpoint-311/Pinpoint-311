<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://www.pinpoint311.org/pinpoint311_logo_dark_transparent.png">
  <source media="(prefers-color-scheme: light)" srcset="https://www.pinpoint311.org/pinpoint311_logo_light.png">
  <img alt="Pinpoint 311" src="https://www.pinpoint311.org/pinpoint311_logo_light.png" height="64">
</picture>

<p align="center"><strong>Open-source, self-hosted 311 for small and mid-size towns.</strong></p>

<p align="center">
  <a href="https://pinpoint311.org"><img src="https://img.shields.io/badge/Website-pinpoint311.org-4f46e5.svg" alt="Website"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT"></a>
  <a href="https://hcb.hackclub.com/pinpoint-311"><img src="https://img.shields.io/badge/Fiscal%20Sponsor-Hack%20Club-ec3750.svg" alt="Fiscally Sponsored by Hack Club"></a>
  <a href="https://github.com/Pinpoint-311/Pinpoint-311/actions/workflows/ci.yml"><img src="https://github.com/Pinpoint-311/Pinpoint-311/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/Pinpoint-311/Pinpoint-311/actions/workflows/accessibility.yml"><img src="https://github.com/Pinpoint-311/Pinpoint-311/actions/workflows/accessibility.yml/badge.svg" alt="Accessibility audit"></a>
  <a href="https://github.com/Pinpoint-311/Pinpoint-311/actions/workflows/codeql.yml"><img src="https://github.com/Pinpoint-311/Pinpoint-311/actions/workflows/codeql.yml/badge.svg" alt="CodeQL"></a>
</p>

<p align="center">
  <a href="https://demo.pinpoint311.org">Live demo</a> &middot;
  <a href="#summary--at-a-glance">Summary &amp; At a glance</a> &middot;
  <a href="#features-by-experience--user">Features by Experience &amp; User</a> &middot;
  <a href="#master-list-of-all-features">Master Feature List</a> &middot;
  <a href="#try-it">Try it</a> &middot;
  <a href="#how-it-works">How it works</a> &middot;
  <a href="#documentation">Docs</a>
</p>

</div>

---

## Summary & At a Glance

**Pinpoint 311** is an open-source, self-hosted 311 service-request platform for small and mid-size municipalities. Residents report non-emergency problems (a pothole, a broken streetlight, a missed pickup) without creating an account. Staff triage, route, and close requests from a unified dashboard, and administrators configure categories, GIS layers, routing rules, and pluggable cloud providers directly in the browser.

The town runs Pinpoint 311 on its own server and owns the PostgreSQL + PostGIS database. It is **MIT-licensed**, has **no per-seat fees**, and keeps working when any optional cloud service is turned off. Pinpoint 311 is software only—the town, or its IT, runs the servers.

<table>
  <tr>
    <td width="33%" valign="top"><strong>No-account reporting</strong><br>Pick a category, drop a pin or enter an address, answer any category questions, add up to three photos, and follow the report through a private tracking link.</td>
    <td width="33%" valign="top"><strong>One staff queue</strong><br>List, map, and detail views scoped to <em>Assigned to Me</em>, <em>My Departments</em>, and <em>All Departments</em> for admins, plus manual intake for phone, email, and walk-in reports.</td>
    <td width="33%" valign="top"><strong>Configured in the browser</strong><br>Branding, legal pages, users, departments, categories, road and department routing, map layers, and every pluggable provider credential.</td>
  </tr>
  <tr>
    <td valign="top"><strong>Photo privacy &amp; fail-closed screening</strong><br>Faces and license plates are blurred, and EXIF and GPS data stripped, before a photo is stored. Plates are found by a YOLOv9 ONNX model on your server; faces use Google Vision, AWS Rekognition, or Azure AI with an on-server YuNet fallback.</td>
    <td valign="top"><strong>Content moderation &amp; AI provenance</strong><br>Explicit text and images are refused; milder language is flagged for staff. Any photo that cannot be checked is withheld for staff review. Content Credentials / IPTC AI labels surface <em>"Possibly AI-generated/altered"</em> to staff.</td>
    <td valign="top"><strong>Pluggable AI, never in charge</strong><br>Runs on Google Vertex AI, Azure OpenAI, or AWS Bedrock. Suggests a 1–10 priority, a plain-language summary, and safety flags, and records which provider and model wrote them. It never routes, assigns, or closes a report.</td>
  </tr>
  <tr>
    <td valign="top"><strong>Pluggable maps &amp; GIS layers</strong><br>Google Maps, Esri ArcGIS, Azure Maps, or Apple MapKit. Point asset layers, PostGIS parcel and zone polygon layers (up to 200,000 features), and layers imported from an ArcGIS link with scheduled sync.</td>
    <td valign="top"><strong>Rich triage context</strong><br>Nearby similar reports, proximity to schools, hospitals, and critical sites (queried locally from weekly-refreshed OpenStreetMap data), live weather, asset history, and parcel/zone snapshots on every report.</td>
    <td valign="top"><strong>Road-based jurisdiction routing</strong><br>State and Census road data identifies which agency maintains the road at a pin. A report on a state or county road shows that agency's contact details instead of a form, enforced on the server too.</td>
  </tr>
  <tr>
    <td valign="top"><strong>Printable work orders, notes &amp; SLA</strong><br>Printable work orders with map, QR code, parcel context, conversation by kind, and location history. Public replies, internal notes with <code>@</code>-tags, and per-category response-time targets (SLA hours).</td>
    <td valign="top"><strong>Public map &amp; private tracker</strong><br>Community map and list with personal details removed, plus private tracking links for each report. Optional unlisted reports, hidden categories, and automatic public archival.</td>
    <td valign="top"><strong>100+ languages with budget controls</strong><br>Interface, categories, and resident text translated via your configured provider under a daily and monthly translation budget. Over budget, residents see the original text rather than an error.</td>
  </tr>
  <tr>
    <td valign="top"><strong>Two-way town-system connectors</strong><br>Accela, Esri ArcGIS, Tyler, any Open311 endpoint (including SeeClickFix), or generic REST, with field mapping, 15-minute pulls, inbound webhooks, and a 10-minute retry backlog.</td>
    <td valign="top"><strong>Open311 GeoReport v2 API</strong><br>Full JSON and XML support under <code>/api/open311/v2</code>, with hashed, revocable submission keys issued by the town and optional partner sharing.</td>
    <td valign="top"><strong>Enterprise sign-in, KMS &amp; secret stores</strong><br>Auth0, Microsoft Entra ID, Okta, or generic OIDC. Secrets in the encrypted DB, Google Secret Manager, AWS Secrets Manager, or Azure Key Vault. Resident PII encrypted with AES-256-GCM under Cloud KMS or a local key.</td>
  </tr>
  <tr>
    <td valign="top"><strong>Signed upgrades, backups &amp; health</strong><br>Signed container images pinned by digest in <code>release.lock</code>, two-admin approval, verified scratch-restored backups before upgrade, daily GPG-encrypted S3 backups, and 15-minute health scans.</td>
    <td valign="top"><strong>Research Lab (optional module)</strong><br>Aggregate analytics, spatial-bias checks, CDC SVI &amp; Census context, six toggleable research packs, Data Assistant chat, and grid-snapped CSV/GeoJSON exports with zero PII or free text.</td>
    <td valign="top"><strong>Records, retention &amp; hash-chained audits</strong><br>Clerk-configured retention in days (anonymize or delete at expiry), legal holds, recoverable deletions, and two nightly-anchored hash-chained audit logs verifiable in the console.</td>
  </tr>
</table>

---

## Features by Experience & User

Each person sees the part of Pinpoint 311 built for their role. All screenshots below are from the generic demo with personal details removed.

---

### 1. Residents

*Say what is wrong and where, then get on with your day.*

| Resident Portal Home | Report Intake & Boundary Map | Public Map & Request Tracker |
| :---: | :---: | :---: |
| <img src="https://www.pinpoint311.org/product/resident-home.webp" alt="Resident portal home page showing category cards and non-emergency banner" width="320"> | <img src="https://www.pinpoint311.org/product/report-form.webp" alt="Report form with description, address search, and pin drop map" width="320"> | <img src="https://www.pinpoint311.org/product/res-track.webp" alt="Request tracker and community map with status filters" width="320"> |

- **Report without an account**: Choose a category, drop a pin or type an address (or pick a mapped municipal asset such as a streetlight or hydrant), answer any category-specific questions, describe the problem, and attach up to three photos (picked or dragged onto the form).
- **Private tracking link & notifications**: Follow the report through a private tracking link that shows the report, its photos, staff replies, and status history. Leave an optional email address or phone number to receive status updates by email or text.
- **Automatic road & outside-agency guidance**: If the problem is on a road maintained by another agency (such as a state DOT or county highway department) or in a category handled by an outside authority, Pinpoint shows who to contact instead of submitting a form to the wrong office.
- **Public map & community tracker**: Browse what others have reported on the public map and list with personal details removed. When the **Unlisted Reports** module is enabled, residents can choose to keep their report off the public map while still tracking it privately.
- **Automatic photo privacy**: Faces and license plates in uploaded photos are blurred, and EXIF/GPS metadata is stripped, before the photo is ever stored on disk.
- **100+ languages, mobile & accessibility**: Use the portal in more than 100 languages when translation is enabled, on a phone-width layout, or with keyboard navigation and a screen reader. Includes a one-time non-emergency notice, a persistent *"Call 911 for emergencies"* banner, and an optional one-question ease-of-use survey (**Platform Feedback** module).

---

### 2. Town Staff

*Your work first, your departments next.*

| Road Jurisdiction & Diversion | Spatial Asset & Parcel Context |
| :---: | :---: |
| <img src="https://www.pinpoint311.org/product/staff-route.webp" alt="Automatic road ownership detection and diversion" width="460"> | <img src="https://www.pinpoint311.org/product/staff-asset.webp" alt="Selectable asset layer and parcel context on the staff map" width="460"> |

| Triage Context & Pluggable AI | Printable Work Orders with QR & Location History |
| :---: | :---: |
| <img src="https://www.pinpoint311.org/product/staff-ai.webp" alt="Staff triage panel with AI priority suggestion and reasoning" width="460"> | <img src="https://www.pinpoint311.org/product/staff-workorder.webp" alt="Printable work order with map, QR code, and history at location" width="460"> |

| SLA Performance & Backlog Age | Departmental Operations & Redirect Stats |
| :---: | :---: |
| <img src="https://www.pinpoint311.org/product/staff-sla.webp" alt="SLA response target tracking and backlog age" width="460"> | <img src="https://www.pinpoint311.org/product/staff-stats.webp" alt="Operational statistics and redirect metrics" width="460"> |

- **Focused queue scoping**: Open the queue on **Assigned to Me**, **My Departments** (each department listed separately when you belong to more than one), or—for admins—**All Departments**, with **List**, **Map**, and **Detail** views, search, filters (status, priority, department, category), and sort. Every report always belongs to a department.
- **Work a report end-to-end**: Update status (`open`, `in progress`, or closed as `resolved`, `no action needed`, or `referred` to a third party), assign to a staff member, attach a completion photo, send a **public reply** (emailed to the resident), or write an **internal note**.
- **`@`-tag colleagues or departments**: Typing `@` in an internal note tags a person or a department. They are notified regardless of their general email settings and granted access to open the report even if it belongs to another department (the author is shown who will gain access before sending).
- **Manual intake for phone, email & walk-in reports**: Click **Log a request** to record reports received by phone, email, or in person. It runs through the same location rules, road checks, routing, notifications, triage, and town-system connector pushes as a resident submission, and intake notes become the report's first internal comment.
- **Non-AI & AI Triage Panel**:
  - *Computed deterministically without AI*: Nearby similar reports, proximity to schools, hospitals, fire stations, and other critical sites (queried locally against a weekly-refreshed OpenStreetMap extract and town layers), live weather from Open-Meteo, asset report history, and the containing parcel or zone snapshot.
  - *When pluggable AI is enabled (Google Vertex AI, Azure OpenAI, or AWS Bedrock)*: Adds a suggested `1–10` priority, a plain-language summary, and safety flags, and records the exact provider and model on the report. AI never routes, assigns, or closes a report.
- **Printable work orders**: Print a field-ready work order containing the map (printing waits for tiles to finish loading), a QR code back to the ticket, parcel/location context, the conversation separated by kind (resident submission, public replies, internal notes), **History at this location** (earlier reports nearby with date, ID, description, and distance—excluding AI text), and the analyzing model disclosure.
- **Held-photo review & AI provenance markers**: Release or discard photos withheld by the safety pipeline from the held-photo review queue, and see a *"Possibly AI-generated"* or *"Possibly AI-altered"* note (with the creating tool's name) when an upload carries Content Credentials or IPTC AI metadata.
- **Audited resident history & Analytics Advisor**: When the optional **Resident History** module is on, search a resident's prior reports by full name or email using keyed fingerprints (without decrypting contact fields to search; every lookup is audited). Query aggregated operational trends in plain language with the **Analytics Advisor** chat.

---

### 3. Department Heads & Administrators

*Set it up once, in the browser, and change it when the town changes.*

| Categories, Location Modes & Custom Questions | Department, Third-Party & Road Routing | Browser-Based Setup & Pluggable Integrations |
| :---: | :---: | :---: |
| <img src="https://www.pinpoint311.org/product/admin-categories.webp" alt="Service category configuration and custom questions" width="320"> | <img src="https://www.pinpoint311.org/product/admin-routing.webp" alt="Routing rules by department, outside agency, or road authority" width="320"> | <img src="https://www.pinpoint311.org/product/admin-setup.webp" alt="Setup and integration console for pluggable providers" width="320"> |

- **Branding, organization & roles**: Configure the town name, colors, logo, and editable legal pages (`/privacy`, `/terms`, `/accessibility`), invite staff users, assign roles (`admin`, `staff`, `researcher`), and manage departments and routing emails in the Admin Console.
- **Service categories & routing**:
  - Choose how each category routes: **handled by the municipality** (always linked to an assigned department so no report lands in nobody's list), **third-party only** (shows the outside agency's contact details instead of a form), or **road-based** (routed by which jurisdiction maintains the road at the pin, enforced on the server across every intake path).
  - Set a per-category **location mode** (*Required*, *Optional*, or *Not collected*—which hides the map and discards any coordinates sent), choose from ~110 searchable municipal icons, add **custom questions** (published as Open311 service-definition attributes), and optionally **hide a category from public view**.
- **Notification rules & SLA targets**: Route public replies strictly to the resident and internal notes to the department and assignee, configure per-category response-time targets (**SLA hours**), and track SLA performance, backlog age, weekly digest emails, and **redirect statistics** (which outside agencies residents were sent to, for which roads, and whether they followed through).
- **GIS point layers, 200k-feature PostGIS polygons & ArcGIS sync**:
  - Upload GeoJSON **point layers** (hydrants, streetlights, storm drains) that residents and staff can pick on the map.
  - Upload **polygon layers** (parcels, zoning districts, wards) up to **100 MB and 200,000 features** in 8 MB chunked uploads, validated and indexed in PostGIS, with privacy allowlists determining which fields staff see (owner names/addresses are used for matching only and never copied onto tickets).
  - **Import layers directly from an ArcGIS link** (FeatureServer layer, ArcGIS Online item, or Hub page) with optional daily or weekly sync and health guardrails.
- **Pluggable Setup & Integration wizard**: Configure your choice of secret store, staff OIDC sign-in provider, AI provider, translation provider and budget, email and SMS providers, PII encryption key wrapper, photo redaction detectors, map provider, backups, Sentry crash reporting, Open311 API keys, and two-way town-system connectors—with live readiness checks and email alerts if a connector or provider fails.

---

### 4. Clerks & Records Officers

*Records you can stand behind.*

| Records Retention, Legal Holds & Compliance | Hash-Chained Audit Log & Integrity Check |
| :---: | :---: |
| <img src="https://www.pinpoint311.org/product/admin-compliance.webp" alt="Retention policies, legal holds, and compliance settings" width="460"> | <img src="https://www.pinpoint311.org/product/staff-timeline.webp" alt="Hash-chained audit timeline and change history" width="460"> |

- **Clerk-controlled retention schedules**: Set record retention in days and choose whether expired records are **anonymized** (removing resident contact details while keeping operational counts) or **deleted**. If no retention period is set, nothing is purged.
- **Legal holds & recoverable deletions**: Place a legal hold on individual reports to exempt them from automated retention, and soft-delete reports with a recorded reason that an administrator can restore if needed.
- **Two hash-chained, nightly-anchored audit logs**: One log records every change to a report; a second records sign-ins, admin actions, resident-history lookups, and configuration writes. Both are hash-chained, anchored nightly to the database and application log, and verifiable with a one-click integrity check in the console.
- **Clear separation of recorded facts vs. AI suggestions**: Printable work orders and records exports state recorded facts (dates, what was reported, status, parcel snapshot, and distance to prior reports). AI-generated text stays on the staff screen, clearly labeled with the model that wrote it.
- **Public archival & editable legal statements**: Automatically age older reports off the public map and list while keeping them on file in the database, and edit the town's Privacy Policy, Terms of Service, and Accessibility Statement directly in the browser.

---

### 5. Town IT & Security

*A small stack you control, upgraded only when you say so.*

| System Health & Connector Probes | Signed Releases & Two-Admin Version Control | GPG-Encrypted Backups & Restore Verification |
| :---: | :---: | :---: |
| <img src="https://www.pinpoint311.org/product/it-health.webp" alt="System health dashboard and provider probes" width="320"> | <img src="https://www.pinpoint311.org/product/it-version.webp" alt="Version control with signed image digests and two-person approval" width="320"> | <img src="https://www.pinpoint311.org/product/it-backups.webp" alt="Encrypted backups and verification console" width="320"> |

- **Minimal network surface**: A Docker Compose stack where **Caddy** is the only public listener (ports 80 and 443). PostgreSQL, Redis, the FastAPI backend, and the host updater bind strictly to loopback (`127.0.0.1`), and the Docker socket is never mounted into application containers.
- **Enterprise OIDC sign-in & session revocation**: Staff authenticate through **Auth0**, **Microsoft Entra ID** (with account picker), **Okta**, or **generic OIDC**. Signing out revokes every active session held by that account.
- **Envelope-encrypted PII & cloud secret stores**: Resident PII is encrypted at rest with **AES-256-GCM** using data keys wrapped by **Google Cloud KMS**, **AWS KMS**, **Azure Key Vault**, or a local key. Provider credentials live in the encrypted database, **Google Secret Manager**, **AWS Secrets Manager**, or **Azure Key Vault**.
- **Signed releases, host updater & two-admin approval**: Container images are signed in CI with Cosign and pinned by SHA-256 digest in `release.lock`. When an upgrade is requested in **Version Control** and approved by a second admin, the host-level `pinpoint-updater` service (running outside Docker with no listening port) verifies the signature, takes a backup, restores that backup to a scratch database to prove it is valid, runs migrations, health-checks the new containers, and automatically rolls back if a check fails.
- **Automated backups & 15-minute health scans**: Daily GPG-encrypted backups upload to S3-compatible storage, a 15-minute background health scan emails admins if a probe or connector degrades, and every cloud dependency remains strictly optional.

---

### 6. Researchers & Analysts

*Patterns, without people.*

| Aggregate Analytics & Spatial-Bias Heatmap | Data Assistant Chat & Six Toggleable Research Packs |
| :---: | :---: |
| <img src="https://www.pinpoint311.org/product/research.webp" alt="Research Lab aggregate analytics and spatial bias heatmap" width="460"> | <img src="https://www.pinpoint311.org/product/research-ai.webp" alt="Research Lab Data Assistant and toggleable research packs" width="460"> |

- **Optional Research Lab module (`/research`)**: Accessible to users with the `researcher` role when switched on by an administrator: explore request volume, response times, geographic distributions, and a **spatial-bias heatmap** overlaid with **CDC Social Vulnerability Index (SVI)** and **US Census income** tract data.
- **Six individually toggleable research packs**: Administrators enable or disable **Social Equity**, **Environmental Context**, **Bureaucratic Friction**, **AI/ML**, **Sentiment and Trust**, and **Moderation** one by one. Any pack that is turned off is never computed.
- **Privacy-preserving exports**: Download **CSV** and **GeoJSON** datasets bundled with a machine-readable data dictionary and starter analysis code snippets. Exports omit all free-text descriptions and contact details, snap coordinates to a privacy grid, and record every export in the audit log.
- **Data Assistant chat**: Ask natural-language questions over aggregated municipal metrics using the town's configured AI provider—never exposing individual resident PII.

---

### 7. Developers & Integrators

*Standard interfaces, readable code.*

- **Open311 GeoReport v2 API (`/api/open311/v2`)**: Full JSON and XML support. Public reads (`services`, service definitions, `requests`) require no key; submissions (`POST requests.json`) use town-issued, hashed, revocable keys with per-key rate limits (or optional anonymous intake). When **partner sharing** is enabled, designated partner keys can read the shared public list ([`docs/API.md`](docs/API.md)).
- **Two-way town-system connectors**: Built-in connectors for **Accela**, **Esri ArcGIS** (including writing reports and photo attachments to a hosted FeatureServer layer), **Tyler**, **Open311** (including SeeClickFix endpoints), and **generic REST**, complete with custom field mapping, 15-minute status/comment/work-order pulls, inbound webhooks, asset sync, health probes, and a 10-minute retry backlog ([`docs/INTEGRATIONS.md`](docs/INTEGRATIONS.md)).
- **Modern, tested stack**: FastAPI (Python), React + TypeScript, and PostgreSQL + PostGIS, backed by automated `pytest`, `Vitest`, and `axe-core` accessibility test suites in CI ([`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md)).

### 8. Anyone Evaluating

*See it, read it, run it.*

- Open the public [live demo](https://demo.pinpoint311.org), or run the full stack locally with Docker Compose ([Try it](#try-it)).
- Everything is transparent and documented: infrastructure costs ([`COST.md`](COST.md)), the threat and security model ([`docs/SECURITY_MODEL.md`](docs/SECURITY_MODEL.md)), the privacy assessment ([`docs/PRIVACY_ASSESSMENT.md`](docs/PRIVACY_ASSESSMENT.md)), compliance alignment ([`COMPLIANCE.md`](COMPLIANCE.md)), and third-party notices ([`THIRD-PARTY-NOTICES.md`](THIRD-PARTY-NOTICES.md)).

---

## Master List of All Features

Below is the complete master inventory of features in Pinpoint 311, organized by domain. For configuration details, see [`docs/FEATURES.md`](docs/FEATURES.md) and [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md).

### 1. Resident Reporting & Public Portal
- **No-account report intake**: Category selection, map pin drop or address search, selectable municipal point assets, description, custom category questions, and up to three photos (click or drag-and-drop).
- **Per-category location rules**: *Required*, *Optional*, or *Not collected* (hides the map and strips any coordinates sent), enforced identically across the web portal, Open311 API, manual staff intake, and inbound connectors.
- **Custom category questions**: Configurable per category and automatically published as Open311 GeoReport v2 service-definition attributes.
- **Road-based & third-party jurisdiction routing**: Automatically identifies whether a road at the dropped pin is maintained by the town, county, or state DOT (using monthly-refreshed state/Census road data) and displays the responsible agency's contact details instead of a form when outside municipal jurisdiction.
- **Private tracking links & status notifications**: Passwordless tracking URL for each report showing photos, staff replies, and status history, with optional email and SMS notifications.
- **Public community map & request list**: Displays public reports with personal details removed. Supports the optional **Unlisted Reports** module, hidden categories, and automatic **public archival** (aging older reports off the public map while keeping them on file).
- **Emergency & non-emergency notices**: One-time non-emergency acknowledgment modal and persistent *"Call 911 for emergencies"* banner, with each acknowledgment recorded.
- **100+ languages with budget guardrails**: Full translation of the interface, categories, and resident-submitted text via the town's translation provider, capped by configurable daily and monthly budgets (gracefully falling back to original text when over budget).
- **Editable legal & policy pages**: Browser-editable Privacy Policy (`/privacy`), Terms of Service (`/terms`), and Accessibility Statement (`/accessibility`).
- **Platform Feedback module (optional)**: One-question anonymous ease-of-use survey after report submission.

### 2. Photo Privacy, Content Moderation & AI Provenance
- **Two-stage text moderation**: Local profanity check followed by an optional cloud text moderator (**Google**, **Azure**, or **AWS**). Explicit or abusive text is refused before save; milder language is allowed and flagged for staff.
- **Fail-closed photo privacy pipeline**: Explicit images are refused; faces and license plates are blurred and all EXIF/GPS metadata is stripped before storage. No unblurred original is ever written to disk.
- **On-server YOLOv9 license-plate detection**: Runs locally inside the backend via ONNX (with text-heuristic fallback).
- **Pluggable cloud & on-server face detection**: Uses **Google Cloud Vision**, **AWS Rekognition**, or **Azure AI**, with automatic fallback to an on-server **YuNet ONNX** face model (or OpenCV Haar cascades), plus an optional experimental GPU sidecar ([`redactor/`](redactor/README.md)) running Meta's **EgoBlur**.
- **Held-photo review queue**: Any photo that cannot be verified or blurred is automatically withheld for staff review and never published unreviewed.
- **Content Credentials & IPTC AI markers (staff-only)**: Reads Content Credentials manifests and IPTC `digitalSourceType` metadata before EXIF stripping so staff see *"Possibly AI-generated"* or *"Possibly AI-altered"* (and the creating tool's name) without blocking resident submissions.

### 3. Staff Dashboard, Triage & Work Orders
- **Scoped staff queues**: **Assigned to Me**, **My Departments** (each department listed separately for multi-department staff), and **All Departments** (for admins) across **List**, **Map**, and **Detail** views with search, filter, and sort.
- **Guaranteed department ownership**: Every town-handled category has an assigned default department, and reports always belong to a department.
- **Status lifecycle & completion photos**: `Open`, `In Progress`, and closed as `Resolved` (with optional completion photo), `No Action Needed`, or `Referred` to a third party—automatically notifying the resident and syncing to connected town systems.
- **Public replies vs. internal notes with `@`-tags**: Public replies email the resident; internal notes notify the department and assignee. `@`-tagging a colleague or department in an internal note notifies them and grants access to view the report across departments (with a pre-send access disclosure).
- **1–10 priority scoring**: Supports manual staff priority (`1–10`) and optional AI priority suggestions (which apply until a staff member sets one), with every change logged in the audit trail.
- **Deterministic spatial & environmental triage panel**: Displays nearby similar reports, proximity to critical sites (schools, hospitals, fire stations from a local weekly-refreshed OpenStreetMap extract + town map layers), live weather (Open-Meteo), linked asset history, and the containing parcel/zone snapshot.
- **Pluggable AI triage**: Runs on **Google Vertex AI**, **Azure OpenAI**, or **AWS Bedrock** to generate a suggested priority, plain-language summary, and safety flags while recording the exact provider and model on the report. AI never routes, assigns, or closes a report.
- **Manual staff intake**: Log phone, email, and walk-in reports through the exact same validation, routing, triage, and connector pipeline as online submissions.
- **Printable work orders**: Includes a map, QR code, parcel/location context, conversation grouped by kind, **History at this location** (prior nearby reports with date, ID, description, and distance—no AI text), and the analyzing model name.
- **Audited Resident History lookups (optional module)**: Search a resident's other reports by full email or full name using keyed cryptographic fingerprints (never decrypting stored PII to search; every lookup requires an audit write before returning results).
- **Analytics Advisor chat**: Staff chat assistant running on the town's AI provider over aggregated operational data only.
- **SLA monitoring, backlog aging & digests**: Per-category response-time targets (SLA hours), backlog age tracking, redirect follow-through statistics, per-user email/SMS notification preferences, and weekly digest emails.

### 4. Maps, GIS & ArcGIS Integration
- **Pluggable map & geocoding providers**: **Google Maps**, **Esri ArcGIS**, **Azure Maps**, or **Apple MapKit**, enforcing the municipal boundary polygon.
- **Selectable GeoJSON point layers**: Upload hydrants, streetlights, storm drains, and other point assets for residents and staff to pick on the map.
- **High-capacity PostGIS polygon layers (up to 200,000 features / 100 MB)**: Chunked 8 MB uploads, server-side streaming parse, `ST_MakeValid` geometry repair, and spatial indexing. Saves a permanent parcel/zone snapshot on each report at the moment of intake and supports batch backfilling onto older reports.
- **Parcel privacy allowlists & zoom-15+ vector outlines**: Admins explicitly whitelist which polygon attributes staff can see (owner names and mailing addresses are used for matching only and never copied to tickets), and viewport-clipped outlines render at parcel zoom without leaking attribute values.
- **ArcGIS FeatureServer / Online / Hub layer import**: Import and schedule daily or weekly syncs from an ArcGIS URL, with guardrail checks that hold failed syncs for review and alert the health panel.
- **Monthly road-maintenance registry**: Automated monthly refresh of state and Census road data to power road-ownership routing.

### 5. Admin Console, Security, Records & Operations
- **Three-part Admin Console (`/admin`)**: *Branding & Setup*, *Organization*, and *System & Compliance*, plus **Version Control**.
- **Pluggable enterprise OIDC sign-in**: **Auth0**, **Microsoft Entra ID**, **Okta**, or **generic OIDC**, with full session revocation on sign-out.
- **Pluggable secret stores**: Encrypted database store, **Google Secret Manager**, **AWS Secrets Manager**, or **Azure Key Vault**.
- **AES-256-GCM envelope encryption for resident PII**: Data keys wrapped by **Google Cloud KMS**, **AWS KMS**, **Azure Key Vault**, or a local key.
- **Pluggable email & SMS delivery**: **SMTP**, **Amazon SES**, or **Azure Communication Services** for email; **Twilio**, **Amazon SNS**, **Azure Communication Services**, or a **generic gateway** for SMS.
- **Clerk-controlled retention, legal holds & recoverable deletions**: Configurable retention window in days (anonymize or delete on expiry), per-report legal holds, and soft-deletion recovery.
- **Dual nightly-anchored hash-chained audit logs**: Separate tamper-evident hash chains for report mutations and administrative/auth events, with an in-console integrity verifier.
- **Cosign-signed releases, two-admin approval & host updater**: Digest-pinned releases in `release.lock`, two-person upgrade/rollback approval, pre-upgrade backup verification against a scratch database, and automatic rollback on health-check failure via `pinpoint-updater`.
- **Daily GPG-encrypted S3 backups & 15-minute health probes**: Automated off-site encrypted database backups, proactive 15-minute provider/connector health scans with admin email alerts, uptime sampling, and an in-app client-error panel (plus optional Sentry integration).

### 6. Open311, Town-System Connectors & Research Lab
- **Open311 GeoReport v2 (`JSON` & `XML`)**: Spec-tested public reads, hashed revocable API keys for submissions, per-key rate limits, and optional partner sharing for regional/county aggregators.
- **Two-way municipal connectors**: **Accela**, **Esri ArcGIS** (including FeatureServer photo attachment writes), **Tyler**, **Open311** (including SeeClickFix), and **generic REST** with outbound pushes, 15-minute pulls, inbound webhooks, and 10-minute retry queues.
- **Research Lab (`/research`)**: Role-gated (`researcher`) analytics workspace with six individually toggleable research packs, spatial-bias heatmaps with CDC SVI and Census income overlays, Data Assistant chat, and audited, grid-snapped CSV/GeoJSON exports stripped of free text and contact details.
- **Built toward WCAG 2.1 Level AA**: Skip link, full keyboard navigation, ARIA live announcements, high-contrast support, editable public Accessibility Statement, and automated `axe-core` + keyboard CI workflows.

---

## Try It

On a Linux host with Docker Engine and the Compose plugin:

```bash
git clone https://github.com/Pinpoint-311/Pinpoint-311.git
cd Pinpoint-311
cp .env.example .env    # then set DB_PASSWORD, SECRET_KEY, and INITIAL_ADMIN_PASSWORD
scripts/build-release.sh --latest   # or use the published images, see Quick start
docker compose up -d
docker compose logs -f backend
```

Then open `https://<your DOMAIN>` (or `https://localhost`) and choose **Staff Login > Enter Admin Console**. Read the [Quick start](#quick-start) before going live.

---

## How It Works

**System architecture.** Caddy is the only public listener; the host updater runs outside the stack and reaches the backend on loopback.

<details open>
<summary><strong>System architecture diagram</strong></summary>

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
<summary><strong>Request lifecycle diagram</strong></summary>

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
<summary><strong>Photo privacy pipeline diagram</strong></summary>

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
<summary><strong>Town-system sync diagram</strong></summary>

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
<summary><strong>Secure upgrades diagram</strong></summary>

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

---

## Quick Start

You need a Linux host with Docker and the Compose plugin (2 vCPUs, 4 GB RAM) and, for HTTPS, a DNS name pointing at it with ports 80 and 443 open.

1. **Create `.env`** from `.env.example`: set `DB_PASSWORD`, `SECRET_KEY` (`openssl rand -hex 32`), `INITIAL_ADMIN_PASSWORD`, `DOMAIN`, and `TENANT_CADDY_PATH` ([all variables](docs/CONFIGURATION.md)).
2. **Edit the `Caddyfile`**: delete every site block after `{$DOMAIN:localhost}` except the `import /etc/caddy/tenants/*.caddy` line, and remove `import noindex` if the portal should be indexed by search engines.
3. **Start the stack** with `scripts/build-release.sh --latest && docker compose up -d`, or the published images (`-f docker-compose.yml -f docker-compose.prod.yml pull`, then `up -d`). In production, pin a signed release in `release.lock` ([docs/RELEASES.md](docs/RELEASES.md)).
4. **Sign in** with **Enter Admin Console** and `INITIAL_ADMIN_PASSWORD`. This bootstrap login stops working once an identity provider is saved.
5. **Finish setup** under **Admin Console > Setup & Integration**: secret store (encrypted database, Google Secret Manager, AWS Secrets Manager, or Azure Key Vault), staff sign-in (Auth0, Microsoft Entra ID, Okta, or generic OIDC), map provider and boundary, optional services, then users, departments, and categories.

> [!IMPORTANT]
> `SECRET_KEY` signs staff sessions and derives the local encryption key. Keep a copy somewhere other than the server, and do not change it after launch.

---

## Security Model

Caddy is the only public listener, and every other port is bound to `127.0.0.1`. Staff sign in through your identity provider, and signing out revokes every session the account holds. Resident PII is envelope-encrypted under a cloud KMS or a local key. Audit logs are hash-chained, anchored nightly, and verifiable from the console. Images are signed in CI and pinned by digest. Details and a diagram: [docs/SECURITY_MODEL.md](docs/SECURITY_MODEL.md).

> [!WARNING]
> Redis has no password and must stay on loopback. Docker's iptables rules bypass host firewalls such as `ufw`, so never publish its port.

> [!WARNING]
> Never mount the Docker socket into the backend. It is equivalent to root on the host.

> [!CAUTION]
> If the cloud KMS key that wraps resident PII is destroyed, that data cannot be recovered from any backup. See [docs/DISASTER_RECOVERY.md](docs/DISASTER_RECOVERY.md).

---

## Operations

**Upgrades.** Nothing updates itself, and the old in-app git-based version switcher is gone. With the [host updater](updater/README.md) installed, an admin requests an upgrade in **Version Control** and a second admin approves it. By hand: Take a backup first, pin the release in `release.lock`, then run `docker compose --env-file .env --env-file release.lock pull` and `up -d`. To track the newest images instead, use `docker compose pull` with `docker-compose.prod.yml`.

**Backups and health.** Daily GPG-encrypted backups go to S3-compatible storage (keep the passphrase off the server; back up `uploads_data` separately), and a 15-minute health scan emails admins. More: [docs/OPERATIONS.md](docs/OPERATIONS.md).

---

## Integrations, Development & Accessibility

- **Town systems**: Accela, Esri ArcGIS, Tyler, generic Open311, and generic REST ([docs/INTEGRATIONS.md](docs/INTEGRATIONS.md)).
- **API**: Open311 GeoReport v2 plus the staff API ([docs/API.md](docs/API.md)).
- **Development**: `docker-compose.dev.yml` runs from source with reload; pytest, Vitest, and axe suites ([docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)).
- **Regional front door and hosting** (optional): a county, state, or regional agency can run a location-first regional front door, a regional host console, and multi-town hosting with [Pinpoint-311/centralizedhosting](https://github.com/Pinpoint-311/centralizedhosting), while each town keeps its own instance, database, keys, and secrets. See [docs/VISION.md](docs/VISION.md).
- **Accessibility**: built toward WCAG 2.1 Level AA, with keyboard-navigation tests and an axe-core audit in CI. This is a design target, not an independent audit ([COMPLIANCE.md](COMPLIANCE.md#4-accessibility)).

---

## Reporting Security Vulnerabilities

> [!IMPORTANT]
> Do not open a public issue for a security vulnerability.

Use **Report a vulnerability** on the [Security tab](https://github.com/Pinpoint-311/Pinpoint-311/security). We aim to acknowledge reports within 48 hours.

---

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

---

## Sustainability & Continuity

A town keeps control of its deployment. The full source is MIT-licensed, so it can be run, modified, or forked independently; the data stays in the town's own PostgreSQL database; updates are applied only when the operator chooses; and a standalone instance never needs the centralized-hosting control plane.

---

## License & Fiscal Sponsorship

Pinpoint 311 is licensed under the [MIT License](LICENSE).

Pinpoint 311 is fiscally sponsored by [The Hack Foundation](https://hackclub.com/fiscal-sponsorship/) (d.b.a. Hack Club), a 501(c)(3) public charity (EIN: 81-2908499). Donations made through [Hack Club Bank](https://hcb.hackclub.com/pinpoint-311) are tax-deductible to the extent permitted by law.

Pinpoint 311 is also organized as Pinpoint 311 LLC.
