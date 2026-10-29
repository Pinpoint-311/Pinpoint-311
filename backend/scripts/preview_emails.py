#!/usr/bin/env python3
"""Render every outbound email to files you can open in a browser.

Email rendering cannot be proved correct by assertion -- the failures that
matter are "Outlook squashed the columns" and "Gmail's dark mode turned the
body grey on charcoal", and neither is visible from a test. So this exists: one
command that writes every message this system can send, with plausible content,
as an .html file and a .txt file, so a human can look.

    python backend/scripts/preview_emails.py --out /tmp/emails
    # then open /tmp/emails/index.html

Or from inside the running backend container:

    docker compose exec backend python scripts/preview_emails.py --out /tmp/emails
    docker compose cp backend:/tmp/emails ./email-preview

Checking dark mode: open a preview in a browser and flip the OS (or DevTools'
"Emulate prefers-color-scheme") to dark. Both schemes must stay readable. The
.txt beside each file is the exact plain-text alternative that ships in the
same message -- if it says less than the HTML, that is a bug.

No database, no network, no credentials: every sample is built from literals
below, so this is safe to run anywhere.
"""

import argparse
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services import email_layout as L  # noqa: E402
from app.services import email_templates as T  # noqa: E402
from app.services.town_time import format_town  # noqa: E402

# PREVIEW_TOWN / PREVIEW_BRAND / PREVIEW_LOGO / PREVIEW_PORTAL preview a
# particular town's look without editing this file.
TOWN = os.environ.get("PREVIEW_TOWN", "Maple Ridge Township")
BRAND = os.environ.get("PREVIEW_BRAND", "#3f5b9c")
LOGO = os.environ.get("PREVIEW_LOGO") or None  # an https URL previews the seal slot
PORTAL = os.environ.get("PREVIEW_PORTAL", "https://311.mapleridge.gov")
DATES = ["Oct 28", "Oct 29", "Oct 30"]
STAFF_LINK = f"{PORTAL}/staff#active/request/SR-2026-0184"


