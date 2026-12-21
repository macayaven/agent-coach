---
verified: 2026-12-21
---

# 7. Scope the task: goal, context, constraints, done-when

- **What:** state the **Goal**, **Context** (files and patterns to follow), **Constraints** and **Done when**. Describe the result, not the steps. An issue assigned to a cloud agent *is* the prompt: write it as problem + acceptance criteria + files.
- **Use when:** every non-trivial request.
- **Overkill:** spelling out steps that frontier models already know. Describe a process only when the process itself matters. Decompose less as models improve.
- **Why it works:**
  - Pointing at an existing pattern beats describing one.
  - Constraints work better than instructions: "No TODOs, no partial implementations" beats "remember to finish". A list of specific items makes the agent deprioritize anything unlisted.
  - Signal scope upward too ("be ambitious: empty and error states, keyboard nav"), with numbers where possible.
  - Say who owns the code. In Anthropic's tests, telling Claude Fable 5.2 the design is its own made it consolidate duplicated code, but also make changes nobody asked for, and a "no drive-by refactors" rule didn't cancel that. Leave it out when you want minimal changes.
- **Sources:**
  - Claude Code best practices: https://code.claude.com/docs/en/best-practices
  - Harness design for long-running apps (2026-03-24): https://www.anthropic.com/engineering/harness-design-long-running-apps
  - Codex best practices: https://learn.chatgpt.com/guides/best-practices
  - Codex prompting: https://learn.chatgpt.com/docs/prompting
  - Prompting Claude Fable 5.2: https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-fable-5-2
  - Cursor: towards self-driving codebases (2026-02-05): https://cursor.com/blog/self-driving-codebases
  - GitHub Copilot cloud agent best practices: https://docs.github.com/en/copilot/tutorials/cloud-agent/get-the-best-results
