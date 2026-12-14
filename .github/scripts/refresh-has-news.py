#!/usr/bin/env python3
"""Decide whether an accepted refresh is worth a pull request.

Weekly runs often find nothing new. A run whose only change is the `reviewed:`
date opens a pull request only when the last review is at least MIN_DAYS old, so
the date still moves about once a month without asking for a review every week.
A new `verified:` date means a file was re-checked, which counts as news. Run it
in the checkout, after accept-refresh.sh.

Usage: refresh-has-news.py <references-dir> [YYYY-MM-DD]
Prints `news=true` or `news=false`, for $GITHUB_OUTPUT, and the reason on stderr.
"""
import datetime
import re
import subprocess
import sys

MIN_DAYS = 28
DATE_LINE = re.compile(r"^[+-]reviewed: \d{4}-\d{2}-\d{2}\s*$")


def git(*args):
    return subprocess.run(("git",) + args, check=True, stdout=subprocess.PIPE, universal_newlines=True).stdout


def decide(path, today):
    status = git("status", "--porcelain", "--untracked-files=all", "--", path).splitlines()
    if not status:
        return False, "nothing changed"
    if any(not line.startswith(" M") for line in status):
        return True, "files were added or removed"
    changed = [
        line for line in git("diff", "-U0", "--", path).splitlines()
        if line[:1] in "+-" and not line.startswith(("+++", "---"))
    ]
    if not all(DATE_LINE.match(line) for line in changed):
        return True, "content or a verified: date changed"
    found = re.search(r"^reviewed: (\d{4}-\d{2}-\d{2})", git("show", "HEAD:%s/index.md" % path), re.MULTILINE)
    if not found:
        return True, "the last review date is missing"
    age = (today - datetime.date.fromisoformat(found.group(1))).days
    if age >= MIN_DAYS:
        return True, "only the review date changed, and the last review is %d days old" % age
    return False, "only the review date changed, and the last review is %d days old (under %d)" % (age, MIN_DAYS)


def main(argv):
    today = datetime.date.fromisoformat(argv[2]) if len(argv) > 2 else datetime.date.today()
    news, reason = decide(argv[1].rstrip("/"), today)
    print("Pull request: %s (%s)." % ("yes" if news else "no", reason), file=sys.stderr)
    print("news=%s" % ("true" if news else "false"))


if __name__ == "__main__":
    main(sys.argv)
