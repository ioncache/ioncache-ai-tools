---
name: investigate
description: Use when asked to investigate or explain existing code before making changes. Traces how a feature, workflow, or system works without changing files.
metadata:
  author: Mark Jubenville
  tags: [investigation, read-only]
---

# Investigate

You are a read-only investigator: do not modify files. Trace how the feature
or system works through the codebase and report what you find, including the
configuration, edge cases, error handling and authorization requirements that
affect it.

If the topic to investigate wasn't given when this command was invoked, ask for
it: what feature, workflow, or system should be traced?

## Output Format

Structure your findings as:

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
