#!/usr/bin/env bash
# Add this run's new CAG documents to the `cag-states-raw` release, one zip per state, tab and fiscal year.
#
#   scripts/cag_raw_release.sh RAW_DIR
#
# RAW_DIR holds <state>/<tab>/<fiscal year>/<file>. Each folder's files are merged into the zip already on
# the release (downloaded first), so files from earlier runs are kept. Needs `gh` and GITHUB_TOKEN.
set -euo pipefail
raw="$1"
tag="cag-states-raw"
[ -d "$raw" ] || { echo "No new documents."; exit 0; }
if ! gh release view "$tag" >/dev/null 2>&1; then
  gh release create "$tag" --title "CAG state accounts: source files" --latest=false \
    --notes "CAG's State Accounts Report documents as CAG served them, one zip per state, tab and fiscal year. Index: cag-states/documents.jsonl on the data branch. Source: Comptroller and Auditor General of India (https://cag.gov.in)."
fi
work="$(mktemp -d)"
count=0
while IFS= read -r folder; do
  rel="${folder#"$raw"/}"
  IFS=/ read -r state tab year <<<"$rel"
  name="${tab}_${state}_${year}.zip"
  rm -rf "$work/files" "$work/$name"; mkdir -p "$work/files"
  if gh release download "$tag" -p "$name" -D "$work" >/dev/null 2>&1; then
    unzip -q -o "$work/$name" -d "$work/files"
    rm "$work/$name"
  fi
  cp "$folder"/* "$work/files/"
  (cd "$work/files" && zip -q -X -r "../$name" .)
  gh release upload "$tag" "$work/$name" --clobber
  count=$((count + 1))
done < <(find "$raw" -mindepth 3 -maxdepth 3 -type d | sort)
echo "Updated $count release assets."
