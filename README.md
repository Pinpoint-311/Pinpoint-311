<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://www.pinpoint311.org/pinpoint311_logo_dark_transparent.png">
  <source media="(prefers-color-scheme: light)" srcset="https://www.pinpoint311.org/pinpoint311_logo_light.png">
  <img alt="Pinpoint 311" src="https://www.pinpoint311.org/pinpoint311_logo_light.png" width="380">
</picture>

### Free, Open-Source 311 & Municipal Infrastructure Platform for Local Governments

[![CI](https://github.com/Pinpoint-311/Pinpoint-311/actions/workflows/ci.yml/badge.svg)](https://github.com/Pinpoint-311/Pinpoint-311/actions/workflows/ci.yml)
[![CodeQL](https://github.com/Pinpoint-311/Pinpoint-311/actions/workflows/codeql.yml/badge.svg)](https://github.com/Pinpoint-311/Pinpoint-311/actions/workflows/codeql.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Open311 GeoReport v2](https://img.shields.io/badge/Open311-GeoReport%20v2-0f766e)](https://wiki.open311.org/GeoReport_v2/)
[![WCAG 2.1 AA](https://img.shields.io/badge/Accessibility-WCAG%202.1%20AA-4f46e5)](docs/ACCESSIBILITY.md)
[![106 Languages](https://img.shields.io/badge/Languages-106%20Supported-0284c7)](#master-list-of-all-features)
[![501(c)(3) Nonprofit](https://img.shields.io/badge/501(c)(3)-Hack%20Club%20%28EIN%2081--2908499%29-ec3750)](https://hcb.hackclub.com/pinpoint-311)

**[Website](https://pinpoint311.org) · [Live Interactive Demo](https://pinpoint311.org/demo-launcher.html) · [Executive Summary](#executive-summary) · [Features by Experience & User](#features-by-experience--user) · [Master Feature List](#master-list-of-all-features) · [Quick Start](#quick-start) · [Documentation](#documentation-index)**

</div>

---

## Executive Summary

**Pinpoint 311** is a complete, production-ready 311 service-request and municipal operations platform built for towns, cities, counties, and regional authorities. Residents report potholes, streetlight outages, water main issues, code violations, and storm damage in under 60 seconds from any phone or browser—with no account required—while municipal staff triage, route, schedule work orders, track SLAs, and fulfill public-records requests from a unified console.

Built and maintained by a fiscally sponsored **501(c)(3) nonprofit project**, Pinpoint 311 is **100% free and MIT-licensed forever**—with no per-seat fees, no feature tiers, and no vendor lock-in.

### At a Glance

| Dimension | What Pinpoint 311 Delivers |
| :--- | :--- |
| **Target Audience** | Municipalities of any size (from towns of 2,000 residents to cities and multi-town county/regional deployments) |
| **License & Cost** | **MIT License** — $0 software cost forever; every feature included for every user |
| **Resident Access** | Mobile-first PWA, zero-account reporting, 4-step guided intake, live request tracker, public map, **106 languages** |
| **Spatial & GIS Intelligence** | PostGIS boundary verification, automatic road/route ownership detection (local vs. county vs. state DOT), parcel lookup, and municipal asset selection |
| **Staff & Field Operations** | Unified triage queue, KanBan & table views, batch actions, multi-stop work orders with turn-by-turn route optimization, SLA timers, and mobile field sign-off |
| **AI Capabilities (Optional)** | Google Vertex AI (Gemini 2.5) photo & text analysis, automatic priority scoring (`1–10`), duplicate clustering, semantic & natural-language search, and redaction assist |
| **Privacy & Records Compliance** | Automatic on-upload face & license-plate blurring (YOLOv8 ONNX), EXIF GPS stripping, FOIA / OPRA redaction studio, retention holds, and SHA-256 tamper-evident audit chains |
| **Standards & Interoperability** | Full **Open311 GeoReport v2** (`JSON` & `XML`), REST API with OpenAPI/Swagger docs, signed outbound webhooks, and Model Context Protocol (MCP) server |
| **Deployment Options** | Self-hosted via Docker Compose (`Pinpoint-311/Pinpoint-311`) or multi-town regional hosting via [`Pinpoint-311/centralizedhosting`](https://github.com/Pinpoint-311/centralizedhosting) |

---

## Table of Contents

1. [Executive Summary](#executive-summary)
2. [Features by Experience & User](#features-by-experience--user)
   - [1. Residents & Community Members](#1-residents--community-members)
   - [2. Town Staff, Dispatchers & Field Crews](#2-town-staff-dispatchers--field-crews)
   - [3. Department Heads & Municipal Administrators](#3-department-heads--municipal-administrators)
   - [4. Municipal Clerks, Legal & Records Officers](#4-municipal-clerks-legal--records-officers)
   - [5. Town IT, Security & Operations Teams](#5-town-it-security--operations-teams)
   - [6. Researchers, Urban Planners & Policy Analysts](#6-researchers-urban-planners--policy-analysts)
   - [7. Developers & Civic-Tech Integrators](#7-developers--civic-tech-integrators)
3. [Master List of All Features](#master-list-of-all-features)
4. [How It Works & Architecture](#how-it-works--architecture)
5. [Try It & Quick Start](#quick-start)
6. [Security, Privacy & Compliance Model](#security-privacy--compliance-model)
7. [Day-2 Operations: Backups, Updates & Monitoring](#day-2-operations-backups-updates--monitoring)
8. [Documentation Index](#documentation-index)
9. [Sustainability, Nonprofit Status & License](#sustainability-nonprofit-status--license)

---

## Features by Experience & User

Pinpoint 311 provides purpose-built workspaces tailored to every person who interacts with local government infrastructure.

---

### 1. Residents & Community Members

*Report neighborhood issues in under 60 seconds with no login, no app-store download, and real-time transparency from submission to resolution.*

| Resident Portal Home | 4-Step Guided Report Intake | Public Request Tracker & Map |
| :---: | :---: | :---: |
| <img src="https://www.pinpoint311.org/product/resident-home.webp" alt="Resident Portal Home" width="320"> | <img src="https://www.pinpoint311.org/product/report-form.webp" alt="4-Step Guided Report Form" width="320"> | <img src="https://www.pinpoint311.org/product/res-track.webp" alt="Resident Request Tracker" width="320"> |

#### Key Capabilities for Residents
- **No Account Required**: Submit reports anonymously or provide an optional email address and/or phone number to receive automatic status notifications.
- **4-Step Guided Reporting Flow**:
  1. **Category Selection**: Visual icon grid with custom category disclosures, safety disclaimers, and emergency 911 diversion warnings.
  2. **Pinpoint Location & Asset Selection**: Drop a pin via GPS, type an address, or tap a specific municipal asset (streetlight, hydrant, storm drain, park bench) on an interactive satellite/street map.
  3. **Details & Media Upload**: Attach up to 3 photos (client-side compressed with automatic EXIF metadata stripping and server-side face/license-plate blurring) plus category-specific intake questions.
  4. **Review & Instant Tracking ID**: Receive a human-readable tracking number (`REQ-YYYYMMDD-XXXX`) and magic tracking link immediately.
- **Automatic Jurisdiction & Boundary Guidance**: If a resident drops a pin on a state highway, county route, or outside municipal borders, Pinpoint 311 identifies the responsible agency in real time and provides direct referral contact details.
- **Duplicate Prevention & Community Upvoting ("+1 Me Too")**: Nearby open requests appear automatically on the map during intake so residents can upvote and subscribe to an existing report rather than creating duplicates.
- **Live Request Tracker & Public Community Map**: Look up any request by ID or browse the public map with category filters, status badges, official staff comments, before/after resolution photos, and resolution timestamps.
- **106 Languages & Accessibility**: Full UI and dynamic content translation across 106 languages (including right-to-left layout support for Arabic, Hebrew, Persian, and Urdu), WCAG 2.1 AA compliance, high-contrast mode, full keyboard navigation, and screen-reader announcements.
- **Installable Mobile PWA**: Works on any iOS, Android, or desktop browser and installs to the home screen with offline asset caching.

---

### 2. Town Staff, Dispatchers & Field Crews

*Triage incoming reports, inspect spatial and infrastructure context, dispatch multi-stop work orders, and close requests from the office or a phone in the field.*

| Automatic Road & Jurisdiction Detection | Spatial Asset & Infrastructure Context |
| :---: | :---: |
| <img src="https://www.pinpoint311.org/product/staff-route.webp" alt="Automatic Road and Jurisdiction Detection" width="460"> | <img src="https://www.pinpoint311.org/product/staff-asset.webp" alt="Spatial Asset and Infrastructure Context" width="460"> |

| AI Vision & Priority Triage | Work Orders & Multi-Stop Route Optimization |
| :---: | :---: |
| <img src="https://www.pinpoint311.org/product/staff-ai.webp" alt="AI Vision and Priority Triage" width="460"> | <img src="https://www.pinpoint311.org/product/staff-workorder.webp" alt="Work Orders and Route Optimization" width="460"> |

| SLA Countdown & Breach Monitoring | Operational Performance & Department Metrics |
| :---: | :---: |
| <img src="https://www.pinpoint311.org/product/staff-sla.webp" alt="SLA Countdown and Breach Monitoring" width="460"> | <img src="https://www.pinpoint311.org/product/staff-stats.webp" alt="Operational Performance and Department Metrics" width="460"> |

#### Key Capabilities for Staff & Field Crews
- **Unified Triage Queue (Table, Split-Screen & KanBan Board)**: Filter, sort, and group requests by status, priority (`1–10`), department, category, SLA state, neighborhood/zone, assignee, or date range.
- **Spatial & GIS Context on Every Ticket**:
  - **Road & Route Ownership Detection**: Automatically queries municipal, county, and state DOT centerlines (plus OpenStreetMap) to label road ownership, route number, surface type, and speed limit.
  - **Municipal Asset & Parcel Inspector**: View the exact linked asset ID (e.g., `SL-2041`), parcel block/lot, zoning district, and nearby historical requests within a configurable radius.
- **AI-Assisted Triage (Human-in-the-Loop)**:
  - **Visual & Spatial Priority Suggestion**: Gemini 2.5 analyzes attached photos alongside road classification and pedestrian context to suggest a `1–10` priority score, severity badge, and plain-language engineering summary—always requiring one-click staff acceptance or manual override.
  - **Automated Duplicate Detection**: Flags likely duplicate tickets based on geographic proximity, semantic text similarity, and category.
  - **Translated Intake & Multilingual Replies**: Reads resident submissions translated into English while allowing staff replies to be automatically delivered in the resident's preferred language.
- **Work Orders & Multi-Stop Field Routing**:
  - Bundle multiple service requests into a single **Work Order** assigned to a field crew or vehicle.
  - Compute optimized multi-stop driving routes via OSRM with turn-by-turn street directions, distance, and estimated drive time.
  - Record materials used, labor hours, equipment, field notes, and completion photos directly from a mobile device.
- **SLA Timers & Escalation Alerts**: Visual countdown badges (`On Track`, `Due Soon`, `Breached`) calculated per category or routing rule, with automated digest alerts for approaching deadlines.
- **Internal Notes vs. Public Updates**: Post internal-only staff discussions (`@mention`-ready) or public status updates with Canned Response templates that trigger email/SMS notifications to subscribed residents.
- **Batch Operations**: Multi-select requests to bulk-assign departments, update statuses, adjust priority, merge duplicates, or export filtered queues to CSV/GeoJSON.

---

### 3. Department Heads & Municipal Administrators

*Configure categories, automated routing rules, custom intake forms, municipal branding, GIS layers, and staff permissions without writing code.*

| Service Categories & Custom Intake Builder | Visual Routing Rules & SLA Engine | Guided Town Setup & GIS Configuration |
| :---: | :---: | :---: |
| <img src="https://www.pinpoint311.org/product/admin-categories.webp" alt="Service Categories and Intake Builder" width="320"> | <img src="https://www.pinpoint311.org/product/admin-routing.webp" alt="Visual Routing Rules and SLA Engine" width="320"> | <img src="https://www.pinpoint311.org/product/admin-setup.webp" alt="Guided Town Setup and GIS Configuration" width="320"> |

#### Key Capabilities for Administrators
- **Guided Onboarding Checklist**: Interactive setup wizard walking administrators through town boundary import, branding, departments, categories, staff accounts, and notification channels.
- **Service Category & Custom Intake Schema Builder**:
  - Create and reorder categories with custom icons, colors, default priority, SLA response/resolution targets, and public vs. internal visibility.
  - Define custom dynamic intake questions per category (text, dropdown, multi-select, number, boolean toggle, required/optional warnings).
  - Configure legal disclosures, emergency diversion banners, and external agency referral links per category.
- **Automated Routing Rules Engine**:
  - Route incoming tickets automatically to the right department or staff member based on **Category**, **Geographic Zone / Ward / Polygon**, **Road Ownership** (Local, County, State), **Asset Type**, or **AI Severity Threshold**.
  - Assign custom SLA targets and escalation contacts per routing rule.
- **GIS & Map Layer Manager**:
  - Import town boundary GeoJSON or fetch boundaries directly from the **US Census TIGERweb API** by state and municipality name.
  - Upload and style custom GeoJSON map layers (hydrants, streetlights, storm drains, snow routes, zoning parcels, trash collection zones) with selectable asset pins on the resident report map.
- **White-Label Branding & Portal Customization**: Configure municipal seal/logo, town name, accent colors, hero message, custom domain, footer links, and multilingual welcome copy.
- **Staff, Department & Role Management**: Create departments, invite staff users, assign roles (`Admin`, `Staff`, `Researcher`), restrict staff views by department, and enforce Multi-Factor Authentication (TOTP MFA).

---

### 4. Municipal Clerks, Legal & Records Officers

*Fulfill FOIA, OPRA, and state public-records requests with built-in PII redaction, cryptographic audit trails, and legal retention holds.*

| Public Records, Redaction Studio & Retention Holds | Cryptographic Hash-Chained Audit Timeline |
| :---: | :---: |
| <img src="https://www.pinpoint311.org/product/admin-compliance.webp" alt="Public Records Redaction Studio and Compliance" width="460"> | <img src="https://www.pinpoint311.org/product/staff-timeline.webp" alt="Tamper-Evident Audit Timeline" width="460"> |

#### Key Capabilities for Clerks & Records Officers
- **Tamper-Evident SHA-256 Audit Log Chain**:
  - Every state change—creation, assignment, priority edit, comment, photo redaction, login, and permission change—is recorded in an append-only ledger where each entry's SHA-256 hash incorporates the previous entry's hash.
  - One-click **Chain Integrity Verifier** proves mathematically that no historical record has been altered or deleted.
- **Interactive FOIA / OPRA Redaction Studio**:
  - Redact sensitive text fields (names, phone numbers, email addresses, apartment numbers, free-text descriptions) with AI-assisted PII detection and manual brush/box controls.
  - Draw permanent redaction boxes over uploaded photos in an interactive canvas without destroying the underlying evidentiary chain of custody.
  - Generate certified, redacted **PDF & ZIP Public Records Packages** ready for disclosure.
- **Legal Holds & Retention Policies**:
  - Place a **Litigation / Legal Hold** on any request to block automated archival, redaction changes, or deletion during active proceedings.
  - Configure automated record retention schedules aligned with state municipal retention laws.

---

### 5. Town IT, Security & Operations Teams

*Self-host on standard Linux/Docker infrastructure with zero external runtime dependencies Required, built-in health telemetry, one-click encrypted backups, and enterprise SSO.*

| Live System Health & Container Telemetry | Version Control & Safe Upgrade Advisory | Encrypted Backups & Restore Console |
| :---: | :---: | :---: |
| <img src="https://www.pinpoint311.org/product/it-health.webp" alt="Live System Health and Container Telemetry" width="320"> | <img src="https://www.pinpoint311.org/product/it-version.webp" alt="Version Control and Upgrade Advisory" width="320"> | <img src="https://www.pinpoint311.org/product/it-backups.webp" alt="Encrypted Backups and Restore Console" width="320"> |

#### Key Capabilities for Town IT & Security
- **System Health & Telemetry Console**: Live status checks and latency metrics for PostgreSQL + PostGIS, Redis, Celery background workers, disk utilization, memory pressure, and optional external integrations (SMTP, SMS, Vertex AI).
- **Backup & Disaster Recovery Manager**:
  - Trigger on-demand database + media snapshots or schedule automated daily backups with configurable retention pruning.
  - Optional off-site replication to any S3-compatible object storage (AWS S3, Cloudflare R2, Backblaze B2, MinIO).
- **Operator-Controlled Version & Update Advisory**:
  - Compares the running release against upstream GitHub releases, surfaces release notes and migration notices, and gives IT full control over maintenance windows (**never auto-updates in place**).
- **Enterprise Authentication & Access Control**:
  - Supports **Auth0 / OIDC Single Sign-On** (Microsoft Entra ID / Azure AD, Okta, Google Workspace) alongside local Argon2/bcrypt credentials and **TOTP Multi-Factor Authentication (MFA)** with backup recovery codes.
- **Air-Gapped / Core Mode Ready**: Runs 100% locally with PostgreSQL/PostGIS, Redis, FastAPI, and Nginx. AI, SMS, email, and Google Maps tiles are strictly opt-in and degrade gracefully when disabled.

---

### 6. Researchers, Urban Planners & Policy Analysts

*Explore longitudinal civic trends, equity heatmaps, infrastructure hotspots, and anonymized open datasets in a dedicated read-only research workspace.*

| Longitudinal Trends, Heatmaps & Equity Analytics | Natural-Language AI Research Assistant |
| :---: | :---: |
| <img src="https://www.pinpoint311.org/product/research.webp" alt="Research Portal Heatmaps and Longitudinal Analytics" width="460"> | <img src="https://www.pinpoint311.org/product/research-ai.webp" alt="AI Research Assistant and Spatial Pattern Discovery" width="460"> |

#### Key Capabilities for Researchers & Analysts
- **Dedicated `Researcher` Role (Zero-PII Guarantee)**: Enforces server-side stripping of reporter names, emails, phone numbers, exact unit numbers, and internal staff notes across every endpoint and export.
- **Spatial Hotspot & Temporal Cohort Analysis**:
  - Interactive choropleth, hexbin, and kernel-density heatmaps overlaid with infrastructure layers and census tracts.
  - Time-series decomposition by category, season, weather correlation, resolution velocity, and SLA compliance rate.
- **AI Research Assistant & Semantic Search**:
  - Ask natural-language questions (e.g., *"Which corridors had recurring drainage complaints within 60 days of pothole repairs?"*) powered by `pgvector` embeddings and Gemini 2.5 grounded strictly in anonymized municipal records.
- **One-Click Anonymized Exports**: Export filtered datasets in **CSV**, **GeoJSON**, **JSON**, or **Shapefile-ready** formats for R, Python, QGIS, and ArcGIS.

---

### 7. Developers & Civic-Tech Integrators

*Integrate with existing permitting, asset-management, 911 CAD, or civic dashboard systems using open standards.*

#### Key Capabilities for Developers
- **Open311 GeoReport v2 Compliant**: Drop-in compatibility with any Open311 client (`GET /open311/v2/services.{json|xml}`, `GET /open311/v2/requests.{json|xml}`, `POST /open311/v2/requests.{json|xml}`).
- **REST API with OpenAPI 3.1 & Swagger UI**: Machine-readable schema at `/api/openapi.json` and interactive documentation at `/api/docs`.
- **Scoped API Keys & Per-Key Rate Limiting**: Issue read-only or read-write API keys from the Admin Console with independent rate limits and usage telemetry.
- **Signed Outbound Webhooks**: Real-time `request.created`, `request.updated`, `request.resolved`, and `sla.breached` events signed with HMAC-SHA256 and automatic exponential-backoff retries.
- **Embeddable Widget & Model Context Protocol (MCP)**: Embed the report widget on an existing town website via a single `<script>` tag, or connect AI assistants securely via the built-in MCP endpoint.

---

## Master List of All Features

Below is the complete master inventory of features included in Pinpoint 311, organized by functional domain.

### A. Resident Reporting & Public Portal
- [x] **Zero-Account Anonymous & Contact-Optional Submission** (no password or registration required)
- [x] **4-Step Guided Intake Wizard** (Category → Map/Asset Location → Photo & Custom Questions → Review)
- [x] **Interactive Pin Drop & Address Autocomplete** (supports Google Maps Vector/Satellite tiles or free OpenStreetMap/Nominatim fallback)
- [x] **Selectable Municipal Infrastructure Assets on Map** (tap an exact streetlight, hydrant, catch basin, or park asset to attach its Asset ID)
- [x] **Real-Time Municipal Boundary Verification** (PostGIS `ST_Contains` check against the official municipal polygon)
- [x] **Out-of-Bounds & Road Jurisdiction Diversion** (automatically detects county/state DOT roads and displays the external agency's contact info)
- [x] **Real-Time Nearby Duplicate Detection & "+1 Me Too" Upvoting** (surfaces open nearby reports during intake so residents can upvote and subscribe)
- [x] **Client-Side Image Compression & EXIF GPS Stripping** (fast uploads over cellular connections while protecting home-location metadata)
- [x] **Multi-Photo Upload (Up to 3 Photos per Request)** with automatic server-side face and license-plate blurring
- [x] **Human-Readable Tracking IDs (`REQ-YYYYMMDD-XXXX`)** and passwordless magic tracking links
- [x] **Public Community Map & Request Directory** with category, status, and date filters
- [x] **Before & After Resolution Photo Comparison** on public request detail pages
- [x] **Automated Multi-Channel Resident Notifications** via Email (SMTP/SendGrid), SMS (Twilio), and Web Push (VAPID)
- [x] **106-Language Interface & Dynamic Content Translation** with full RTL support (`ar`, `he`, `fa`, `ur`)
- [x] **WCAG 2.1 AA Accessibility Suite** (skip links, ARIA live regions, high-contrast theme, reduced-motion respect, keyboard-only operation)
- [x] **Installable Progressive Web App (PWA)** with Service Worker asset caching and mobile bottom-sheet ergonomics

### B. Staff Triage, Dispatch & Field Operations
- [x] **Unified Staff Console** with Table View, Split-Screen Map View, and Drag-and-Drop **KanBan Board**
- [x] **Multi-Dimensional Filtering & Saved Views** (status, priority `1–10`, department, category, zone, SLA state, assignee, keyword, date range)
- [x] **Automatic Road & Route Ownership Detection** (queries municipal/county/state GIS layers + OpenStreetMap to classify road authority)
- [x] **Parcel, Block/Lot & Zoning Context Panel** on every request detail view
- [x] **Nearby Historical Request Overlay** (shows prior issues within a configurable meter radius of the active ticket)
- [x] **Internal Staff Notes vs. Public Resident Updates** with clear visual separation
- [x] **Canned Response Library** for one-click standardized resident communications
- [x] **Multilingual Two-Way Staff/Resident Translation** (read resident reports in English; send replies automatically translated to the resident's language)
- [x] **Batch Operations Toolbar** (bulk status updates, department assignment, priority changes, duplicate merging, and CSV export)
- [x] **Duplicate Ticket Merge Workflow** (combines duplicate reports into a parent ticket while preserving all subscribers and upvote counts)
- [x] **Work Order Management System** (group multiple requests into a crew work order with scheduled dates, status, and checklists)
- [x] **OSRM Multi-Stop Turn-by-Turn Route Optimization** for field crews and maintenance vehicles
- [x] **Labor, Material & Cost Tracking** per request and work order
- [x] **Mobile Field View** for on-site photo capture, completion notes, and ticket closure
- [x] **SLA Countdown Badges & Automated Escalation Digests** (`On Track`, `Approaching Breach`, `Breached`)

### C. AI & Spatial Intelligence (Optional / Human-in-the-Loop)
- [x] **Multimodal Photo & Text Triage (Gemini 2.5 via Vertex AI)** (identifies hazard type, infrastructure severity, and safety risks from resident photos)
- [x] **AI Priority Score Recommendation (`1–10`)** with transparent reasoning and one-click staff accept/edit controls
- [x] **Semantic Vector Embeddings (`pgvector`)** for meaning-based search and cross-category duplicate clustering
- [x] **AI Executive Briefing & Morning Operations Summary** (synthesizes overnight volume spikes, emerging geographic clusters, and SLA risks)
- [x] **AI Research Assistant** for natural-language querying across anonymized historical 311 datasets
- [x] **AI PII Redaction Suggestion** for FOIA/OPRA public records preparation
- [x] **Strict Core-Mode Fallback** (100% of the platform operates deterministically when Vertex AI is disabled or unconfigured)

### D. Municipal Administration & Customization
- [x] **Interactive Onboarding & Setup Wizard** for new municipalities
- [x] **One-Click US Census TIGERweb Boundary Importer** + custom GeoJSON polygon upload
- [x] **Department & Organizational Hierarchy Manager**
- [x] **Category & Custom Intake Form Builder** (custom fields, conditional disclosures, icons, colors, default SLAs, public visibility toggle)
- [x] **Automated Routing Rules Engine** (route by category, geographic polygon/zone, road ownership, asset layer, or priority threshold)
- [x] **Custom GIS & Infrastructure Map Layer Manager** (upload GeoJSON layers for streetlights, hydrants, storm drains, snow routes, wards)
- [x] **White-Label Branding Studio** (custom municipal seal, primary/accent colors, hero banner, custom domain, custom footer)
- [x] **Role-Based Access Control (RBAC)** (`Admin`, `Staff`, `Researcher`) with optional per-department queue scoping
- [x] **Notification Template & Channel Configuration** (customizable email/SMS templates and digest schedules)

### E. Legal Compliance, Privacy & Public Records (FOIA / OPRA)
- [x] **Automatic On-Upload Face & License-Plate Blurring** via local YOLOv8 ONNX computer-vision models (zero external API required)
- [x] **Cryptographic SHA-256 Hash-Chained Audit Log** across all ticket, user, and configuration mutations
- [x] **Built-In Audit Chain Integrity Verifier** (detects any out-of-band database tampering)
- [x] **Interactive FOIA / OPRA Redaction Studio** for both text fields and image attachments
- [x] **Certified Redacted PDF & ZIP Disclosure Package Generator**
- [x] **Litigation / Legal Hold Lock** (prevents modification, archival, or purge of held records)
- [x] **Configurable Data Retention & Automated Archival Policies**

### F. Research, Analytics & Open Data
- [x] **Executive Operations Dashboard** (request volume, resolution velocity, backlog aging, SLA compliance by department)
- [x] **Dedicated Zero-PII Research Portal** for academics, urban planners, and civic analysts
- [x] **Spatial Choropleth, Hexbin & Heatmap Visualizations**
- [x] **Longitudinal & Seasonal Trend Explorer**
- [x] **One-Click Anonymized Data Exports** (`CSV`, `GeoJSON`, `JSON`)

### G. IT Operations, Security & Integrations
- [x] **Live System Health, Database, Redis & Worker Telemetry Console**
- [x] **One-Click & Scheduled Encrypted Database + Media Backups** with S3-compatible off-site sync
- [x] **Operator-Controlled Release & Upgrade Advisory Console** (no forced or silent auto-updates)
- [x] **Enterprise OIDC / Auth0 Single Sign-On (SSO)** + local Argon2/bcrypt auth
- [x] **TOTP Multi-Factor Authentication (MFA)** with emergency recovery codes
- [x] **Fernet (AES-128-CBC + HMAC-SHA256) Encryption at Rest** for third-party credentials and secrets stored in `system_settings`
- [x] **Multi-Layer Rate Limiting, Cloudflare Turnstile CAPTCHA & Honeypot Bot Protection**
- [x] **Strict Content-Security-Policy (CSP), HSTS & Non-Root Container Hardening**
- [x] **Open311 GeoReport v2 API (`JSON` & `XML`)**
- [x] **REST API with OpenAPI 3.1 Schema, Scoped API Keys & Signed Webhooks**
- [x] **Embeddable JavaScript Report Widget** and **Model Context Protocol (MCP) Server**

---

## How It Works & Architecture

### End-to-End Request Lifecycle

```mermaid
flowchart LR
    A["Resident Submits Report\n(Web / Mobile PWA / Open311)"] --> B["Privacy & Spatial Pipeline\n• EXIF Stripped\n• YOLOv8 Face & Plate Blur\n• PostGIS Boundary & Road Check"]
    B --> C["Routing & AI Triage\n• Rule-Based Dept Assignment\n• SLA Timer Started\n• Optional Gemini 2.5 Priority & Dedup"]
    C --> D["Staff & Field Execution\n• Queue Triage & Work Orders\n• OSRM Multi-Stop Route\n• Field Photo & Sign-Off"]
    D --> E["Resolution & Compliance\n• Resident Email/SMS/Push Alert\n• Public Map Updated\n• SHA-256 Audit Chain Sealed"]
```

### Container & Service Topology

Pinpoint 311 runs as a self-contained Docker Compose stack with private internal networking:

```mermaid
graph TB
    subgraph Public["Public Edge"]
        Resident["Residents & Public Map\n(106 Languages · PWA)"]
        Staff["Staff, Admins & Clerks\n(SSO / MFA Console)"]
        Integrations["Open311 / REST API / Webhooks"]
    end

    subgraph Edge["Reverse Proxy & Static Assets"]
        Nginx["Frontend Container (Nginx)\nReact 19 + TypeScript + Vite\nTLS Termination · CSP Headers"]
    end

    subgraph App["Application & Background Tier"]
        FastAPI["Backend API (FastAPI · Python 3.11)\nREST · Open311 v2 · RBAC · Audit Chain\nYOLOv8 ONNX Redaction"]
        Worker["Celery Worker\nAI Triage · Translations · Notifications\nBackups · Webhook Delivery"]
        Beat["Celery Beat Scheduler\nSLA Checks · Digest Emails · Retention"]
    end

    subgraph Data["Persistence Tier (Internal Network Only)"]
        Postgres[("PostgreSQL 16 + PostGIS 3.4 + pgvector\nSpatial Queries · Full-Text & Vector Search")]
        Redis[("Redis 7\nTask Broker · Rate Limits · Cache")]
        Media[("Local Volume / S3 Storage\nRedacted Media & Encrypted Backups")]
    end

    Resident --> Nginx
    Staff --> Nginx
    Integrations --> Nginx
    Nginx --> FastAPI
    FastAPI --> Postgres
    FastAPI --> Redis
    FastAPI --> Media
    Redis --> Worker
    Beat --> Redis
    Worker --> Postgres
    Worker --> Media
```

### Technology Stack

| Layer | Technology | Purpose |
| :--- | :--- | :--- |
| **Frontend** | React 19, TypeScript, Vite, Tailwind CSS, Framer Motion | Responsive PWA for residents, staff, admins, clerks, and researchers |
| **Maps & GIS** | Google Maps JS API (Vector/Satellite) + Leaflet / OpenStreetMap + OSRM | Pin-drop intake, custom GeoJSON asset layers, heatmaps, and multi-stop crew routing |
| **Backend API** | FastAPI (Python 3.11), SQLAlchemy 2, Pydantic v2, Alembic | High-concurrency async REST API, Open311 GeoReport v2, schema migrations |
| **Database** | PostgreSQL 16 + **PostGIS 3.4** + **pgvector** | Spatial boundary/asset intersection (`ST_Contains`, `ST_DWithin`), relational store, vector search |
| **Task Queue** | Celery + Redis 7 | Asynchronous image blurring, AI triage, email/SMS/push notifications, scheduled SLA monitors |
| **Computer Vision & AI** | Local **YOLOv8 ONNX** (OpenCV) + Optional **Google Vertex AI (Gemini 2.5)** | Local zero-dependency face/license-plate redaction; optional multimodal triage and translations |

---

## Quick Start

### Try the Live Demo First
Want to explore Pinpoint 311 right away without installing anything?
- **Interactive Demo Launcher**: [**https://pinpoint311.org/demo-launcher.html**](https://pinpoint311.org/demo-launcher.html) (explore the Resident Portal, Staff Console, Admin Setup, and Research views in your browser).

### Deploy Locally or on Your Own Server (5 Minutes)

**Prerequisites**: [Docker](https://docs.docker.com/get-docker/) (`24.0+`) and Docker Compose (`v2.20+`), 2 vCPU, 4 GB RAM, 20 GB disk.

```bash
# 1. Clone the repository
git clone https://github.com/Pinpoint-311/Pinpoint-311.git
cd Pinpoint-311

# 2. Generate a production-ready .env with fresh cryptographic secrets
./scripts/generate-secrets.sh
# (Or copy .env.example to .env and customize your town's domain and settings)

# 3. Launch the stack
docker compose up -d

# 4. Run database migrations and seed initial categories
docker compose exec backend alembic upgrade head
```

Once running:
- **Resident Portal & Staff Login**: `http://localhost:5173` (or your configured `DOMAIN` via HTTPS in production)
- **Interactive OpenAPI / Swagger Docs**: `http://localhost:8000/api/docs`
- **Health Check Endpoint**: `http://localhost:8000/health`

> [!TIP]
> **Hosting Multiple Towns for a County, State, or COG?**
> If you are a county IT department, regional council of governments (COG), or civic hosting provider managing multiple municipalities from a single server fleet, see **[`Pinpoint-311/centralizedhosting`](https://github.com/Pinpoint-311/centralizedhosting)** for the multi-town Regional Operations Console.

---

## Security, Privacy & Compliance Model

Pinpoint 311 is engineered for municipal threat models where public access, resident privacy, and statutory record-keeping must coexist:

1. **Defense-in-Depth Authentication**:
   - Local passwords hashed with **Argon2id / bcrypt**; JWT session tokens with configurable expiration.
   - Built-in **TOTP Multi-Factor Authentication (MFA)** with single-use recovery codes.
   - Enterprise **OIDC / Auth0 Single Sign-On** for seamless integration with municipal Microsoft Entra ID (Azure AD), Google Workspace, or Okta directories.
2. **Encryption in Transit & at Rest**:
   - TLS 1.2/1.3 termination with HSTS and strict Content-Security-Policy (CSP) headers.
   - Third-party secrets and API credentials configured in the Admin UI are encrypted at rest in PostgreSQL using **Fernet (`AES-128-CBC` + `HMAC-SHA256`)** keyed by `SECRET_KEY`.
3. **Privacy by Default on Every Upload**:
   - Client-side EXIF stripping removes device serial numbers and raw GPS metadata before upload.
   - Server-side **YOLOv8 ONNX** models automatically detect and blur human faces and vehicle license plates locally before images are stored or published to the public map.
4. **Tamper-Evident Audit Ledger**:
   - Every mutation writes an immutable entry to `audit_logs` chained via SHA-256 hashes (`previous_hash` → `record_hash`), verifiable at any time from the Compliance Console or CLI.
5. **Abuse & Bot Resilience**:
   - Multi-tier Redis rate limiting per IP and per endpoint, honeypot form fields, optional **Cloudflare Turnstile** CAPTCHA, strict MIME/magic-byte file validation, and non-root Docker containers.

For vulnerability reporting and full hardening guidelines, see [`SECURITY.md`](SECURITY.md) and [`docs/SECURITY_COMPLIANCE.md`](docs/SECURITY_COMPLIANCE.md).

---

## Day-2 Operations: Backups, Updates & Monitoring

### Updating Your Instance Safely

Pinpoint 311 **never auto-updates itself in place**. Municipal IT operators control exactly when updates occur during planned maintenance windows.

**Take a backup first**, then pull the latest verified container images (or git tag) and apply migrations:

```bash
# 1. Take a backup first (database + uploaded media + configuration)
./scripts/backup.sh

# 2. Pull the latest release images and restart containers
docker compose pull
docker compose up -d

# 3. Apply any new database schema migrations
docker compose exec backend alembic upgrade head
```

### Automated Backups & Disaster Recovery

```bash
# Run an on-demand encrypted backup
./scripts/backup.sh

# Restore from a backup archive
./scripts/restore.sh backups/pinpoint311_backup_YYYYMMDD_HHMMSS.tar.gz
```

Backups can also be triggered and scheduled directly from the **Admin Console → IT & Operations → Backups** tab, with optional automated sync to any S3-compatible bucket.

---

## Documentation Index

| Guide | Description |
| :--- | :--- |
| **[Admin & Staff User Guide](docs/ADMIN_GUIDE.md)** | Complete walkthrough of daily triage, routing rules, categories, GIS layers, work orders, and FOIA/OPRA redaction |
| **[Self-Hosting & Production Deployment](docs/SELF_HOSTING.md)** | Step-by-step Linux server setup, TLS certificates, DNS, environment variables, and reverse-proxy configuration |
| **[System Architecture](docs/ARCHITECTURE.md)** | Deep dive into database schema, PostGIS spatial queries, Celery pipelines, and security boundaries |
| **[REST & Open311 API Reference](docs/API.md)** | Endpoints, authentication, Open311 GeoReport v2 XML/JSON examples, and webhook payload signatures |
| **[Operations & Runbook](docs/OPERATIONS.md)** | Monitoring, backup/restore procedures, log rotation, scaling workers, and upgrade checklists |
| **[Security & Compliance Whitepaper](docs/SECURITY_COMPLIANCE.md)** | Threat model, cryptographic audit chain design, PII handling, and CJIS/SOC2 alignment notes |
| **[Accessibility Conformance (WCAG 2.1 AA)](docs/ACCESSIBILITY.md)** | Screen-reader testing, keyboard navigation map, contrast ratios, and multilingual RTL support |
| **[Disaster Recovery Plan](docs/DISASTER_RECOVERY.md)** | RPO/RTO targets, bare-metal restoration steps, and failover verification |
| **[Troubleshooting Guide](docs/TROUBLESHOOTING.md)** | Solutions for common Docker, PostGIS, map tile, SMTP, and permission issues |
| **[Contributing Guide](CONTRIBUTING.md)** | How to set up a development environment, run the test suite, and submit pull requests |

---

## Sustainability, Nonprofit Status & License

- **501(c)(3) Nonprofit Project**: Pinpoint 311 is fiscally sponsored by **The Hack Foundation (d.b.a. Hack Club)**, a registered 501(c)(3) public charity (**EIN `81-2908499`**). All financial ledger transactions are publicly auditable on [Hack Club Bank (HCB)](https://hcb.hackclub.com/pinpoint-311).
- **Zero Lock-In Guarantee**: Your municipality owns 100% of its database, media files, and configuration. All data can be exported at any time in standard open formats (`PostgreSQL SQL`, `CSV`, `GeoJSON`, `Open311`).
- **License**: Released under the **[MIT License](LICENSE)** — free for commercial, municipal, academic, and private use forever.
