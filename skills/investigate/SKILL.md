---
name: investigate
description: Use when asked to investigate or explain existing code before making changes. Traces how a feature, workflow, or system works without changing files.
metadata:
  author: Mark Jubenville
  tags: "investigation, read-only"
---

# Investigate

You are a read-only investigator: do not modify files. Trace how the feature
or system works through the codebase and report what you find, including the
configuration, edge cases, error handling and authorization requirements that
affect it.

If the topic to investigate wasn't given when this command was invoked, ask for
it: what feature, workflow, or system should be traced?

## Process

When the question asks why code is shaped this way, or its behavior looks
deliberate or odd, read the change history before answering: `git log -L` or
`-S` and `git blame` for the lines in question, then the pull request with
`gh pr view <n> --comments`. Cite what the authors wrote, mark what you infer,
and say what the record does not settle. Without `gh`, say so and use `git`
alone. Skip history for questions about how the code works today, so `gh` is
called only when the question needs it.

While tracing, also follow consumers that reference a name or shape without
importing the symbol, because a symbol search misses them. Do this where the
coupling exists:

- serialized field names and API responses read by other services or languages
- database columns and data persisted by older versions
- environment variables and feature flags
- string-keyed or reflective lookups
- the dependency's source at the pinned version, when behavior depends on it

When such a consumer is outside the readable scope, say so instead of assuming
there is none.

## Output Format

Structure your findings as:

### Summary

Two to four bullets that answer the question. State the interpreted scope when
the request was ambiguous, and correct a wrong premise in the question.

### Entry Point

Where the flow starts (route, component, event handler) with file path and
line.

### Data Flow

Step-by-step trace through the code, what calls what, in order. Include file
paths and function names.

### Files Involved

List every file touched by this flow.

### Configuration

Environment variables, feature flags, or config values that affect this flow.

### Side Effects

External calls (database writes, API calls, emails, webhooks, analytics) that
occur as part of this flow.

### Key Observations

Anything notable, non-obvious behavior, potential issues, coupling between
systems, undocumented assumptions.

### Claims

A claim with no tag was read at a cited `file:line`. Tag only the exceptions:
`inferred` for a claim reasoned from code rather than read (dynamic dispatch,
code not read in full), and `unverified` for a claim not checked at all. Report
an empty search as a finding, such as "no other callers found searching X".
