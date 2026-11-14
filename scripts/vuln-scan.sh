#!/usr/bin/env bash
# Scan container images for known vulnerabilities, and flag any that CISA
# lists as exploited in the wild.
#
#   scripts/vuln-scan.sh --running            every image a container on this host runs
#   scripts/vuln-scan.sh --compose            the images docker-compose.yml names
#   scripts/vuln-scan.sh IMAGE [IMAGE ...]    these images
#
# Options:  --out DIR   where the report goes (default ./vuln-scan-report)
#           VULN_SCAN_CACHE=DIR  shared database cache (default ~/.cache/pinpoint-vuln-scan)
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
# host, and the scan itself adds no attack surface:
#
#   * No Docker socket. A container given the socket controls the host. Each
#     image is exported with `docker save` by this script, as the caller, and
#     Trivy reads the archive.
#   * No network while scanning. The vulnerability database is downloaded once
#     (outbound HTTPS to Trivy's registry, nothing inbound), then every scan
#     runs with --network none and --offline-scan.
#   * Locked-down containers: no capabilities, no privilege escalation, a
#     read-only root, an unprivileged user, short-lived.
#   * Nothing listens and nothing stays running. The archives live in a
#     private temporary directory and are deleted on exit.
#
# The only other connection is to CISA's KEV feed, over HTTPS.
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
# One database for every run (about 1.6 GB). Kept inside each report folder,
# it was copied anew per scan and filled the disk of a host scanned daily.
# Set VULN_SCAN_CACHE to put it elsewhere.
cache="${VULN_SCAN_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/pinpoint-vuln-scan}"; mkdir -p "$cache"
cache="$(cd "$cache" && pwd)"
work="$(mktemp -d)"; chmod 700 "$work"
trap 'rm -rf "$work"' EXIT
# The same restrictions on every Trivy run.
locked=(--rm --cap-drop ALL --security-opt no-new-privileges --read-only
        --tmpfs /tmp:rw,noexec,nosuid,size=512m --user "$(id -u):$(id -g)"
        -e HOME=/tmp -v "$cache":/cache)

echo "Downloading the vulnerability database..."
docker run "${locked[@]}" "$TRIVY_IMAGE" image --quiet --cache-dir /cache --download-db-only

echo "Fetching CISA's Known Exploited Vulnerabilities list..."
if ! curl -fsSL --max-time 60 "$KEV_URL" -o "$OUT/kev.json"; then
  echo "Could not fetch the KEV list; exploited-in-the-wild matching is off for this run." >&2
  echo '{"vulnerabilities":[]}' > "$OUT/kev.json"
fi

status=0
for image in "${images[@]}"; do
  safe="$(echo "$image" | tr '/:@' '___')"
  echo "Scanning $image ..."
  # A registry image not on this host is pulled by Docker, as for any deploy.
  docker image inspect "$image" >/dev/null 2>&1 || docker pull -q "$image" >/dev/null || { echo "  pull failed" >&2; status=1; continue; }
  docker save "$image" -o "$work/image.tar" || { echo "  export failed" >&2; status=1; continue; }
  chmod 644 "$work/image.tar"
  if ! docker run "${locked[@]}" --network none -v "$work/image.tar":/scan/image.tar:ro \
      "$TRIVY_IMAGE" image --quiet --cache-dir /cache --skip-db-update --skip-java-db-update --offline-scan \
      --cache-backend memory --scanners vuln --format json --timeout 15m --input /scan/image.tar > "$OUT/$safe.json"; then
    echo "  scan failed" >&2; status=1
  fi
  rm -f "$work/image.tar"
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