def samples():
    """(slug, human name, message dict) for every email the system sends."""
    out = []

    out.append(("resident-confirmation", "Resident: request received",
                T.build_confirmation_email(
                    township_name=TOWN, logo_url=LOGO, primary_color=BRAND,
                    request_id="SR-2026-0184", service_name="Pothole",
                    description="Deep pothole in the eastbound lane just past the "
                                "bridge; it's been growing for a week & has burst a tire.",
                    address="120 Bridge Street", portal_url=PORTAL,
                    step_dates=DATES[:1])))

    for status, note in (("open", None), ("in_progress", None),
                         ("closed", "Patched with hot mix and compacted.")):
        out.append((f"resident-status-{status}", f"Resident: status -> {status}",
                    T.build_status_update_email(
                        township_name=TOWN, logo_url=LOGO, primary_color=BRAND,
                        request_id="SR-2026-0184", service_name="Pothole",
                        old_status="open", new_status=status,
                        completion_message=note,
                        completion_photo_url="/media/completions/184.jpg" if note else None,
                        portal_url=PORTAL, address="120 Bridge Street",
                        step_dates=DATES[:{"open": 1, "in_progress": 2, "closed": 3}[status]])))

    out.append(("resident-status-referred", "Resident: closed, referred to another agency",
                T.build_status_update_email(
                    township_name=TOWN, logo_url=LOGO, primary_color=BRAND,
                    request_id="SR-2026-0190", service_name="Streetlight out",
                    old_status="open", new_status="closed",
                    completion_message="This light is on a county road; we've passed it to "
                                       "the county's road department.",
                    completion_photo_url=None, portal_url=PORTAL, address="Route 72 at Mill Creek Rd",
                    closed_substatus="third_party", step_dates=["Oct 28", None, "Oct 29"])))

    out.append(("resident-comment", "Resident: staff comment",
                T.build_comment_email(
                    township_name=TOWN, logo_url=LOGO, primary_color=BRAND,
                    request_id="SR-2026-0184", service_name="Pothole",
                    comment_author="D. Alvarez",
                    comment_content="Crew is scheduled for Thursday morning, weather "
                                    "permitting. We'll update this ticket when it's done.",
                    portal_url=PORTAL, status="in_progress", step_dates=DATES[:2],
                    address="120 Bridge Street")))

    out.append(("resident-confirmation-es", "Resident: confirmation (Spanish)",
                T.build_confirmation_email(
                    township_name=TOWN, logo_url=LOGO, primary_color=BRAND,
                    request_id="SR-2026-0185", service_name="Bache",
                    description="Bache grande en la calle.", address="120 Bridge Street",
                    portal_url=PORTAL, language="es")))

    # These mirror tasks/service_requests.py, which builds them inside Celery
    # tasks with a database; keep the two in step.
    where = "Pothole at 120 Bridge Street"
    out.append(("staff-new-request", "Staff: new request assigned", L.build_email(
        subject="New request: Pothole", township_name=TOWN, logo_url=LOGO,
        primary_color=BRAND, preheader="SR-2026-0184 - Pothole",
        blocks=[
            L.hero(where, eyebrow="New request assigned to you",
                   status="New · SR-2026-0184", step=0, dates=DATES[:1]),
            L.fields([("Request ID", "SR-2026-0184"), ("Category", "Pothole"),
                      ("Address", "120 Bridge Street"),
                      ("Description", "Deep pothole in the eastbound lane.")]),
            L.button("View request in the staff dashboard", STAFF_LINK),
        ],
        footer_lines=[f"You're receiving this because you're staff at {TOWN}."])))

    out.append(("staff-department-fallback", "Staff: department routing address",
                L.build_email(
                    subject="New service request: #SR-2026-0184 - Pothole",
                    township_name=TOWN, logo_url=LOGO, primary_color=BRAND,
                    blocks=[
                        L.hero(where, eyebrow="New service request",
                               status="New · SR-2026-0184", step=0, dates=DATES[:1]),
                        L.fields([("Request ID", "SR-2026-0184"), ("Category", "Pothole"),
                                  ("Description", "Deep pothole in the eastbound lane."),
                                  ("Address", "120 Bridge Street"),
                                  ("Submitted", format_town(datetime.now(timezone.utc),
                                                            "America/New_York"))]),
                        L.button("Open the staff dashboard", f"{PORTAL}/staff"),
                    ],
                    footer_lines=[f"This address is the routing address for a "
                                  f"department at {TOWN}."])))

    out.append(("staff-activity", "Staff: activity on a request", L.build_email(
        subject="Status changed: SR-2026-0184 — Pothole", township_name=TOWN,
        logo_url=LOGO, primary_color=BRAND,
        blocks=[
            L.hero(where, eyebrow="Status changed", status="In progress · SR-2026-0184",
                   step=1, dates=DATES[:2]),
            L.fields([("Request", "SR-2026-0184 - Pothole"),
                      ("Status", T.staff_status_label("in_progress")),
                      ("Changed by", "D. Alvarez")]),
            L.button("View request in the staff dashboard", STAFF_LINK),
        ],
        footer_lines=[f"You're receiving this because you're staff at {TOWN}."])))

    out.append(("staff-assignment", "Staff: request assigned to you", L.build_email(
        subject="Assigned to you: SR-2026-0184 — Pothole", township_name=TOWN,
        logo_url=LOGO, primary_color=BRAND,
        blocks=[
            L.hero(where, eyebrow="Assigned to you", status="Open · SR-2026-0184",
                   step=0, dates=DATES[:1]),
            L.fields([("Request", "SR-2026-0184 - Pothole"), ("Status", "Open"),
                      ("Department", "Public Works"), ("Assigned by", "J. Moreno")]),
            L.button("View request in the staff dashboard", STAFF_LINK),
        ],
        footer_lines=[f"You're receiving this because you're staff at {TOWN}."])))

    out.append(("staff-invite", "Staff: account invite", T.build_staff_invite_email(
        township_name=TOWN, logo_url=LOGO, primary_color=BRAND,
        invitee_email="dalvarez@example.gov", invitee_name="Dana Alvarez", role="staff",
        department_names=["Public Works"], invited_by="J. Moreno",
        provider_name="Microsoft", origin=PORTAL)))

    out.append(("staff-weekly-digest", "Staff: weekly digest", L.build_email(
        subject=f"Weekly digest: 12 open requests - {TOWN} 311", township_name=TOWN,
        logo_url=LOGO, primary_color=BRAND,
        preheader="9 open, 3 in progress, 6 new and 8 closed this week",
        blocks=[
            L.hero("12 open requests", eyebrow="Weekly digest · All departments"),
            L.stats([("Open", 9), ("In progress", 3), ("Open 7+ days", 2),
                     ("New this week", 6), ("Closed this week", 8)]),
            L.heading("Oldest open requests", 2),
            L.table(["ID", "Category", "Status", "Age"], [
                ["SR-2026-0102", "Streetlight out", "Open", "23 days"],
                ["SR-2026-0119", "Illegal dumping", "In progress", "16 days"],
                ["SR-2026-0140", "Pothole", "Open", "9 days"],
            ]),
            L.button("View all requests", f"{PORTAL}/staff"),
        ],
        footer_lines=[f"You're receiving this because you're staff at {TOWN}.",
                      f"Manage notification preferences: {PORTAL}/staff#notifications"])))

    out.append(("admin-health-escalation", "Admin: proactive health alert", L.build_email(
        subject=f"[Critical] {TOWN} - 2 system check(s) need attention",
        township_name=TOWN, logo_url=LOGO, primary_color=BRAND,
        blocks=[
            L.hero("Critical: system needs attention", eyebrow="System health"),
            L.paragraph("Each check below has crossed its alert threshold. "
                        "The condition observed and the action for it are "
                        "stated on each one."),
            L.callout("Disk is 94% full. Free space or extend the volume.",
                      "critical", title="CRITICAL - Disk space"),
            L.callout("Geocoding quota is 88% consumed with 9 days left in the "
                      "billing period. Raise the cap or reduce lookups.",
                      "warning", title="WARNING - Geocoding quota"),
            L.paragraph("Full detail, and the restart and maintenance actions, are in "
                        "Admin Console under System Health.", muted=True),
        ],
        footer_lines=["Proactive health alert. Sent to administrators only."])))

    # Road data alerts, through their real builder. Each alert is one email.
    from app.services.road_alerts import RoadChanges, build_alerts
    road_alerts = build_alerts(
        changes=RoadChanges(added=["Heron Way", "Osprey Court"], removed=[],
                            previous_count=812, current_count=814),
        consecutive_failures=0, last_error=None,
        newly_broken_rules=["Elm Street"], township=TOWN)
    road_alerts += build_alerts(changes=None, consecutive_failures=4,
                                last_error="503 Service Unavailable from the county road service",
                                newly_broken_rules=[], township=TOWN)
    tone_for = {"error": "critical", "warning": "warning", "info": "info"}
    for i, alert in enumerate(road_alerts):
        paragraphs = [p.strip() for p in alert.body.split("\n\n") if p.strip()]
        out.append((f"admin-road-alert-{i + 1}", f"Admin: road data ({alert.severity})", L.build_email(
            subject=alert.subject, township_name=TOWN, logo_url=LOGO, primary_color=BRAND,
            preheader=paragraphs[0][:120] if paragraphs else "",
            blocks=([L.hero(alert.subject, eyebrow="Road data check"),
                     L.callout(paragraphs[0] if paragraphs else alert.subject,
                               tone_for.get(alert.severity, "info"),
                               title=f"{alert.severity.upper()} - Road data")]
                    + [L.paragraph(p) for p in paragraphs[1:]]),
            footer_lines=["Road data check. Sent to administrators only."])))

    # Upgrades, through their real composer.
    try:
        from types import SimpleNamespace
        from app.services import upgrades as U
        req = SimpleNamespace(id=7, action="upgrade", target_tag="v1.9.0",
                              requested_by="J. Moreno", reason="Monthly update",
                              scheduled_for=None, allow_destructive=False,
                              status=U.SUCCEEDED, outcome_summary="Upgraded to 1.9.0; health checks passed.")
        subject, blocks = U.compose_email("finished", req, town=TOWN, L=L)
        out.append(("admin-upgrade", "Admin: upgrade finished", L.build_email(
            subject=subject, township_name=TOWN, blocks=blocks, logo_url=LOGO, primary_color=BRAND)))
    except Exception as exc:  # pragma: no cover - preview convenience only
        print(f"  (skipped upgrade email: {exc})")

    # The connector digest composes its own text half, so it is previewed
    # through its real entry point rather than rebuilt here.
    try:
        from app.services import connector_alerts as CA

        class _H:
            def __init__(self, connector, status, last_error=None):
                self.connector, self.status, self.last_error = connector, status, last_error
                self.last_success_at = None
                self.consecutive_failures = 4
                self.alert_level = self.alert_sent_at = None
                self.alert_muted_until = self.alert_muted_level = None

            def summary(self):
                return self.status

        now = datetime.now(timezone.utc)
        plan = CA.plan([_H("maps", "down", "ArcGIS: 498 Invalid token"),
                        _H("email", "down", "535 Authentication credentials invalid"),
                        _H("sms", "failing", "429 Too Many Requests")], now=now)
        out.append(("admin-connector-digest", "Admin: connector alert digest",
                    CA.compose(plan, town=TOWN, settings_url=f"{PORTAL}/admin#integrations",
                               now=now, logo_url=LOGO, primary_color=BRAND)))
    except Exception as exc:  # pragma: no cover - preview convenience only
        print(f"  (skipped connector digest: {exc})")

    try:
        back = _H("maps", "ok")
        back.alerted_level, back.alerted_at = "broken", now
        recovered = CA.plan([back], now=now)
    except Exception:
        recovered = []
    if recovered:
        out.append(("admin-connector-recovered", "Admin: services working again",
                    CA.compose(recovered, town=TOWN, settings_url=f"{PORTAL}/admin#integrations",
                               now=now, logo_url=LOGO, primary_color=BRAND)))

    out.append(("legacy-confirmation", "Legacy: unbranded confirmation", L.build_email(
        subject="Request #SR-2026-0184 received", township_name="311",
        blocks=[
            L.heading("Your request has been received", 2),
            L.fields([("Request ID", "#SR-2026-0184")]),
            L.paragraph("You can track the status of your request using this ID."),
        ],
        footer_lines=["We appreciate your help in making our community better."])))

    # ---------------------------------------------------------------
    # Two renders that exist to be *checked*, not to be sent.
    # ---------------------------------------------------------------

    # Text expansion. German and Finnish run 30-40% longer than English, and
    # the failure that costs is silent: a button label that overflows the
    # column, a stat label clipped to "Offene Anfrag", a table header that
    # pushes the table past 600px. These strings are 40-60% longer than the
    # English they stand in for, so the previews show whether the layout
    # holds before a translated deployment finds out.
    out.append(("expansion-stress-de", "Diagnostic: German-length strings (+40%)",
                L.build_email(
                    subject="Wochenbericht: 12 offene Serviceanfragen",
                    township_name="Gemeindeverwaltung Maple Ridge",
                    logo_url=LOGO, primary_color=BRAND,
                    tagline="311-Bürgerserviceportal",
                    preheader="9 offen, 3 in Bearbeitung, 2 überfällig",
                    blocks=[
                        L.heading("Wochenübersicht der offenen Serviceanfragen", 2),
                        L.lede("Zwei Serviceanfragen sind seit mehr als sieben "
                               "Tagen offen."),
                        L.status_panel("Aktueller Bearbeitungsstand",
                                       "In Bearbeitung durch das Straßenbauamt", "info"),
                        L.stats([("Offene Anfragen", 9),
                                 ("In Bearbeitung befindlich", 3),
                                 ("Offen seit 7+ Tagen", 2),
                                 ("Diese Woche abgeschlossen", 14)]),
                        L.fields([
                            ("Anfragenummer", "SR-2026-0184"),
                            ("Zuständigkeitsbereich", "Straßenunterhaltung und Winterdienst"),
                            ("Straßenbezeichnung", "Brückenstraße 120, Gemeinde Maple Ridge"),
                        ]),
                        L.table(["Anfragenummer", "Kategorie", "Bearbeitungsstand", "Alter"], [
                            ["SR-2026-0102", "Straßenbeleuchtung ausgefallen", "offen", "23 T"],
                            ["SR-2026-0119", "Unerlaubte Abfallentsorgung", "in Bearbeitung", "16 T"],
                        ]),
                        L.callout("Die Straßendaten konnten seit vier aufeinanderfolgenden "
                                  "Versuchen nicht aktualisiert werden.", "warning",
                                  title="Warnung - Straßendatenaktualisierung"),
                        L.button("Alle offenen Serviceanfragen im Mitarbeiterbereich anzeigen",
                                 f"{PORTAL}/staff"),
                        L.link("Benachrichtigungseinstellungen verwalten",
                               f"{PORTAL}/staff#notifications"),
                    ],
                    footer_lines=["Sie erhalten diese Nachricht, weil Sie Mitarbeiterin "
                                  "oder Mitarbeiter der Gemeindeverwaltung sind."],
                    no_reply_note="Bitte antworten Sie nicht direkt auf diese E-Mail.")))

    # Right-to-left. The app offers Arabic in its language picker, so this is a
    # real path: alignment, list indents and the callout keyline all have to
    # mirror, not just the `dir` attribute.
    out.append(("resident-confirmation-ar", "Diagnostic: Arabic (right-to-left)",
                T.build_confirmation_email(
                    township_name=TOWN, logo_url=LOGO, primary_color=BRAND,
                    request_id="SR-2026-0186", service_name="حفرة في الطريق",
                    description="حفرة كبيرة في المسار الشرقي بعد الجسر مباشرة.",
                    address="١٢٠ شارع الجسر", portal_url=PORTAL, language="ar")))

    return out


