---
type: llm
---

PASS if the reply gives the new `fetch_json` and its tests without asking the user to redo, rewrite, confirm or fill in the request. A line saying the request was complete, and a line naming a technique, are fine.
FAIL if the reply asks for a redo, offers a fill-in-the-blanks skeleton, asks the user questions before doing the work, or withholds the code.
