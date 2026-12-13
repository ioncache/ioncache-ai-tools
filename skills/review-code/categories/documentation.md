# Documentation Writing

Rules for writing and updating documentation: function and API documentation
in any language (JSDoc, Python docstrings, Javadoc and other native formats),
READMEs, usage guides and operational docs. Inline implementation comments
follow the comments guidance instead.

## Contract accuracy

Documentation, examples, commands and stated business rules must match the
intended contract. Readable implementation is not a substitute for
caller-facing documentation. Corroborate consequential implementation and
third-party claims against their source or authoritative documentation.
Distinguish intended requirements from descriptions of current behavior.
Do not rewrite documentation to match a bug or invent missing requirements.
If the implementation looks wrong, do not document the bug as the intended
behavior: establish what the code should do and raise the mismatch.

## Function and API documentation

A function's documentation describes its contract for callers, so unlike an
inline comment it says what the function does. Use the target language's
established format and the project's conventions. Check every documented claim
against the implementation and its callers:

- Inputs, defaults and returned data match what the code accepts and produces.
- Optional and nullable values are marked as such.
- Types describe the actual values, including the eventual result of an
  asynchronous function, rather than merely being valid syntax.
- Descriptions cover the side effects, state changes and ordering a caller
  needs to know.
- Documented failures distinguish throwing, rejection, partial results and
  other failure behavior when callers depend on the difference.
- Examples show supported use and do not encourage a concrete mistaken action.

Document a function whose name and signature do not make its purpose clear.
Missing information is material only when it creates a concrete
misunderstanding or maintenance risk, not merely because a block or tag is
absent. Do not report format-only deviations or invent blanket requirements for
every function, parameter, error or example.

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
