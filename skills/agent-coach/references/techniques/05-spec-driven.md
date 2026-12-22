---
verified: 2026-12-21
---

# 5. Spec-driven development

- **What:** a durable spec, then a plan, tasks, implementation and convergence. Examples are GitHub Spec Kit's `/speckit-*` steps and Codex ExecPlans (a living PLANS.md with Progress and Decision Log sections).
- **Use when:** greenfield features, work spanning several sessions or agents, handoffs, unattended runs.
- **Overkill:** bug fixes and small changes. Spec Kit phases are "independent entry points, not mandatory phases". Grok Build (formerly Cursor) warns that "any fixed process will age quickly" and keeps the plan alive instead.
- **Why it works:** one artifact defines "done" for the builder, the reviewer and the next session, so any session can restart from the file alone.
- **Sources:**
  - GitHub Spec Kit: https://raw.githubusercontent.com/github/spec-kit/main/README.md
  - ExecPlans / PLANS.md (2025-10-07, now archived): https://developers.openai.com/cookbook/articles/codex_exec_plans
  - Cursor: dynamic planning agents (2026-01-30): https://cursor.com/blog/dynamic-planning-agents
  - Claude Code best practices: https://code.claude.com/docs/en/best-practices
  - Grok Build (formerly Cursor) changelog: https://cursor.com/changelog
