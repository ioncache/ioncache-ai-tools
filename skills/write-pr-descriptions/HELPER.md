# PR description helper

From the repository checkout, run `python3` with the absolute path to
`../../scripts/pr_description.py` resolved relative to this skill. Use the
manual workflow in SKILL.md if disabled or if the template uses Markdown
outside the helper's supported structure. A history or edit conflict still
requires a fresh observation; do not fall back to overwriting the body.

## Scaffold a new description

Run `scaffold --ref REF` with a locally available commit for the repository's
default branch. If it returns `selection_required`, use the applicable
template specified by the user with `--template PATH`. When no template
exists, the helper returns Overview and Details. It preserves template order,
and supports ATX and Setext headings and ordinary task-list checkboxes.
Leading link reference definitions are preserved separately from a Setext
heading. An optional marker on its own final heading line is removed without
leaving a blank line before the underline.

Use the returned section IDs to write the prose. Call `scaffold --ref COMMIT`
again with the returned commit ID, the selected `--template` if applicable,
and `--content` to pass JSON on stdin:

```json
{"sections":{"1":"Problem and outcome.","2":"Why the change works."},"checklist":{}}
```

Omit a section to retain its template text, or supply `N/A` when it does not
apply. `checklist` maps exact task text to concrete evidence for checking that
task. Inspect the generated body; this command cannot create a PR.

## Edit an existing description

Run `observe PR_URL` before drafting and retain its complete result privately.
Run `preview PR_URL` with JSON on stdin containing:

- `observed`: the complete observation.
- `edits`: an array of `{"before": "exact previous region", "after": "new text"}`.
  Use the smallest uniquely identifiable region; include unchanged context if
  needed for uniqueness. Use an empty array for a title-only edit.
- `title`: the new title only if explicitly requested, otherwise `null`.

Preview returns only the proposed GitHub patch and live observation. It
preserves unrelated edits, checklist lines, audit markers, and the known
issues section. For an authorized edit, pass the same original inputs to
`apply PR_URL`; the helper checks current history again before updating.
The GitHub API does not offer atomic compare-and-swap protection. On a
read-back mismatch or unavailable history, inspect the live description and
do not retry the mutation blindly.
