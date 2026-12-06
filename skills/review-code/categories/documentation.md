# Documentation Writing

Rules for writing and updating documentation.

## Contract accuracy

Usage documentation, examples, commands and stated business rules must match
the intended contract. Readable implementation is not a substitute for
caller-facing documentation. Corroborate consequential implementation and
third-party claims against their source or authoritative documentation.
Distinguish intended requirements from descriptions of current behavior.
Do not rewrite documentation to match a bug or invent missing requirements.

## Native API documentation

Apply contract-accuracy review to Python docstrings, Javadoc and other native
documentation formats using the target language's conventions. Check whether
descriptions, types, examples and failure conditions accurately state what
callers can rely on. Missing information is material when it creates a concrete
misunderstanding or maintenance risk, not merely because a block or tag is absent.

Leave mechanical requirements to the project's configured linters or
documentation tools: block and tag presence, signature matching, syntax and
formatting. Do not duplicate those checks with a manual audit, report style-only
deviations or invent blanket requirements for every function, parameter, error
or example. When writing, follow established project conventions and preserve
useful contract information.

If an expected mechanical check is unavailable or was not run, record that
limitation and continue semantic review. Do not treat it as a pass, perform a
manual lint sweep or add tooling just to satisfy this guidance. Passing those
checks does not establish contract accuracy.

## Core Principles

1. Write for a technical human reader, not an AI scanner
2. Use standard keyboard punctuation only
3. Be direct and precise, avoid filler

## Never Use Em Dashes

Never use em dashes anywhere: prose, headings, commit messages, code comments,
or any other output. Almost no one writes with em dashes on a computer because
there is no dedicated key for them. They read as unnatural and are explicitly
prohibited.

Use standard alternatives instead:

- Instead of joining X and Y with an em dash, write "X, Y" for a brief aside or
  "X: Y" when Y explains X.
- Instead of separating a step label from its instruction with an em dash,
  write "Step 1: Do thing".
- Instead of introducing a completion note with an em dash, put it in
  parentheses: "Feature (completed in #N)".
- In table cells, write "-" for N/A instead of an em dash.

## Sentence Style

Keep sentences short and direct. One idea per sentence.

Use active voice. Write "the sanitizer matches field names" not "field names
are matched by the sanitizer."

Avoid AI-style filler phrases. Never write "it is worth noting that", "this
ensures that", "please note that", "it should be noted", or similar padding.
State the point directly.

## Emphasis

Reserve bold for genuinely critical terms or warnings. Do not bold phrases for
visual decoration or to create fake structure. When everything is emphasized,
nothing is.

## Checklist

- [ ] No em dashes anywhere in the output
- [ ] Punctuation uses only standard keyboard characters (comma, semicolon,
      colon, hyphen)
- [ ] Headings use colons, not dashes, to introduce a subtitle or step label
- [ ] Sentences are short and use active voice
- [ ] No AI filler phrases
- [ ] Bold used sparingly, only for genuinely critical content
