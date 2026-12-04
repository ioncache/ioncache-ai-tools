# Functional correctness

Check supported behavior and reachable failure paths, recording applicability:

- Functional results, boundary values, mode, flag and configuration interactions.
- Swallowed errors and silenced signals: catches, fallbacks, filters and noise
  lists that hide failure from a caller or observer.
- Races against cached or asynchronous state, stale reads and interrupted work.
- Cleanup and teardown that stop at the first failure or leave partial state.
- Changed batching, enumeration, cleanup and retries: pagination, maximum sizes,
  rate limits, partial results and completion semantics at realistic volume.
  A successful response need not mean the operation completed.

## Trace a supported sequence

For relevant behavior in scope, start from an actual caller and its required
result. Follow the operation through its implementations, including unchanged
callers needed to understand the effect. A validator, successful fixture or
comment alone does not establish the full behavior.

1. Establish the initial state and its ownership. Identify authoritative input,
   derived or cached state, and who can change each. Check whether the operation
   owns a copy or shares state with a later reader.
2. Follow the operation in execution order. Locate validation, state changes,
   persistent writes, cleanup and result delivery where relevant. At a reachable
   failure or interruption, determine what has already changed, what remains
   unfinished and what the caller observes. Distinguish optional work from the
   required result; trace whether an optional failure can prevent its delivery.
3. Follow the next supported operation using the resulting state. Trace the
   actual read, repeated call, retry or resume, not a hypothetical repair.
   Determine whether it consumes stale or partial state, treats failed work as
   complete, repeats an effect or loses an allowed recovery path. Check the
   guards, serialization, copying or recovery that could defeat the hypothesis.

Use failure boundaries made relevant by the reviewed code and scope, not every
theoretical interleaving. Establish that concurrency, interruption or retry is
supported before relying on it as a trigger. If a necessary producer or
contract is unknown, retain that uncertainty rather than inventing reachability
or declaring the path safe. Consult authoritative documentation where a
third-party default or contract determines behavior, including unchanged calls
whose inputs the change enlarges.

Stop a hypothesis's trace when source evidence establishes its consequence or
refutes it, or identify the precise remaining evidence gap. This method stays
within functional correctness across the requested scope. It adds no generic
sweep, per-file trace quota or exhaustive lifecycle checklist.

## Preserve the reasoning

Use the existing candidate `requirement`, `trigger`, `behavior`, `consequence`,
`evidence` and `uncertainty` fields to retain the compact sequence and source
references. A list of suspicious operations is not a finding. Support each
finding with a reachable trigger and consequence; retain counterevidence and
supported rejections without weakening the supplied materiality policy.
Source reasoning remains `inferred`, not an executed observation.

Use the supplied caller and claim-source records when enabled. Keep an
unfinished source question open, and preserve the next operation to investigate
in progress `notes`. On continuation, resume that investigation rather than
restart discovery. Keep a rejected hypothesis's decisive sequence and
counterevidence in its existing `reason`; notes alone do not reach the final
report. If progress or claim-source helpers are disabled or unavailable,
retain the reasoning in the assigned draft and continue under the existing
report contract. No new report fields or helper dependency are required.

Source-supported investigation is sufficient. Do not require tests or probes
to establish a finding, and honor `checks: source` and all supplied tool limits.
