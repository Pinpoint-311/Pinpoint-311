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
# Root runs Python below: never with a writable current directory on its path
# (python -m / python - put it first), and with the files it creates readable
# by the service user even under a hardened umask such as 027.
cd /
umask 022
# pip as root: hash-checked wheels only, no config files, no PIP_* variables.
PIP_ENV=(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME=/root PIP_CONFIG_FILE=/dev/null)
PIP_OPTS=(--quiet --isolated --no-input --disable-pip-version-check)

# Temporary files (downloads, a pasted token, the build copy) go on exit, however it ends.
# A failed install also turns the timer back on if it was on.
CLEANUP=()
RESTART_TIMER=0
cleanup() {
  local f; for f in "${CLEANUP[@]}"; do rm -rf -- "$f"; done
  [[ $RESTART_TIMER -eq 1 ]] && systemctl start pinpoint-updater.timer 2>/dev/null || true
}
trap cleanup EXIT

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
      runuser -u "$SERVICE_USER" -- test -x "$d" 2>/dev/null || out+=("$d")
    else
      [[ "$(stat -c %A "$d")" == *x ]] || out+=("$d")
    fi
  done
  printf '%s\n' "${out[@]}"
}

# Root sets ACLs on these: refuse a symlink, which would point the grant elsewhere.
not_a_symlink() { [[ ! -L "$1" ]] || die "$1 is a symlink. The updater only accepts regular files here."; }

# Never swap or remove the install under a running pass: an upgrade can take
# a while and rolls back from this code.
stop_timer_or_wait() {
  systemctl is-active --quiet pinpoint-updater.timer 2>/dev/null && RESTART_TIMER=1
  systemctl stop pinpoint-updater.timer 2>/dev/null || true
  if systemctl is-active --quiet pinpoint-updater.service 2>/dev/null; then
    die "an updater pass is running right now (journalctl -u pinpoint-updater). Try again when it finishes."
  fi
}

