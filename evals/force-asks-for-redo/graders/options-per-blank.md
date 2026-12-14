---
type: llm
weight: 1
---

PASS if the reply's redo skeleton comes with concrete candidate fillers: for each blank (or each question it asks), at least two specific options suited to an email-validation request, labelled so the user can pick one in a short reply (for example `1a 2c`), and it says the user may write their own text instead. A multiple-choice question card with those options also passes.
FAIL if the blanks come with no suggested fillers, if the options are generic placeholders rather than choices for this request, or if the only way to answer is to rewrite the whole request.
