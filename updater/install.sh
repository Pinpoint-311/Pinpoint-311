#!/usr/bin/env bash
#
# Install (or update, or remove) the Pinpoint 311 host updater in one step.
#
#   sudo updater/install.sh --instance /srv/pinpoint/springfield
#   sudo updater/install.sh --instance DIR --token-file /path/to/token   # connect the console too
#   sudo updater/install.sh --dry-run --instance DIR                     # show the plan, change nothing
#   sudo updater/install.sh --uninstall [--purge]
#
# Run it from a checkout of a tagged release. It shows everything it will do
# and asks before doing it. It downloads exactly two kinds of thing, both
# pinned: cosign (one release, checked against the SHA-256 below) and the
# updater's Python dependencies (requirements.lock, installed with
# --require-hashes). Re-running it is safe: it updates the install and adds or
# refreshes the instances you name.
set -euo pipefail

COSIGN_VERSION="v2.6.5"
declare -A COSIGN_SHA256=(
  [amd64]="c3b4f5410e608af03a5eb0aaac84a4313d8da131248e08ff1759ac70c79d1644"
  [arm64]="426193b4c5da4d4d643e822f48fe0cc8a476ca1782a272704831f5a0cef716d7"
)
SERVICE_USER="pinpoint-updater"
PREFIX="/opt/pinpoint-updater"
CONFIG_DIR="/etc/pinpoint-updater"
CONFIG="$CONFIG_DIR/instances.yml"
UNIT_DIR="/etc/systemd/system"
DROPIN_DIR="$UNIT_DIR/pinpoint-updater.service.d"
COSIGN_BIN="/usr/local/bin/cosign"
COSIGN_MARKER="$PREFIX/.cosign-installed-by-pinpoint"

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

INSTANCES=()
TOKEN_FILE=""
NAME=""
ASSUME_YES=0
DRY_RUN=0
UNINSTALL=0
PURGE=0

usage() { sed -n '3,15p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
say()   { printf '  %s\n' "$*"; }
step()  { printf '\n\033[1m%s\033[0m\n' "$*"; }
ok()    { printf '  \033[32mok\033[0m  %s\n' "$*"; }
die()   { printf '\n\033[31mstopped:\033[0m %s\n' "$*" >&2; exit 1; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --instance)   INSTANCES+=("$(realpath -e "${2:?--instance needs a directory}")"); shift 2 ;;
    --token-file) TOKEN_FILE="$(realpath -e "${2:?--token-file needs a file}")"; shift 2 ;;
    --name)       NAME="${2:?--name needs a value}"; shift 2 ;;
    --yes|-y)     ASSUME_YES=1; shift ;;
    --dry-run)    DRY_RUN=1; shift ;;
    --uninstall)  UNINSTALL=1; shift ;;
    --purge)      PURGE=1; shift ;;
    -h|--help)    usage 0 ;;
    *)            printf 'unknown option: %s\n\n' "$1" >&2; usage 2 ;;
  esac
