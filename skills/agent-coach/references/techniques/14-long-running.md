---
verified: 2026-12-28
---

# 14. Long-running agent harnesses

- **What:** state kept outside the context window, so a long run survives across sessions:
  - a JSON feature list where everything starts as "failing"
  - a progress file
  - an init or smoke-test script
  - commits with descriptive messages as features land
  - every session starts by reading progress and the git log
  - Variants: planner/generator/evaluator agents, ExecPlans, goal modes, capped Stop-hook loops.
- **Goal modes:**
  - Claude Code `/goal`: after every turn a separate model judges the condition from the transcript alone, so name a check that prints there and a cap ("or stop after 20 turns").
  - Codex `/goal` (desktop app, CLI, IDE): the goal text is both the first prompt and the completion criteria.
  - ChatGPT desktop app Persistent mode (turn it on in Settings > General, pick GPT-6.3 Astra, then ∞; `/persistent` or `/goal` on supported models): iterates within one turn and takes steering. Effort is fixed and tokens can run much higher, so use it where the agent can check its own progress, after comparing with normal effort.
  - Antigravity `/goal`: a stop hook makes the agent match each deliverable to evidence before it ends. There's no iteration cap, so scope the work.
- **Use when:** multi-hour or unattended work. Before you leave it running, have:
  1. a definition of done
  2. a check the agent runs itself
  3. a limited access scope
  4. a stop condition (max turns or budget)
  5. a known destination for the result and a person who signs off
  - Let it change approach when one stalls, but have it ask before delivering a different result. If a blocker hits part of the task, it finishes the rest and reports what's left.
  - Try it on 3 items before the rest.
- **Overkill:** heavy scaffolding on current models. "Every component in a harness encodes an assumption about what the model can't do." Strip parts as models improve.
- **Why it works:** state outside the context survives compaction and new sessions, and commits make every step reversible.
- **Sources:**
  - Claude Code best practices: https://code.claude.com/docs/en/best-practices
  - Claude Code `/goal`: https://code.claude.com/docs/en/goal
  - Effective harnesses for long-running agents (2025-11-26): https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents
  - Harness design for long-running apps (2026-03-24): https://www.anthropic.com/engineering/harness-design-long-running-apps
  - Codex long-running work (Persistent mode, `/goal`): https://learn.chatgpt.com/docs/long-running-work
  - Using GPT-6.3 Astra (2026-12-11): https://developers.openai.com/api/docs/guides/latest-model/gpt-6.3-astra
  - OpenAI persistent reasoning (beta): https://developers.openai.com/api/docs/guides/persistent-reasoning
  - ExecPlans / PLANS.md (2025-10-07, now archived): https://developers.openai.com/cookbook/articles/codex_exec_plans
  - Antigravity `/goal`: https://antigravity.google/docs/commands/goal
  - Cursor: best practices for coding with agents (2026-01-09): https://cursor.com/blog/agent-best-practices
