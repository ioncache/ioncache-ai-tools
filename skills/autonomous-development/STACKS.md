# Native GitHub stacks

Choose PR boundaries first, then decide how to group them. Prefer one stack for
related increments of a feature, including increments that could safely land
individually. Record whether each dependency is technical or just the selected
stack order. Each higher PR targets the branch below it, so its review shows
only its own increment. A complete feature can require the whole stack without
requiring one large PR.

The human may later merge the whole stack or an ordered lower portion. That
option is not merge permission for this skill: never merge, enable auto-merge
or enqueue work.

## Publication

Use native GitHub REST stacks, not the optional `gh stack` extension. Create
ordinary draft PRs first, bottom to top, using the approved repository, head and
base. Stack metadata does not create PRs, push commits, change draft state,
repair PR bases or rebase branches.

For a publication assignment with `pr_stack`, invoke its pinned helper after
the current PR exists:

```sh
python3 "<store>/executor/scripts/development_stacks.py" "<store>" \
  --assignment "<assignment>" --pull-request "<current-pr-url>"
```

Copy its returned object to `data.stack`. The helper checks the active
publication assignment and its existing permissions, targets the approved
github.com repository explicitly, and:

1. Reads repository access, native stack availability and filtered membership.
2. Checks PR state, same-repository heads, branch names, head commits, base
   order, merge-queue and auto-merge state.
3. Saves a private observation, repeats inspection before mutation, and creates
   or appends only missing top members.
4. Verifies the stack number, complete ordered membership and unchanged PR
   state after linking.

The script does not merge, dissolve, reorder, close, retarget or push anything.
An existing stack keeps its number and all members, including merged lower
members. A request involving a non-top member does not discard upper members.
Retry after a lost reply starts with current membership, not another blind POST.
Concurrent changes require fresh inspection, not an updated assertion about
the old snapshot.

`autonomous-development-native-stacks` is an independent, default-enabled
helper setting. Disabled means the ordinary branch chain remains usable and
the receipt explicitly records that native registration was not performed.
Do not remove an existing stack when disabling it.

## Capability failures and existing chains

The helper currently supports github.com, matching this controller's GitHub
publication support. Do not assume GitHub Enterprise or a fork-headed PR
supports native stacks. Preserve an ordinary dependent-PR chain and explain a
confirmed unsupported capability rather than claiming native registration.

An authentication, permission, network or validation error is not an empty
membership result or proof that stacks are unsupported. Retain the actual
error, reconcile observable effects and retry only after the cause changes.
The native operation can remain incomplete while unrelated authorized work
continues. Read-only inspection and existing draft PRs remain available.

New successful receipts use
`{tool: "github-rest", available: true, evidence: "<observed linkage>"}`.
An explicit ordinary-chain fallback uses `branches` with `available: false`
and its actual reason. Historical `gh-stack` receipts remain readable; they
do not instruct new workers to install or invoke that extension.

Branch refresh is separate from stack registration. Use the existing
`refresh` assignment only with approved `restack_owned_branches`, retaining
the original backup and exact remote-head lease. Native stack registration
never authorizes a force-push, a changed lease or a default-branch update.

Reference:
https://docs.github.com/en/rest/pulls/stacks
