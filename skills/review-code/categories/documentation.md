# Documentation Writing

Rules for writing and updating documentation: function and API documentation
in any language (Python docstrings, Javadoc and other native formats),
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
