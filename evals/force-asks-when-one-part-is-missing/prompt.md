---
description: In force mode, a request with no done-when still gets the redo, even if the rest is there.
max_turns: 6
allowed_tools: [Read, Glob, Grep, Skill]
env:
  EVAL_AGENT_COACH_MODE: force
---

Write a Python function `is_valid_email(text)` for my signup form.

Context: it goes in `utils/validation.py`, next to `is_valid_phone`. Follow that function's style: a plain function with type hints and a one-line docstring.
Constraints: standard library only, no network calls.
