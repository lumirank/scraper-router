#!/usr/bin/env bash
# Checks a project version and prints its section of CHANGELOG.md.
# Usage: release_notes.sh VERSION
set -euo pipefail

version="$1"

fail() { echo "::error::$1" >&2; exit 1; }

[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-rc\.[0-9]+)?$ ]] \
  || fail "Version '$version' must look like 0.3.0 or 0.3.0-rc.1"

[ -f CHANGELOG.md ] || fail "CHANGELOG.md is missing"

# Section: from "## VERSION" to the next "## " heading.
notes="$(awk -v v="$version" '/^## /{on = ($2 == v); next} on' CHANGELOG.md)"
[[ "$notes" =~ [^[:space:]] ]] || fail "CHANGELOG.md has no notes under '## $version'"

printf '%s\n' "$notes"
