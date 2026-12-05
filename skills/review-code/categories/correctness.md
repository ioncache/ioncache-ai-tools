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

Choose the next source read from the behavior's unresolved question, not just
the remaining file inventory. Read the caller, state owner and next consumer
together and follow the sequence below before moving to unrelated behavior.
Do not defer this investigation until every file has been read. Continue the
required whole-file coverage afterward; changing reading order does not reduce
scope or make a completed read evidence that the behavior is correct.

1. Establish the initial state and its ownership. Identify authoritative input,
   derived or cached state, and who can change each. Check whether the operation
   owns a copy or shares state with a later reader, including mutable members
   inside a copied container.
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

When relying on a safeguard, establish its exact scope. Follow calls before and
outside an exception handler as well as its protected body. Check what a
validator establishes and which later mutations it cannot prevent. Read a
necessary helper's implementation rather than assuming its name means it cannot
fail or change state. Retain the decisive sequence and protection in the
existing notes or rejection reason, not just a summary that safeguards exist.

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

When source reveals a plausible failure sequence with a consequential effect,
save a provisional candidate before moving to unrelated reading. Do not wait
for a confirmed defect: use its stable `key` and existing `requirement`,
`trigger`, `behavior`, `consequence`, `evidence` and `uncertainty` fields to
distinguish established facts from the specific premise still to investigate.
This preserves a lead, not a verdict. A list of suspicious operations is not
a finding, and source reasoning remains `inferred`, not an executed observation.

Use the supplied caller and claim-source records when enabled. Register the
provisional candidate's same key in `claim_sources` with status `open`, including
known necessary source paths. Keep the next discriminating source question in
`notes`, but never keep the lead only there: notes alone do not reach the final
report or independent assessment. Follow the actual caller that could establish
or refute the missing premise, rather than treating an unverified premise as
counterevidence.

On continuation, restore unfinished candidates and their source questions
before choosing more reading. Finishing the file inventory does not settle
those questions. Before submission, reconcile each retained lead with a
source-supported consequence, a supported rejection, or a precise unresolved
gap. Keep a rejection's decisive sequence and counterevidence in its existing
`reason`. If permitted investigation cannot resolve a consequential premise,
retain the candidate's uncertainty and the limitation; an unfinished source
trace remains open in a partial report under the existing protocol. Do not
drop it or invent a rejection to make the report complete.

If progress or claim-source helpers are disabled or unavailable, keep the same
provisional candidates and unresolved questions in the assigned draft. Continue
other permitted investigation without adding a helper dependency, report field,
finding quota or weaker materiality policy.

Source-supported investigation is sufficient. Do not require tests or probes
to establish a finding, and honor `checks: source` and all supplied tool limits.
