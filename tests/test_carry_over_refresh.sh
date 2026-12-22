#!/usr/bin/env bash
# Tests for .github/scripts/carry-over-refresh.sh, with a local remote and a fake `gh`.
set -uo pipefail

script="$(cd "$(dirname "$0")/.." && pwd)/.github/scripts/carry-over-refresh.sh"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fail=0
check() { if eval "$2"; then echo "ok: $1"; else echo "FAIL: $1"; fail=1; fi; }

mkdir -p "$tmp/bin"
printf '#!/usr/bin/env bash\ncat "$FAKE_PRS"\n' > "$tmp/bin/gh"
chmod +x "$tmp/bin/gh"
export PATH="$tmp/bin:$PATH" FAKE_PRS="$tmp/prs.json"
export GIT_CONFIG_GLOBAL="$tmp/gitconfig" GIT_CONFIG_NOSYSTEM=1
git config --global user.name test
git config --global user.email test@example.invalid
git config --global init.defaultBranch main
refs=refs-dir

# main has three techniques. The open pull request edits 01, removes 02, adds 04 and
# tries to change the procedure. Main then gains an edit to 03.
git init -q "$tmp/origin"
cd "$tmp/origin" || exit 1
mkdir -p "$refs/techniques"
echo "procedure" > "$refs/REFRESH.md"
for n in 01 02 03; do echo "main $n" > "$refs/techniques/$n.md"; done
echo "code" > script.sh
git add -A && git commit -q -m base
git switch -q -c technique-refresh
echo "pending 01" > "$refs/techniques/01.md"
git rm -q "$refs/techniques/02.md"
echo "pending 04" > "$refs/techniques/04.md"
echo "changed procedure" > "$refs/REFRESH.md"
echo "changed code" > script.sh
git add -A && git commit -q -m pending
git switch -q main
echo "newer 03" > "$refs/techniques/03.md"
git commit -q -am newer

run() { # run <pull requests as JSON>: a fresh clone each time
  echo "$1" > "$FAKE_PRS"
  cd "$tmp" || exit 1
  rm -rf "$tmp/work"
  git clone -q "$tmp/origin" "$tmp/work"
  cd "$tmp/work" || exit 1
  bash "$script" technique-refresh "$refs" > "$tmp/out" 2>&1
  code=$?
}
clean() { [ $code -eq 0 ] && [ -z "$(git status --porcelain)" ]; }

run '[]'
check "no open pull request: main is left as it is" clean

run '[{"isCrossRepository": true, "body": "from a fork"}]'
check "a fork's pull request is ignored" clean

run '[{"isCrossRepository": true, "body": "from a fork"}, {"isCrossRepository": false, "body": "what it found"}]'
check "open pull request: succeeds" "[ $code -eq 0 ]"
check "its edits are kept" "[ \"\$(cat $refs/techniques/01.md)\" = 'pending 01' ]"
check "its removals are kept" "[ ! -e $refs/techniques/02.md ]"
check "its new files are kept" "[ \"\$(cat $refs/techniques/04.md)\" = 'pending 04' ]"
check "newer changes on main are kept" "[ \"\$(cat $refs/techniques/03.md)\" = 'newer 03' ]"
check "the procedure comes from main" "[ \"\$(cat $refs/REFRESH.md)\" = procedure ]"
check "nothing outside the references changes" "[ \"\$(cat script.sh)\" = code ]"
check "its description is left for the agent" "[ \"\$(cat refresh-pending.md)\" = 'what it found' ]"

(cd "$tmp/origin" && echo "main changed 01 too" > "$refs/techniques/01.md" && git commit -q -am conflict)
run '[{"isCrossRepository": false, "body": "what it found"}]'
check "a conflict with main stops the run and says why" "[ $code -ne 0 ] && grep -q 'conflicts with main' $tmp/out"

exit $fail
