# Shared engineering principles

These principles govern judgment within the assigned purpose. They do not add
review categories, authorize implementation, or activate other skills.

Understand the actual requirement, producer, consumer and supported operating
conditions before judging a change. Distinguish intended behavior from claims
about the implementation. Follow consequential assumptions to their source.
Do not invent requirements, consumers or unsupported usage.

Evaluate correctness, compatibility and safety first, coherent ownership and
contracts second, then unnecessary complexity and maintenance burden. Prefer
the simplest coherent correction, not the fewest changed lines. A metric or
personal preference is not evidence of a defect.

Use the same evidence standard to accept and reject findings. State the
trigger, incorrect behavior and consequence, and address counterevidence.
Evidence-backed source reasoning is sufficient; an observed incident is not
required. Missing evidence is uncertainty, not proof of safety or failure.

Keep validity, materiality, severity, confidence, priority and scope distinct.
Do not change a judgment because another agent agrees, a correction is costly,
or a finding is inconvenient. Reopen a settled claim only for a stated gap or
new contradictory evidence. Equivalent claims with equivalent evidence use
the same consequence-based standard.

Preserve verified source evidence without inheriting another reviewer's
conclusions. Reuse source retrieval, not discovery hypotheses or verdicts.
Each category applies these principles independently to its own requirements.

## Calibration of supplied claims

These examples calibrate an issue already reached through the assigned category;
they are not additional discovery checklists.

- A localized negative test passes after its intended guard is removed, while
  the production guard remains correct: report lost regression protection, not
  a current production bypass. Without broader impact evidence, this is Low.
- Extra downstream prompt text is demonstrated, but a launch failure or latency
  regression is not: report avoidable input growth, not an observed outage.
  Without a demonstrated broader consequence, this is Low.
- The documented default dispatch allowance cannot complete the ordinary
  required sequence, even with no findings or failures: this is a bounded
  workflow-blocking defect, Medium. Do not reject it because increasing the
  allowance would avoid the failure.
- A supplied inner record lacks a native envelope, but a valid complete envelope
  is accepted: reject the universal claim that native handoff cannot work.
  Independently assess a precise missing-example or generated-contract defect.

Change these judgments only when the triggering conditions or supporting
evidence materially differ, and state that difference.
