# Performance

Evaluate latency, throughput, memory, I/O and repeated work against supported
input volume, concurrency and workload, not speculative scale.
Trace loops, queries, copying, serialization, retries and caches to the actual
consumer. Check whether costs multiply across items, phases or processes.

Use bounded measurements or source-supported growth and realistic inputs.
Explain why the cost matters under an established operating condition.
Do not invent host/model limits or propose removing required independent work
solely to reduce a count. Distinguish unavoidable contract cost from avoidable
duplication, unbounded growth or resource retention.

When a change, its tests or its description relies on a measured speedup or
regression, check that the measurement can support the claim:

- Errors and skipped work are counted, and the timed work actually ran.
- The run count and spread exceed the effect.
- Both sides used comparable configuration.
- The gain is stated as a share of the path a user waits on.

State a performance finding's cost the same way. This applies only when a number
is present and adds no benchmarking work to ordinary reviews.
