#!/usr/bin/env bash
# Copy the agent's refreshed reference files into the checkout, but only if they
# are what we expect: a modest number of small Markdown files and nothing else,
# with at most three technique files removed and the checkout's REFRESH.md kept.
# Usage: accept-refresh.sh <downloaded-artifact-dir> <references-dir>
set -euo pipefail

src="$1/references"
dest="$2"

[ -d "$src" ] || { echo "No references/ folder in the artifact." >&2; exit 1; }
for name in index.md sources.md retired.md; do
  [ -f "$src/$name" ] || { echo "The artifact has no $name." >&2; exit 1; }
done

unexpected=$(find "$src" -mindepth 1 ! -type d ! \( -type f -name '*.md' \) -print)
if [ -n "$unexpected" ]; then
  echo "Refusing: the refresh produced something other than Markdown files:" >&2
  echo "$unexpected" >&2
  exit 1
fi

outside=$(find "$src" -mindepth 1 -type d ! -path "$src/techniques" -print)
if [ -n "$outside" ]; then
  echo "Refusing: unexpected folders:" >&2
  echo "$outside" >&2
  exit 1
fi

count=$(find "$src" -type f | wc -l)
[ "$count" -le 60 ] || { echo "Refusing: $count files is more than expected." >&2; exit 1; }

large=$(find "$src" -type f -size +64k -print)
if [ -n "$large" ]; then
  echo "Refusing: files over 64 KB:" >&2
  echo "$large" >&2
  exit 1
fi

# The agent can't delete files. It retires a technique by leaving one line in the
# file, RETIRED, and the file is removed here.
for f in "$src"/techniques/*.md; do
  if [ -f "$f" ] && [ "$(tr -d '[:space:]' < "$f")" = RETIRED ]; then
    rm "$f"
    echo "Retiring ${f##*/}."
  fi
done

# A run may retire a few techniques, not empty or renumber the catalogue.
removed=0
for f in "$dest"/techniques/*.md; do
  [ -e "$f" ] || continue
  [ -e "$src/techniques/${f##*/}" ] || removed=$((removed + 1))
done
[ "$removed" -le 3 ] || { echo "Refusing: the refresh removes $removed technique files; at most 3 per run." >&2; exit 1; }

# The procedure the agent follows isn't the agent's to change: keep the checkout's copy.
keep=$(mktemp)
trap 'rm -f "$keep"' EXIT
had_procedure=no
if [ -f "$dest/REFRESH.md" ]; then
  cp "$dest/REFRESH.md" "$keep"
  had_procedure=yes
  cmp -s "$src/REFRESH.md" "$keep" || echo "Ignoring the agent's changes to REFRESH.md."
fi

rm -rf "$dest"
mkdir -p "$dest"
cp -R "$src/." "$dest/"
if [ "$had_procedure" = yes ]; then cp "$keep" "$dest/REFRESH.md"; else rm -f "$dest/REFRESH.md"; fi
echo "Accepted $count reference files."
