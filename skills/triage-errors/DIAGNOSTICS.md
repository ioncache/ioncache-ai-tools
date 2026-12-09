# Diagnostic evidence

Resolve `../../scripts/triage_diagnostics.py` relative to this skill. In a Git
checkout, run the helper instead of running an authorized diagnostic command
twice. Pass the exact argv after `--`; arguments are not shell-expanded by the
helper. Only use a shell argv for an already authorized shell command.

```sh
python3 /absolute/plugin/scripts/triage_diagnostics.py capture \
  --root /absolute/git/root --cwd . --receipt /private/state/before.json \
  -- npx --no -- tsc --noEmit --pretty false
python3 /absolute/plugin/scripts/triage_diagnostics.py compare \
  /private/state/before.json /private/state/after.json
```

After each fix group, capture the same argv and working directory with a new
private receipt path outside the checkout. A receipt includes source identity
before and after, elapsed time, exit or launch failure, and the original
combined stdout/stderr bytes in base64. Inspect raw output for unsupported or
multiline messages. Output beyond the capture bound is explicitly partial.
Comparisons with unparsed nonblank lines retain the recognized counts but
report partial coverage and do not conclude that no progress was observed.
Supported formats are TypeScript's `--pretty false` file diagnostics and
compiler-style `path:line[:column]: severity: message` lines. Equal
signatures are not evidence of equal causes.

Use `--groups` with a private JSON mapping of root-cause group names to
signature lists to summarize your explicitly assigned relationships. A moved
occurrence remains persistent; a partial result is not proof of disappearance
or success. An optional `--base` takes a separately supplied receipt from the
same worktree or a sibling Git worktree with the same relative working
directory and exact argv. A missing or incompatible base leaves baseline
evidence unknown without losing the current-run comparison. Do not check out a
base revision just to populate it.

The capture's exit status is in its JSON, not the helper's own success exit.
Do not hide failed, timed-out, or unavailable commands or source drift.
No-progress observations do not reset any retry budget, change a cause, or
authorize rollback. If capture is disabled or unavailable, retain the original
output and use the manual triage path under the same limits.
