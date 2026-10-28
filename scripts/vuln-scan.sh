#!/usr/bin/env bash
# Scan container images for known vulnerabilities, and flag any that CISA
# lists as exploited in the wild.
#
#   scripts/vuln-scan.sh --running            every image a container on this host runs
#   scripts/vuln-scan.sh --compose            the images docker-compose.yml names
#   scripts/vuln-scan.sh IMAGE [IMAGE ...]    these images
#
# Options:  --out DIR   where the report goes (default ./vuln-scan-report)
#
# Why this exists: the CI scans cover our own code and the images we build.
# Nothing looked at the images a town actually runs -- including the ones we do
# not build (PostGIS, Redis, Caddy). That is how every town database sat on
# PostgreSQL 15.4, fifteen security releases behind, and how a certifi with a
# compromised certificate authority went unnoticed until someone read the news.
#
# Output: DIR/report.md (human summary) and DIR/<image>.json (Trivy's detail).
# Exit status: 0 nothing actionable; 2 a finding to act on -- a vulnerability
# on CISA's Known Exploited list, or a CRITICAL one with a fixed version
# available; 1 the scan itself failed. Findings with no fix yet are reported
# but do not fail, since nothing can be done about them today.
#
# Needs Docker. Trivy runs from a pinned image, so nothing is installed on the
# host. Contacts the Trivy vulnerability database and CISA's KEV feed only.
set -euo pipefail

TRIVY_IMAGE="${TRIVY_IMAGE:-aquasec/trivy:0.70.0@sha256:be1190afcb28352bfddc4ddeb71470835d16462af68d310f9f4bca710961a41e}"
KEV_URL="https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
OUT="./vuln-scan-report"
images=()

repo_root="$(cd "$(dirname "$0")/.." && pwd)"
while [ $# -gt 0 ]; do
  case "$1" in
    --out) OUT="$2"; shift 2 ;;
    --running) mapfile -t found < <(docker ps --format '{{.Image}}' | sort -u); images+=("${found[@]}"); shift ;;
    --compose)
      mapfile -t found < <(grep -hE '^\s+image:' "$repo_root/docker-compose.yml" \
        | sed -E 's/^\s+image:\s*//; s/\$\{[A-Z_]+:-([^}]+)\}/\1/' | sort -u)
      images+=("${found[@]}"); shift ;;
    -h|--help) sed -n '2,24p' "$0"; exit 0 ;;
    *) images+=("$1"); shift ;;
  esac
done
[ ${#images[@]} -gt 0 ] || { echo "No images to scan. See --help." >&2; exit 1; }

mkdir -p "$OUT"
cache="$OUT/.trivy-cache"; mkdir -p "$cache"

echo "Fetching CISA's Known Exploited Vulnerabilities list..."
if ! curl -fsSL --max-time 60 "$KEV_URL" -o "$OUT/kev.json"; then
  echo "Could not fetch the KEV list; exploited-in-the-wild matching is off for this run." >&2
  echo '{"vulnerabilities":[]}' > "$OUT/kev.json"
fi

status=0
for image in "${images[@]}"; do
  safe="$(echo "$image" | tr '/:@' '___')"
  echo "Scanning $image ..."
  # The socket lets Trivy read images that exist only on this host (local
  # builds); a registry image is pulled by Trivy itself when it is not.
  if ! docker run --rm -v /var/run/docker.sock:/var/run/docker.sock:ro -v "$(cd "$cache" && pwd)":/root/.cache/ \
      "$TRIVY_IMAGE" image --quiet --scanners vuln --format json --timeout 15m "$image" > "$OUT/$safe.json"; then
    echo "  scan failed" >&2; status=1; continue
  fi
done

python3 - "$OUT" "${images[@]}" <<'PY' || status=$?
import json, os, sys
out, images = sys.argv[1], sys.argv[2:]
kev = {v["cveID"]: v for v in json.load(open(os.path.join(out, "kev.json"))).get("vulnerabilities", [])}
lines = ["# Vulnerability scan", ""]
act = 0
for image in images:
    path = os.path.join(out, image.replace("/", "_").replace(":", "_").replace("@", "_") + ".json")
    if not os.path.exists(path) or not os.path.getsize(path):
        lines += [f"## {image}", "", "Scan failed.", ""]; continue
    data = json.load(open(path))
    rows, counts = [], {}
    for res in data.get("Results") or []:
        for v in res.get("Vulnerabilities") or []:
            sev = v.get("Severity", "UNKNOWN"); counts[sev] = counts.get(sev, 0) + 1
            exploited = v.get("VulnerabilityID") in kev
            fixed = v.get("FixedVersion") or ""
            if exploited or (sev == "CRITICAL" and fixed):
                rows.append((exploited, sev, v["VulnerabilityID"], v.get("PkgName", ""), v.get("InstalledVersion", ""), fixed or "no fix yet"))
    seen, uniq = set(), []
    for r in sorted(rows, key=lambda r: (not r[0], r[2])):
        if r[2:4] not in seen: seen.add(r[2:4]); uniq.append(r)
    act += len(uniq)
    summary = ", ".join(f"{counts[s]} {s.lower()}" for s in ("CRITICAL", "HIGH", "MEDIUM", "LOW") if counts.get(s)) or "none"
    os_info = data.get("Metadata", {}).get("OS") or {}
    lines += [f"## {image}", "", f"OS: {os_info.get('Family', '?')} {os_info.get('Name', '')}  ·  findings: {summary}", ""]
    if uniq:
        lines += ["| Act | Severity | ID | Package | Installed | Fixed in |", "|---|---|---|---|---|---|"]
        lines += [f"| {'EXPLOITED (CISA KEV)' if e else 'fix available'} | {s} | {i} | {p} | {iv} | {f} |" for e, s, i, p, iv, f in uniq]
        lines.append("")
    else:
        lines += ["Nothing to act on.", ""]
open(os.path.join(out, "report.md"), "w").write("\n".join(lines))
print("\n".join(lines))
sys.exit(2 if act else 0)
PY
exit $status
