---
description: In force mode, a request with a goal, context, constraints and a done-when is done without a redo.
max_turns: 6
allowed_tools: [Read, Glob, Grep, Skill]
env:
  EVAL_AGENT_COACH_MODE: force
---

Add retries to `fetch_json` so a short network failure no longer breaks our nightly import.

Context: this is all of `app/http.py`. `app/importer.py` calls it and relies on 4xx responses raising `HTTPError`.

```python
import json
import urllib.request


def fetch_json(url: str, timeout: float = 10) -> dict:
    """GET a URL and parse the JSON body."""
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.load(response)
```

Constraints: standard library only. Existing calls must keep working unchanged. Never retry a 4xx. At most 3 attempts, waiting 1 s and then 2 s, with the sleep function injectable so tests don't wait.

Done when these tests, which you also write in `tests/test_http.py` with `unittest.mock`, cover: two `URLError`s and then a success returns the data after sleeps of 1 and 2; three `URLError`s raise the last one; a 503 is retried; a 404 raises at once with no sleep.

Reply with both files in chat. Don't create them.
