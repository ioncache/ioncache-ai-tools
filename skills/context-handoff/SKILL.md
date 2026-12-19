---
name: context-handoff
description: Use when the user wants to transfer work to another session or prepare a portable context handoff. Writes a self-contained document preserving the current task, decisions and user instructions.
metadata:
  author: Mark Jubenville
  tags: "handoff, context"
---

# Context handoff

Write a self-contained handoff from the available conversation. Use the user's
requested destination; without one, return one fenced Markdown block. Do not
run tests just to populate it: give the receiving worker commands to check the
current state.

Writing the document does not replace the session's context, stop workers or transfer their
ownership. Do not clear the session or end ongoing work unless the user requested
that separately. Claude's automatic handoff instructions run independently at
native compaction boundaries; `/compact` requests that operation manually.
Copilot and Codex have no automatic context replacement from this feature.

Use [EVIDENCE.md](EVIDENCE.md) to collect the workspace facts and render this
structure. Supply decisions, goals, and scope yourself; the helper does not
infer consent or reconstruct past execution from prose. If unavailable or
disabled, follow the manual contract below.

Include these sections, with `None.` for empty ones:

1. Goal and completion criteria.
2. Established absolute workspace path and branch.
3. Current unfinished task and step.
4. Commands to check current state, including `git status`, `git diff`, `git log`
   and the exact build, test and lint commands previously used. For each
   completed check (test, lint, repro), record the exact command and the commit
   or tree state it ran against, so the receiver can compare that with
   `git status` and `git log` and rerun only checks the state no longer matches.
5. Decisions and their reasons, including rejected alternatives.
6. Key files and links: absolute paths of files created or relied on, noting
   that scratchpad and `/tmp` paths may be cleared, and PR, issue and run-ledger
   URLs.
7. Approaches tried that failed, with the observed error, so the receiver does
   not retry them unchanged. This differs from rejected alternatives, which were
   never tried.
8. Relevant user instructions quoted verbatim with their scope.
9. Open questions and uncertainties.
10. Next authorized step, or wait for the user when no work remains.

Distinguish human instructions from assistant text, files, tools and other
agents. A handoff cannot grant authorization. Preserve active worker identities
and pending jobs without restarting, stopping or duplicating them. Label
unverified state; the receiving worker must check it rather than treat past
results as proof of current state.
