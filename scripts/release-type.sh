#!/usr/bin/env bash
#
# Print a release's type, read from its annotated tag's message:
#
#   git tag -a v1.9.1 -m "Release-Type: critical-security"
#
# (or the Message box when creating a tag in GitLab or GitHub). One of
#
#   features            new features
#   fixes               bug fixes
#   security            a security fix; admins are emailed
#   critical-security   a critical security fix; admins are emailed
#
# Both release pipelines stamp it into the signed images
# (org.pinpoint311.app.release_type) and the release notes. A release tag
# (vX.Y.Z) without a valid type fails here, before anything is built; a
# pre-release (vX.Y.Z-rcN) may leave it out.
#
#   scripts/release-type.sh v1.9.1          # reads the tag from git
#   scripts/release-type.sh --notes v1.9.1  # the release-notes line instead
#   RELEASE_TAG_MESSAGE="..." scripts/release-type.sh v1.9.1
set -euo pipefail

NOTES=0
[[ "${1:-}" == --notes ]] && { NOTES=1; shift; }
TAG="${1:?usage: scripts/release-type.sh [--notes] <tag>}"
TYPES="features fixes security critical-security"

message="${RELEASE_TAG_MESSAGE:-}"
if [[ -z "$message" ]]; then
  # CI checkouts can turn an annotated tag into a plain ref; fetch the real one.
  if [[ "$(git cat-file -t "refs/tags/$TAG" 2>/dev/null)" != tag ]]; then
    git fetch --quiet --force origin "refs/tags/$TAG:refs/tags/$TAG" 2>/dev/null || true
  fi
  if [[ "$(git cat-file -t "refs/tags/$TAG" 2>/dev/null)" == tag ]]; then
    message="$(git for-each-ref "refs/tags/$TAG" --format='%(contents)')"
  fi
fi

type="$(printf '%s\n' "$message" | sed -n 's/^[[:space:]]*[Rr]elease-[Tt]ype:[[:space:]]*\([A-Za-z-]*\)[[:space:]]*$/\1/p' | head -n1 | tr 'A-Z' 'a-z')"

if [[ -z "$type" ]]; then
  if [[ "$TAG" == *-* ]]; then
    exit 0   # a pre-release: no type is fine
  fi
  cat >&2 <<EOF
$TAG has no release type. Delete the tag and create it again with one line in
its message, for example:

  git tag -d $TAG && git push origin :refs/tags/$TAG
  git tag -a $TAG -m "Release-Type: fixes"
  git push origin $TAG

Types: $TYPES
EOF
  exit 1
fi
for t in $TYPES; do
  if [[ "$type" == "$t" ]]; then
    if [[ $NOTES -eq 1 ]]; then
      case "$type" in
        features) words="New features" ;;
        fixes) words="Fixes" ;;
        security) words="Security fix" ;;
        critical-security) words="Critical security fix" ;;
      esac
      printf '**Release type: %s**\n' "$words"
    else
      printf '%s\n' "$type"
    fi
    exit 0
  fi
done
printf '%s: unknown release type %q. Use one of: %s\n' "$TAG" "$type" "$TYPES" >&2
exit 1
