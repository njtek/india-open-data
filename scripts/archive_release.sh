#!/usr/bin/env bash
# Put a folder's files on a GitHub release as one new zip, so they are kept off the data branch.
#
#   scripts/archive_release.sh PREFIX DIR
#
# The release is `rbi-list-pages-<year>`; the asset is `<PREFIX>_<UTC time>.zip`, one per run. A run never
# replaces or deletes an earlier asset, so nothing is lost if an upload fails halfway. Used for the old copies of
# RBI's list pages (`indiaopendata/prune.py`). Does nothing if DIR is missing or empty. Needs `gh` and GITHUB_TOKEN.
set -euo pipefail
prefix="$1"; dir="$2"
if [ ! -d "$dir" ] || [ -z "$(find "$dir" -type f -print -quit)" ]; then
  echo "Nothing to archive."
  exit 0
fi
tag="rbi-list-pages-$(date -u +%Y)"
if ! gh release view "$tag" >/dev/null 2>&1; then
  gh release create "$tag" --title "RBI list pages $(date -u +%Y): earlier copies" --latest=false \
    --notes "Earlier copies of RBI's list pages, byte for byte as RBI served them, one zip per dataset and run. The data branch keeps the newest copy of each. Each zip's entries-*.jsonl says which page each file is (cache folder, url, fetched_at, sha256). Source: Reserve Bank of India (https://www.rbi.org.in)."
fi
name="${prefix}_$(date -u +%Y%m%dT%H%M%SZ).zip"
work="$(mktemp -d)"
(cd "$dir" && zip -q -X -r "$work/$name" .)
gh release upload "$tag" "$work/$name"
echo "Archived $(find "$dir" -type f | wc -l) files to $tag/$name."
