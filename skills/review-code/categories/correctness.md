# Functional correctness

Check supported behavior and reachable failure paths, recording applicability:

- Functional results, boundary values, mode, flag and configuration interactions.
- Swallowed errors and silenced signals: catches, fallbacks, filters and noise
  lists that hide failure from a caller or observer. Check what an inline
  suppression (such as `eslint-disable`, `@ts-ignore`, or `# type: ignore`)
  silences. Report it when it hides a reachable defect covered by a correctness
  or safety check, not when it suppresses only a style rule.
- Races against cached or asynchronous state, stale reads and interrupted work.
- Cleanup and teardown that stop at the first failure or leave partial state.
- Changed batching, enumeration, cleanup and retries: pagination, maximum sizes,
  rate limits, partial results and completion semantics at realistic volume.
  A successful response need not mean the operation completed.

Read actual callers and relevant implementations. When a third-party default
or contract determines behavior, consult authoritative documentation or source
for the version and configuration the project actually resolves, accounting for
any local patch. Do not assume the latest docs apply. Include unchanged calls
whose inputs the change enlarges.
Support every finding with a reachable trigger and consequence.
