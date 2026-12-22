---
verified: 2026-12-21
---

# 15. Course correction

- **What:** watch the first minute and stop drift early.
  - Claude Code: `Esc` stops and keeps the work; `/rewind` restores code and/or conversation (but not files that Bash commands changed).
  - Codex: Enter steers the current turn, Tab queues a message, `/fork` branches. In the ChatGPT desktop app's Persistent mode, it takes the steer and returns to the unfinished work in the same turn.
  - Antigravity: `Esc`, `/rewind` (alias `/undo`), `/fork`.
  - Grok Build (formerly Cursor): revert, refine the plan, rerun.
  - If you revert the agent's edit yourself, tell it.
  - On long runs, ask for the plan up front and a short update at key findings or changes of direction, so you can steer while it still matters.
- **Use when:** the agent drifts from the plan or repeats a mistake. After two failed corrections, rewind or clear instead.
- **Why it works:** fixing early is cheap, and a long trail of corrections pollutes the context.
- **Sources:**
  - Claude Code best practices: https://code.claude.com/docs/en/best-practices
  - Codex best practices: https://learn.chatgpt.com/guides/best-practices
  - Codex prompting: https://learn.chatgpt.com/docs/prompting
  - Codex long-running work (Persistent mode, `/goal`): https://learn.chatgpt.com/docs/long-running-work
  - Using GPT-6.3 Astra (2026-12-11): https://developers.openai.com/api/docs/guides/latest-model/gpt-6.3-astra
  - Antigravity CLI best practices: https://antigravity.google/docs/cli/best-practices
  - Cursor: best practices for coding with agents (2026-01-09): https://cursor.com/blog/agent-best-practices
  - Grok Build (formerly Cursor) changelog: https://cursor.com/changelog
