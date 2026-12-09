# Pinned npm inventory

Use `python3` with the absolute path to `../../scripts/npm_review_inventory.py`
resolved relative to this skill. Run from the repository checkout; the helper
reads committed Git objects without checking them out or running npm.

```sh
python3 /absolute/plugin/scripts/npm_review_inventory.py inventory \
  --comparison-base "$COMPARISON_BASE" --target-tip "$TARGET_TIP" --head "$HEAD_SHA"
```

The helper supports the `packages` map of npm lockfile versions 2 and 3
documented at https://docs.npmjs.com/cli/v11/configuring-npm/package-lock-json/.
It selects `npm-shrinkwrap.json` over `package-lock.json` within each project
and ignores hidden `node_modules` locks. It keeps separate installed locations,
workspace links, dependency scopes and variants. The saved graph contains
resolved edges and one shortest witness per direct root/dependency/kind that
reaches each package; it is not a list of every possible path through cycles.
Use the retained `descriptor` for versions, sources, integrity and platform
requirements; a null side means absent. Project metadata units retain input
identities for overrides and common `patch-package` evidence. Inspect other
patch mechanisms and ecosystem files independently. A source change or a
version convention does not establish compatibility.

Changed manifests matched by literal workspace paths or `*`, `?`, and
`**` patterns remain visible even if the selected lockfile omits them.
Unsupported workspace patterns are evidence gaps for manual analysis.
Changes to dependency declarations in standalone manifests without a selected
npm lockfile are also reported as gaps, even when other projects have lockfiles.
If either comparison side lacks a selected npm lockfile, the inventory reports
a gap instead of inferring package additions or removals. Changes to root
dependency declarations with an unchanged selected lockfile also report a gap;
the lockfile cannot establish the resolutions for the edited declarations.

The returned `directory` is a private, external run (optional `--storage`
overrides the default). Its `inventory.packages` contains stable IDs and
before/after work units. Keep required inventory gaps visible; for v1, unknown
lock layouts, mixed ecosystems, or disabled settings, use the applicable
manual path in WORKFLOW.md. No lockfiles discovered is not proof that no
dependencies changed.

For `status`, `record`, and `invalidate`, pass the absolute directory and all
three same role flags, after resolving the PR's current snapshots again.
Changed pins require a new inventory; keep the old run and only reuse
evidence after proving its inputs still match. For an unchanged inventory,
reconcile retained evidence and resume unfinished work instead of repeating
completed steps.

`record` takes one JSON object on stdin:

```json
{"package":"PACKAGE_ID","step":"usage","name":null,"status":"complete","evidence":["base: file:line and caller contract", "head: file:line and caller contract"]}
```

Package steps are `usage`, `release`, `source`, `impact`, and `environment`.
Supply the required evidence from the corresponding workflow step; use
`status: "gap"` for unresolved required evidence. For a shared check, set
`package` to `null`, `step` to `"shared-check"`, and use a distinct `name`.
`status` rebuilds the index from saved package/check files after an interrupted
index update. Before redoing completed work, call `invalidate` with
`{"records":["CHECKPOINT_ID"],"reason":"Changed supporting evidence"}` (or
`records: null` only if the affected set is unknown). The originals are kept.
Package completion and shared checks do not supply an overall verdict.