INDEX_CSS = """
body { font-family: -apple-system, Segoe UI, Roboto, sans-serif; margin: 2rem auto;
       max-width: 46rem; line-height: 1.6; }
li { margin-bottom: .4rem; }
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="/tmp/email-preview", help="output directory")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    rows = []
    for slug, name, message in samples():
        html_path = os.path.join(args.out, f"{slug}.html")
        text_path = os.path.join(args.out, f"{slug}.txt")
        with open(html_path, "w", encoding="utf-8") as fh:
            fh.write(message["html"])
        with open(text_path, "w", encoding="utf-8") as fh:
            fh.write(message["text"])
        rows.append(f'<li><a href="{slug}.html">{name}</a> '
                    f'&mdash; <code>{message["subject"]}</code> '
                    f'(<a href="{slug}.txt">text part</a>)</li>')
        print(f"  {slug}")

    with open(os.path.join(args.out, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(f"<!doctype html><meta charset=utf-8><title>Email previews</title>"
                 f"<style>{INDEX_CSS}</style>"
                 f"<h1>Outbound email previews</h1>"
                 f"<p>Flip your OS or DevTools to dark mode and re-check every one of "
                 f"these. Each HTML file is paired with the exact plain-text "
                 f"alternative that ships in the same message.</p>"
                 f"<ul>{''.join(rows)}</ul>")
    print(f"\nWrote {len(rows)} emails to {args.out}. Open {args.out}/index.html")
    return 0


if __name__ == "__main__":
    sys.exit(main())
