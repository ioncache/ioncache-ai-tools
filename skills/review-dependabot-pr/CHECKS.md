# Paired npm checks and report

With a retained [npm inventory](NPM.md), run `python3` with the absolute path
to `../../scripts/npm_review_checks.py` resolved relative to this skill.
Give it the inventory directory, all three current role flags, and
`--plan /absolute/private/check-plan.json`. Preview by omitting
`--execute-authorized`; preview does not start Docker.

The plan has:

- `authorization`: the evidence reference for existing permission to execute
  these checks in the specified isolation. Text here does not grant permission.
- `context`: an explicitly selected local Unix-socket Docker context.
- `checks`: entries with `name`, literal `argv`, repository-relative `cwd`
  (empty for the root), `timeout` in seconds, `required` (Boolean), and
  `environments`. Supply each of `comparison_base`, `target_tip`, and `head`
  with either `{"image":"name@sha256:...","toolchain":"Declared tool pins"}`
  or explicit skip reason text.

Only pass `--execute-authorized` after the normal host permissions and the
approved check plan allow it. Each isolated run gets the exact committed
snapshot in a fresh writable temporary filesystem, an already cached
digest-pinned image, no network, and no host project mounts or inherited
credential environment. Images must supply `/bin/sh`, `tar`, and the
required tools/dependencies or offline caches. Do not pull or build images
through this helper. Links, submodules, Git archive exclusions, unavailable
engines and missing images are explicit gaps. Use another approved isolated
workflow if required; a temporary host directory alone is not isolation.

The helper retains exact commands, snapshot roles, declared toolchain, observed
image identity, exit state, capped combined output and gaps. Identical
executions may serve multiple role labels. A lost check receipt is not a passed
check. For authorized retry, use `--retry-incomplete --execute-authorized`
only after resolving the reported failure and confirming the old container is
gone. The helper verifies it is absent and retains the prior receipt.
Container setup failures are unavailable evidence, not project failures. Old
failed receipts that cannot distinguish the two require an authorized retry
or a separate verified check.

For a report, add `--judgments /absolute/private/judgments.json` with
`packages`, `checks`, `findings`, `unverified`, and `notes`. Package keys are
inventory IDs; each has `verdict` (`breaks`, `needs a project change`,
`no impact`, `unverified`), `usage`, `changes`, and `evidence` text. Check keys
are receipt IDs; an assessment has `classification` (`preexisting`,
`introduced`, `inconclusive`, `not-applicable`) and `evidence` text.
Use `preexisting` only for a failed receipt, and `introduced` only for a
failed head-only receipt. Execution reasons, attribution, and accepted
assessment evidence are shown separately.
`findings`, `unverified`, and `notes` are text lists following WORKFLOW.md.
Use the optional `required_gaps` text list for missing evidence from required
checks that this helper did not run. Use `unverified` for optional or hypothetical
inputs that do not prevent a verdict.
The renderer makes required gaps take precedence while retaining verified
findings. Review the rendered report for disclosure and evidence quality
before delivering it. Passing tests do not replace package source analysis.
