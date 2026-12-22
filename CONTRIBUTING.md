# Contributing

Changes reach `main` through pull requests; direct pushes are blocked. Merge only when CI is green.

## Where things live

| To change | Edit |
|---|---|
| How the coach behaves in each mode | `skills/agent-coach/SKILL.md` |
| When a technique applies, or its redo skeleton | `skills/agent-coach/references/index.md` |
| A technique's rationale and sources | `skills/agent-coach/references/techniques/<NN>-<name>.md` |
| What a tool's installer does | `bin/adapters.py` |
| What the hooks send | `hooks/coach_hook.py` and `bin/coachlib.py` |
| What `coach audit` reads and the rules it checks | `bin/audit.py` (rules need a sourced threshold; see `docs/specs/coach-audit.md`) |
| How the audit report is ranked and written | `skills/coach-audit/SKILL.md` |

`SKILL.md` is the single source of the rules. The always-on text each tool receives is built from it, so don't copy rules anywhere else.

## Rules for techniques

- Every technique needs at least one official source from an AI lab or tool maker. Practitioner posts can support a technique but not justify one alone.
- A technique has an index line and a file with the same `<NN>-<name>`. The tests check that they match.
- When a practice stops being recommended, move it to `references/retired.md` with the reason and a link.
- The weekly refresh follows [`REFRESH.md`](skills/agent-coach/references/REFRESH.md). Follow it for manual updates too.

## Keep it cheap

The coach is loaded into every session, so size matters. The tests enforce a budget for the always-on rules, the per-prompt reminder, the index and each technique file. If a test fails on size, shorten the text; raise a budget only with a reason in the pull request.

## Review a refresh pull request

Agents load these files as instructions, so review the diff like code:

1. **Start CI.** GitHub holds CI on a pull request that a workflow opened. Click "Approve workflows to run", and wait for green.
2. **Check the claims.** Open each newly cited page and look for what the text says. The description lists what was removed, repaired and left unresolved, and what the agent was unsure about.
3. **Look for anything odd:** text that tells an agent to do something other than coach, hidden characters, or files outside `references/`.
4. **Fix small errors on the branch.** Until you merge, each weekly run builds on the pull request, so your fixes stay.
5. **Merge the commit you reviewed:** `gh pr merge <number> --merge --match-head-commit <sha>`. Keep the `technique-refresh` branch. Then run `coach update` on each machine, and `coach pack` if you use a chat app.

## Check your change

```bash
python3 -m unittest discover -s tests     # logic, installers, budgets
bash tests/test_accept_refresh.sh         # the refresh acceptance script
bash tests/test_carry_over_refresh.sh     # how a refresh builds on an unmerged one
bash tests/test_run_refresh_agent.sh      # the refresh agent's sign-in handling
claude plugin validate .                  # plugin manifests
claude plugin eval . --runs 3 --ablation none   # behavior; makes real model calls
claude plugin eval . --runs 3 --ablation none --case 'audit-*' --allow-tools Bash   # audit behavior
```

CI runs the tests three times: on the runner's `python3` on Linux and on macOS, and on Python 3.8, the oldest the README supports. To try an old Python locally: `uv run --python 3.8 python -m unittest discover -s tests`. In `bin/audit.py`, check paths with the `Reader` (`stat`, `exists`, `is_file`, `is_dir`, `names`, `subfolders`), not `Path.exists`, `is_dir`, `glob` or `iterdir`. Up to Python 3.13 those raise on an unreadable folder, and `glob` silently skips one. The `Reader` lists such a folder under "Not checked".

Run the evals when you change `SKILL.md`, the reminders in `bin/coachlib.py`, or `index.md`. A wording change that looks harmless can stop the coach from coaching. Run the `audit-*` cases when you change `skills/coach-audit/SKILL.md` or the audit's JSON. They replay `tests/fixtures/audit-replay.json`; after changing the collector or its fixture, rebuild it with `python3 tests/fixtures/make_replay.py` (a unit test fails until you do).

If a refresh retires or renames a technique that an audit rule points to, `tests/test_audit.py` fails. Remap or retire the rule in `bin/audit.py`; the refresh agent can't edit code, so this keeps a person in the loop.

To try an installer change without touching your real setup, point `HOME` at an empty folder:

```bash
HOME=$(mktemp -d) bin/coach install codex cursor
```