done
[[ -n "$TOKEN_FILE" && ${#INSTANCES[@]} -ne 1 ]] && die "--token-file goes with exactly one --instance."
[[ -n "$NAME" && ${#INSTANCES[@]} -ne 1 ]] && die "--name goes with exactly one --instance."

confirm() {
  [[ $DRY_RUN -eq 1 ]] && { printf '\nDry run: nothing was changed.\n'; exit 0; }
  [[ $ASSUME_YES -eq 1 ]] && return 0
  [[ -t 0 ]] || die "not a terminal; re-run with --yes to proceed without the prompt."
  read -r -p $'\nProceed? [y/N] ' answer
  [[ "$answer" =~ ^[Yy] ]] || die "nothing changed."
}

# Every directory from / down to $1 must be traversable by the service user.
# Before the user exists, a directory without "others may enter" counts.
parents_needing_x() {
  local d="$1" out=()
  while [[ "$d" != "/" ]]; do
    d="$(dirname "$d")"
    if id "$SERVICE_USER" &>/dev/null; then
      sudo -u "$SERVICE_USER" test -x "$d" 2>/dev/null || out+=("$d")
    else
      [[ "$(stat -c %A "$d")" == *x ]] || out+=("$d")
    fi
  done
  printf '%s\n' "${out[@]}"
}

# --------------------------------------------------------------------- uninstall
if [[ $UNINSTALL -eq 1 ]]; then
  [[ $EUID -eq 0 ]] || die "run as root (sudo)."
  step "This will remove the Pinpoint 311 host updater:"
  say "stop and remove pinpoint-updater.timer and .service, and the drop-in"
  say "remove $PREFIX and /usr/local/bin/pinpoint-updater"
  [[ -f "$COSIGN_MARKER" ]] && say "remove $COSIGN_BIN (this installer put it there)"
  say "remove the $SERVICE_USER user and its access to instance directories"
  if [[ $PURGE -eq 1 ]]; then say "delete $CONFIG_DIR, /var/log/pinpoint-updater and /var/lib/pinpoint-updater"
  else say "keep $CONFIG_DIR and the logs (add --purge to delete them)"; fi
  say "running instances are not touched"
  confirm
  systemctl disable --now pinpoint-updater.timer 2>/dev/null || true
  rm -f "$UNIT_DIR/pinpoint-updater.timer" "$UNIT_DIR/pinpoint-updater.service"
  rm -rf "$DROPIN_DIR"
  systemctl daemon-reload
  if [[ -f "$CONFIG" && -x "$PREFIX/venv/bin/python" ]]; then
    # "D dir": an instance (its files too); "P dir": a parent given traverse only.
    while read -r kind d; do
      if [[ "$kind" == D ]]; then setfacl -R -x "u:$SERVICE_USER" "$d" 2>/dev/null || true
      else setfacl -x "u:$SERVICE_USER" "$d" 2>/dev/null || true; fi
    done < <("$PREFIX/venv/bin/python" - "$CONFIG" <<'PY'
import sys, yaml
from pathlib import Path
for i in (yaml.safe_load(open(sys.argv[1])) or {}).get("instances", {}).values():
    print("D", i["dir"])
    for p in Path(i["dir"]).parents:
        if str(p) != "/":
            print("P", p)
PY
)
  fi
  [[ -f "$COSIGN_MARKER" ]] && rm -f "$COSIGN_BIN"
  rm -rf "$PREFIX" /usr/local/bin/pinpoint-updater
  id "$SERVICE_USER" &>/dev/null && userdel "$SERVICE_USER"
  [[ $PURGE -eq 1 ]] && rm -rf "$CONFIG_DIR" /var/log/pinpoint-updater /var/lib/pinpoint-updater
  ok "removed"
  exit 0
fi

# --------------------------------------------------------------------- checks
step "Checking this host"
[[ $EUID -eq 0 ]] || die "run as root (sudo): the updater gets its own system user and a systemd unit."
[[ "$(uname -s)" == "Linux" ]] || die "Linux only."
command -v systemctl >/dev/null || die "systemd is required."
command -v docker >/dev/null && docker info >/dev/null 2>&1 || die "Docker is not installed or not running."
case "$(uname -m)" in
  x86_64|amd64)  ARCH=amd64 ;;
  aarch64|arm64) ARCH=arm64 ;;
  *) die "unsupported CPU architecture $(uname -m)." ;;
esac
PY="$(command -v python3 || true)"
[[ -n "$PY" ]] || die "python3 is required (3.11 or newer)."
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || die "python3 is $("$PY" -V 2>&1); 3.11 or newer is required."
"$PY" -m venv --help >/dev/null 2>&1 || die "python3 venv is missing (Debian/Ubuntu: apt install python3-venv)."
[[ ${#INSTANCES[@]} -eq 0 ]] || command -v setfacl >/dev/null || die "setfacl is missing (Debian/Ubuntu: apt install acl)."
[[ -f "$HERE/requirements.lock" && -f "$HERE/pyproject.toml" ]] || die "run this from a Pinpoint 311 checkout (updater/install.sh)."
ok "$(uname -m), $("$PY" -V), $(docker --version | cut -d, -f1), systemd"

for d in "${INSTANCES[@]}"; do
  [[ -f "$d/release.lock" ]] || die "$d has no release.lock. The updater manages instances that run from release images; see docs/RELEASES.md."
done

# --------------------------------------------------------------------- plan
have_cosign=0
if [[ -x "$COSIGN_BIN" ]] && "$COSIGN_BIN" version 2>/dev/null | grep -q "GitVersion:[[:space:]]*$COSIGN_VERSION"; then have_cosign=1; fi

step "Plan"
if [[ $have_cosign -eq 1 ]]; then say "cosign $COSIGN_VERSION: already installed"
else say "install cosign $COSIGN_VERSION ($ARCH) to $COSIGN_BIN, after checking its SHA-256"; fi
id "$SERVICE_USER" &>/dev/null && say "system user $SERVICE_USER: exists" \
  || say "create system user $SERVICE_USER (no login, no home) and add it to the docker group"
say "install the updater into $PREFIX/venv from this checkout; dependencies from requirements.lock, hash-checked"
say "install pinpoint-updater.service and .timer (a pass every minute; it only runs upgrades an admin requested)"
for d in "${INSTANCES[@]}"; do
  say "instance $d:"
  say "  record it in $CONFIG (detected from its running containers)"
  say "  let $SERVICE_USER write that directory and release.lock (ACL), and read its env and compose files"
  while read -r p; do [[ -n "$p" ]] && say "  let $SERVICE_USER pass through $p (ACL, traverse only)"; done < <(parents_needing_x "$d")
  if [[ -n "$TOKEN_FILE" ]]; then say "  connect the console with the token in $TOKEN_FILE (copied to $d/updater.token, mode 600)"
  elif [[ -t 0 && $ASSUME_YES -eq 0 ]]; then say "  ask for the console token (optional)"
  else say "  no console token: upgrades from the command line only"; fi
done
[[ ${#INSTANCES[@]} -eq 0 ]] && say "no --instance given: install only; add one later with --instance DIR"
say "then run pinpoint-updater doctor"
confirm

# --------------------------------------------------------------------- do it
step "Installing"
if [[ $have_cosign -eq 0 ]]; then
  tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
  curl -fsSL --proto '=https' --tlsv1.2 -o "$tmp/cosign" \
    "https://github.com/sigstore/cosign/releases/download/$COSIGN_VERSION/cosign-linux-$ARCH"
  echo "${COSIGN_SHA256[$ARCH]}  $tmp/cosign" | sha256sum -c --quiet - \
    || die "the downloaded cosign does not match its pinned SHA-256. Nothing was installed."
  install -m 0755 -o root -g root "$tmp/cosign" "$COSIGN_BIN"
  mkdir -p "$PREFIX"; touch "$COSIGN_MARKER"
  ok "cosign $COSIGN_VERSION (SHA-256 verified)"
fi

if ! id "$SERVICE_USER" &>/dev/null; then
  useradd --system --home-dir /var/lib/pinpoint-updater --no-create-home --shell /usr/sbin/nologin "$SERVICE_USER"
fi
usermod -aG docker "$SERVICE_USER"
ok "user $SERVICE_USER (docker group)"

# Each install gets its own virtualenv; $PREFIX/venv is a symlink swapped in
# one step, so a failed install leaves the working one in place.
venv="$PREFIX/venv-$(date +%Y%m%d%H%M%S)"
mkdir -p "$PREFIX"
"$PY" -m venv "$venv"
"$venv/bin/pip" install --quiet --disable-pip-version-check --require-hashes -r "$HERE/requirements.lock"
# Built from a copy, so nothing is written into the checkout.
build="$(mktemp -d)"
cp -r "$HERE/pyproject.toml" "$HERE/README.md" "$HERE/pinpoint_updater" "$build/"
"$venv/bin/pip" install --quiet --disable-pip-version-check --no-deps --no-build-isolation "$build"
rm -rf "$build"
[[ -d "$PREFIX/venv" && ! -L "$PREFIX/venv" ]] && rm -rf "$PREFIX/venv"
ln -sfn "$venv" "$PREFIX/venv.tmp" && mv -T "$PREFIX/venv.tmp" "$PREFIX/venv"
find "$PREFIX" -maxdepth 1 -name 'venv-*' -type d ! -path "$venv" -exec rm -rf {} +
install -m 0644 "$HERE/README.md" "$PREFIX/README.md"
ln -sf "$PREFIX/venv/bin/pinpoint-updater" /usr/local/bin/pinpoint-updater
ok "pinpoint-updater $("$PREFIX/venv/bin/pinpoint-updater" --version | awk '{print $2}')"

install -d -m 0750 -o root -g "$SERVICE_USER" "$CONFIG_DIR"
install -m 0644 "$HERE/deploy/pinpoint-updater.service" "$UNIT_DIR/pinpoint-updater.service"
install -m 0644 "$HERE/deploy/pinpoint-updater.timer" "$UNIT_DIR/pinpoint-updater.timer"
ok "systemd units"

for d in "${INSTANCES[@]}"; do
  setfacl -m "u:$SERVICE_USER:rwx" "$d"
  setfacl -m "u:$SERVICE_USER:rw" "$d/release.lock"
  while read -r p; do [[ -n "$p" ]] && setfacl -m "u:$SERVICE_USER:x" "$p"; done < <(parents_needing_x "$d")

  token_arg=()
  token_src="$TOKEN_FILE"
  if [[ -z "$token_src" && -t 0 && $ASSUME_YES -eq 0 ]]; then
    printf '\n  Console token for %s (Admin Console > Version Control > Updater connection\n  > Create token). Paste it, or press Enter to skip: ' "$d"
    read -r -s token; echo
    if [[ -n "$token" ]]; then token_src="$(mktemp)"; printf '%s\n' "$token" > "$token_src"; unset token; fi
  fi
  if [[ -n "$token_src" ]]; then
    install -m 0600 -o "$SERVICE_USER" -g "$SERVICE_USER" "$token_src" "$d/updater.token"
    [[ "$token_src" != "$TOKEN_FILE" ]] && rm -f "$token_src"
    token_arg=(--token-file updater.token)
  fi
  name_arg=(); [[ -n "$NAME" ]] && name_arg=(--name "$NAME")
  "$PREFIX/venv/bin/pinpoint-updater" --config "$CONFIG" add-instance "$d" --write "${name_arg[@]}" "${token_arg[@]}" >/dev/null
  # It reads the env file and compose files the instance uses.
  "$PREFIX/venv/bin/python" - "$CONFIG" "$d" <<'PY' | while read -r f; do setfacl -m "u:$SERVICE_USER:r" "$f"; done
import sys, yaml
from pathlib import Path
cfg = yaml.safe_load(open(sys.argv[1]))
for i in cfg["instances"].values():
    if i["dir"] != sys.argv[2]:
        continue
    base = Path(i["dir"])
    for f in [i["env_file"], *i["compose"]]:
        p = Path(f)
        print(p if p.is_absolute() else base / p)
PY
  ok "instance $d"
done

systemctl daemon-reload
if [[ -f "$CONFIG" ]]; then
  systemctl enable --now pinpoint-updater.timer >/dev/null
  ok "pinpoint-updater.timer enabled"
fi

step "Checking the result"
if [[ -f "$CONFIG" ]]; then
  sudo -u "$SERVICE_USER" "$PREFIX/venv/bin/pinpoint-updater" --config "$CONFIG" doctor || true
else
  say "no instances yet: sudo $0 --instance DIR"
fi
printf '\nDone. Log: journalctl -u pinpoint-updater  ·  Status: sudo -u %s pinpoint-updater status <instance>\n' "$SERVICE_USER"
