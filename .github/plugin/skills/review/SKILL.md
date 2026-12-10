---
name: review
description: Explicit Copilot-only alternate entry for the plugin's read-only code review. Use when a same-name repository or personal review-code skill hides the plugin entry.
argument-hint: "[target] [--help] [review-code options]"
disable-model-invocation: true
user-invocable: true
---

# Bundled code review

Read [../../../../skills/review-code/SKILL.md](../../../../skills/review-code/SKILL.md) directly from this
plugin and follow it with the original arguments unchanged. Resolve its
references from the `review-code` directory, not this directory or the project.
Use `review-code` as the skill identity for its option and setup helpers.

Do not invoke another skill by name or submit another slash command: a host
may resolve `review-code` to the repository's different skill. This entry
does not replace that skill or combine its instructions with the plugin's.

Honor both the `skill:review` and `skill:review-code` opt-outs. If either is
disabled, continue without these skills. For `--help`, follow the canonical
help path without starting a review.
