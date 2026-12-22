#!/usr/bin/env bash
# If the last refresh's pull request is still open, start this run from its changes.
#
# The workflow rebuilds the pull request's branch from main on every run. Without
# this step, a run would drop whatever an unmerged one had found, along with any fix
# a person had pushed to that pull request.
#
# Usage: carry-over-refresh.sh <branch> <references-dir>
# Run it at the root of a checkout of main with full history. It changes files only in
# <references-dir>, and leaves the pull request's description in refresh-pending.md.
set -euo pipefail

branch="$1"
refs="$2"
found=$(mktemp)
trap 'rm -f "$found"' EXIT

gh pr list --head "$branch" --base main --state open --json isCrossRepository,body > "$found"
# Anyone can open a pull request from a fork whose branch has this name. Skip those:
# their description would reach the agent.
if ! python3 - "$found" refresh-pending.md <<'PY'
import json, sys
own = [pr for pr in json.load(open(sys.argv[1], encoding="utf-8")) if pr["isCrossRepository"] is False]
if not own:
    sys.exit(1)
with open(sys.argv[2], "w", encoding="utf-8") as out:
    out.write(own[0]["body"] or "")
PY
then
  echo "No refresh pull request is open: starting from main."
  exit 0
fi

# gh supplies the sign-in for this one command, so none is stored in the checkout.
git -c credential.helper='!gh auth git-credential' fetch -q origin "+refs/heads/$branch:refs/remotes/origin/$branch"
if ! merged=$(git merge-tree --write-tree HEAD "origin/$branch"); then
  echo "The open refresh pull request conflicts with main. Merge, update or close it, then run this again." >&2
  exit 1
fi
git restore --source="${merged%%$'\n'*}" --worktree -- "$refs"
git restore -- "$refs/REFRESH.md" # the procedure always comes from main
echo "Starting from the open refresh pull request."
