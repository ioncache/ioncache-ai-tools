# JavaScript documentation contracts

## JavaScript-only scope

Apply this guidance only to JavaScript source, including JSX and JavaScript
portions of mixed-language files. Do not impose JSDoc conventions on TypeScript
or other languages. This is the plugin's applicability policy, not a claim
that those languages cannot use such comments.

Inspect the actual source language, including embedded script blocks. A mixed
candidate inventory does not make every file a JavaScript target. Consider the
whole assigned inventory, but apply this purpose only to its JavaScript code.
General documentation and caller-contract review remain relevant elsewhere.

## Separate linting from semantic review

Mechanical requirements belong to the project's configured linting: block and
tag presence, parameter-name matching, type-expression syntax, formatting and
preferred type notation. Do not reproduce these checks through a manual audit
or report style-only deviations as semantic findings.

This guidance does not require a JSDoc block on every function, a fixed set of
tags, examples on every function, named typedefs instead of accurate inline
types, or one array notation. When writing, follow the project's established
conventions without inventing additional blanket requirements.

Use existing lint results only within the authorized task and check policy.
Do not install tooling, add configuration, enable rules or broaden the task
because of this guidance. If an expected check is unavailable or was not run,
record that limitation and continue the semantic work; do not treat it as a
pass or replace it with a manual lint sweep. Passing lint is not evidence that
the documentation accurately describes behavior.

## Review what the documentation promises

Check consequential caller-facing claims against the intended contract,
implementation and relevant callers:

- Accepted inputs, defaults, optional or nullable values and returned data
  agree with the behavior callers can rely on.
- Types describe actual values and useful relationships, including asynchronous
  results, rather than merely using valid syntax.
- Descriptions explain relevant effects, state changes and ordering obligations.
- Documented error conditions distinguish throwing, rejection, partial results
  and other failure behavior when that distinction matters to callers.
- Examples show supported use and do not encourage a concrete mistaken action.

Trace supporting code to settle a specific contract question, not to enumerate
every possible downstream exception. Missing information is material when its
absence creates a concrete misunderstanding or maintenance risk, not simply
because a tag or block is absent.

Do not assume the implementation is correct and rewrite documentation to match
a bug. Establish the intended contract, retain consequential uncertainty and
name the evidence needed to resolve it.

## Write useful API documentation

Document the information a caller needs that the signature or surrounding
context does not make clear. Keep accurate existing documentation and use the
project's actual types and dependencies. Add or update examples and error
descriptions when they clarify relevant behavior, not to fill a template.

When reviewing, explain the inaccurate or missing contract, its evidence and
what a reader could do incorrectly because of it. Accurate documentation that
differs only in presentation is not an actionable finding.