# --------------------------------------------------------------------- uninstall
if [[ $UNINSTALL -eq 1 ]]; then
  [[ $EUID -eq 0 ]] || die "run as root (sudo)."
  step "This will remove the Pinpoint 311 host updater:"
  say "stop and remove pinpoint-updater.timer and .service, and the drop-in"
  say "remove $PREFIX and /usr/local/bin/pinpoint-updater"
  [[ -f "$COSIGN_MARKER" ]] && say "remove $COSIGN_BIN (this installer put it there)"
  say "remove the $SERVICE_USER user and its access to instance directories and files"
  say "delete each instance's updater.token (revoke it too: Admin Console > Version Control > Updater connection)"
  say "give release.lock back to the owner of its directory"
  if [[ $PURGE -eq 1 ]]; then say "delete $CONFIG_DIR, /var/log/pinpoint-updater and /var/lib/pinpoint-updater"
  else say "keep $CONFIG_DIR and the logs (add --purge to delete them)"; fi
  say "running instances are not touched"
  confirm
  stop_timer_or_wait
  RESTART_TIMER=0
  systemctl disable pinpoint-updater.timer 2>/dev/null || true
  rm -f "$UNIT_DIR/pinpoint-updater.timer" "$UNIT_DIR/pinpoint-updater.service" "$DROPIN_DIR/instances.conf"
  rmdir "$DROPIN_DIR" 2>/dev/null || true
  systemctl daemon-reload
  if [[ -f "$CONFIG" && -x "$PREFIX/venv/bin/python" ]]; then
    # D: an instance dir (and its files); P: a parent given traverse only;
    # F: an env or compose file; L: a file the updater owns that goes back to
    # the dir's owner; T: a token file to delete.
    while read -r kind d f; do
      case "$kind" in
        D) setfacl -R -x "u:$SERVICE_USER" "$d" 2>/dev/null || true ;;
        P|F) setfacl -x "u:$SERVICE_USER" "$d" 2>/dev/null || true ;;
        L) [[ -f "$f" && ! -L "$f" ]] && chown "$(stat -c %u:%g "$d")" "$f" || true ;;
        T) [[ ! -L "$f" ]] && rm -f -- "$f" || true ;;
      esac
    done < <("$PREFIX/venv/bin/python" -I - "$CONFIG" <<'PY'
import sys, yaml
from pathlib import Path
for i in (yaml.safe_load(open(sys.argv[1])) or {}).get("instances", {}).values():
    base = Path(i["dir"])
    at = lambda f: Path(f) if Path(f).is_absolute() else base / f
    print("D", base, "-")
    for p in base.parents:
        if str(p) != "/":
            print("P", p, "-")
    for f in [i["env_file"], *i["compose"]]:
        print("F", at(f), "-")
    for f in [i.get("lock_file", "release.lock"), ".pinpoint-updater.lock"]:
        print("L", base, at(f))
    if i.get("token_file"):
        print("T", base, at(i["token_file"]))
PY
)
  fi
  [[ -f "$COSIGN_MARKER" ]] && rm -f "$COSIGN_BIN"
  rm -rf "$PREFIX" /usr/local/bin/pinpoint-updater
  if id "$SERVICE_USER" &>/dev/null; then userdel "$SERVICE_USER"; fi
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
"$PY" -I -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || die "python3 is $("$PY" -V 2>&1); 3.11 or newer is required."
"$PY" -I -m venv --help >/dev/null 2>&1 || die "python3 venv is missing (Debian/Ubuntu: apt install python3-venv)."
[[ ${#INSTANCES[@]} -eq 0 ]] || command -v setfacl >/dev/null || die "setfacl is missing (Debian/Ubuntu: apt install acl)."
[[ -f "$HERE/requirements.lock" && -f "$HERE/pyproject.toml" ]] || die "run this from a Pinpoint 311 checkout (updater/install.sh)."
ok "$(uname -m), $("$PY" -V), $(docker --version | cut -d, -f1), systemd"

for d in "${INSTANCES[@]}"; do
  [[ -f "$d/release.lock" ]] || die "$d has no release.lock. The updater manages instances that run from release images; see docs/RELEASES.md."
  not_a_symlink "$d/release.lock"
done

# --------------------------------------------------------------------- plan
have_cosign=0
# Already there only if it is byte-for-byte the pinned release.
if [[ -f "$COSIGN_BIN" ]] && echo "${COSIGN_SHA256[$ARCH]}  $COSIGN_BIN" | sha256sum -c --quiet - &>/dev/null; then have_cosign=1; fi

step "Plan"
if [[ $have_cosign -eq 1 ]]; then say "cosign $COSIGN_VERSION: already installed"
elif [[ -e "$COSIGN_BIN" ]]; then say "replace the cosign at $COSIGN_BIN (not the pinned build) with $COSIGN_VERSION ($ARCH), after checking its SHA-256"
else say "install cosign $COSIGN_VERSION ($ARCH) to $COSIGN_BIN, after checking its SHA-256"; fi
id "$SERVICE_USER" &>/dev/null && say "system user $SERVICE_USER: exists, in the docker group" \
  || say "create system user $SERVICE_USER (no login, no home) and add it to the docker group"
say "  the docker group can run any container, which is as good as root on this host."
say "  That is what lets it swap images; only root and this user should be in it."
say "install the updater into $PREFIX/venv from this checkout; dependencies from requirements.lock, hash-checked"
say "install pinpoint-updater.service and .timer (a pass every minute; it only runs upgrades an admin requested)"
for d in "${INSTANCES[@]}"; do
  say "instance $d:"
  say "  record it in $CONFIG (detected from its running containers)"
  say "  let $SERVICE_USER write that directory (ACL; it writes release.lock and a lock file there),"
  say "  and read its env file (database password, SECRET_KEY) and compose files"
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
stop_timer_or_wait
if [[ $have_cosign -eq 0 ]]; then
  had_cosign=0; [[ -e "$COSIGN_BIN" ]] && had_cosign=1
  tmp="$(mktemp -d)"; CLEANUP+=("$tmp")
  curl -fsSL --proto '=https' --tlsv1.2 -o "$tmp/cosign" \
    "https://github.com/sigstore/cosign/releases/download/$COSIGN_VERSION/cosign-linux-$ARCH"
  echo "${COSIGN_SHA256[$ARCH]}  $tmp/cosign" | sha256sum -c --quiet - \
    || die "the downloaded cosign does not match its pinned SHA-256. Nothing was installed."
  install -m 0755 -o root -g root "$tmp/cosign" "$COSIGN_BIN"
  # Only one this installer added is removed again by --uninstall.
  mkdir -p "$PREFIX"; [[ $had_cosign -eq 0 ]] && touch "$COSIGN_MARKER"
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
"$PY" -I -m venv "$venv"
# Wheels only: an sdist would build with unpinned, unhashed build tools.
"${PIP_ENV[@]}" "$venv/bin/pip" install "${PIP_OPTS[@]}" --only-binary=:all: --require-hashes -r "$HERE/requirements.lock"
# Built from a copy, so nothing is written into the checkout; nothing fetched.
build="$(mktemp -d)"; CLEANUP+=("$build")
cp -r "$HERE/pyproject.toml" "$HERE/README.md" "$HERE/pinpoint_updater" "$build/"
"${PIP_ENV[@]}" "$venv/bin/pip" install "${PIP_OPTS[@]}" --no-index --no-deps --no-build-isolation "$build"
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
  not_a_symlink "$d/release.lock"
  setfacl -m "u:$SERVICE_USER:rwx" "$d"
  setfacl -m "u:$SERVICE_USER:rw" "$d/release.lock"
  while read -r p; do [[ -n "$p" ]] && setfacl -m "u:$SERVICE_USER:x" "$p"; done < <(parents_needing_x "$d")

  token_arg=()
  token_src="$TOKEN_FILE"
  if [[ -z "$token_src" && -t 0 && $ASSUME_YES -eq 0 ]]; then
    printf '\n  Console token for %s (Admin Console > Version Control > Updater connection\n  > Create token). Paste it, or press Enter to skip: ' "$d"
    read -r -s token; echo
    if [[ -n "$token" ]]; then token_src="$(mktemp)"; CLEANUP+=("$token_src"); printf '%s\n' "$token" > "$token_src"; unset token; fi
  fi
  if [[ -n "$token_src" ]]; then
    install -m 0600 -o "$SERVICE_USER" -g "$SERVICE_USER" "$token_src" "$d/updater.token"
    [[ "$token_src" != "$TOKEN_FILE" ]] && rm -f "$token_src"
    token_arg=(--token-file updater.token)
  fi
  name_arg=(); [[ -n "$NAME" ]] && name_arg=(--name "$NAME")
  "$PREFIX/venv/bin/pinpoint-updater" --config "$CONFIG" add-instance "$d" --write "${name_arg[@]}" "${token_arg[@]}" >/dev/null
  # It reads the env file and compose files the instance uses.
  "$PREFIX/venv/bin/python" -I - "$CONFIG" "$d" <<'PY' | while read -r f; do not_a_symlink "$f"; setfacl -m "u:$SERVICE_USER:r" "$f"; done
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
  RESTART_TIMER=0
  ok "pinpoint-updater.timer enabled"
fi

step "Checking the result"
if [[ -f "$CONFIG" ]]; then
  runuser -u "$SERVICE_USER" -- "$PREFIX/venv/bin/pinpoint-updater" --config "$CONFIG" doctor || true
else
  say "no instances yet: sudo $0 --instance DIR"
fi
[[ -n "$TOKEN_FILE" ]] && say "The token is now in each instance's updater.token; you can delete $TOKEN_FILE."
printf '\nDone. Log: journalctl -u pinpoint-updater  ·  Status: sudo -u %s pinpoint-updater status <instance>\n' "$SERVICE_USER"
