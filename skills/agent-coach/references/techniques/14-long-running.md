---
verified: 2026-12-14
---

# 14. Long-running agent harnesses

- **What:** state kept outside the context window, so a long run survives across sessions:
  - a JSON feature list where everything starts as "failing"
  - a progress file
  - an init or smoke-test script
  - one commit per feature
  - every session starts by reading progress and the git log
  - Variants: planner, generator and evaluator agents; ExecPlans; goal modes; Stop-hook loops with iteration caps.
- **Goal modes:**
  - Claude Code `/goal`: a separate model checks your condition after every turn, until it's met or judged impossible.
  - Codex CLI and IDE `/goal`: the goal text is both the first prompt and the completion criteria.
  - ChatGPT desktop app Persistent mode (GPT-6.3 Astra; the infinity button, `/persistent` or `/goal`): iterates within one turn, takes steering without stopping, and can wait for new input. Effort is fixed and token use can be much higher, so use it where the agent can check its own progress (tests, constraints, a reference) and compare it with high effort first.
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
  - Building a C compiler with parallel Claudes (2026-02-05): https://www.anthropic.com/engineering/building-c-compiler
  - Codex long-running work (Persistent mode, `/goal`): https://learn.chatgpt.com/docs/long-running-work
  - Codex commands (`/goal`): https://learn.chatgpt.com/docs/developer-commands
  - Using GPT-6.3 Astra (2026-12-11): https://developers.openai.com/api/docs/guides/latest-model/gpt-6.3-astra
  - OpenAI persistent reasoning (beta): https://developers.openai.com/api/docs/guides/persistent-reasoning
  - ExecPlans / PLANS.md (2025-10-07): https://developers.openai.com/cookbook/articles/codex_exec_plans
  - Cursor: best practices for coding with agents (2026-01-09): https://cursor.com/blog/agent-best-practices
