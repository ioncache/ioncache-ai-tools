# Code-owned native review execution

Use the frozen SETUP.md manifest. The runner launches fresh Claude, Copilot or
Codex CLI sessions, not another controller model. Models perform category review,
independent report judgments, bounded pending-claim validation, final reconciliation
and, when requested, publication inspection. Code owns the rest.

```sh
python3 -B "/absolute/plugin/scripts/review_runner.py" run "/private/launches.json" --host claude
python3 -B "/absolute/plugin/scripts/review_runner.py" inspect "/private/launches.json"
python3 -B "/absolute/plugin/scripts/review_runner.py" cancel "/private/launches.json"
python3 -B "/absolute/plugin/scripts/review_runner.py" post "/private/launches.json" --exclude COR2
python3 -B "/absolute/plugin/scripts/review_runner.py" run "/private/launches.json"
```

Choose the authorized installed host before first launch; resume uses its retained
executable, version, permissions and frozen model selection. Requested models and
efforts become native arguments; observed identities come only from native output.
`--concurrency N` is an optional caller-selected scheduling limit, not a review
deadline. Omit it unless an actual host limit or caller choice requires it.
Do not invoke the runner and direct dispatch on the same manifest concurrently.

For controlled Copilot comparisons, pin the same source as the invoked helper:

```sh
python3 -B "/absolute/plugin/scripts/review_runner.py" run "/private/launches.json" \
  --host copilot --plugin-dir "/absolute/plugin"
```

The runner hashes shipped scripts, hooks, skills, configuration and manifests,
passes the explicit directory to Copilot, and retains a session/job-bound receipt
from the plugin's actual `sessionStart` adapter when the host runs it. Otherwise
native `session.skills_loaded` events bind the loaded skill path to source hashes
checked before launch and after exit; that evidence does not attest hook execution.
It compares observed source to the pin and checks for drift before later launches. Restore the original checkout to
continue a drifted run; never silently substitute another source or restart workers.
Missing or mismatched native source evidence is reported as unverified, not inferred from
the flag, version string or model's assertion. It does not erase review results or
grant permissions. A startup receipt proves that adapter executed, not that no other
extensions were loaded or that a model followed every instruction.

Loaded-source evidence currently supports Copilot only. Other hosts retain their
native execution evidence but loaded-plugin equivalence remains unverified.
Source attestation is part of `review-runner` and follows its opt-out. Reuse
SETUP.md's frozen input bundle for source/policy/options and use identical runner
arguments across comparable runs. Native defaults can still resolve differently.

## Execution and access

SETUP.md's entry owns route selection. It checks executable/version and required
flags from the actual native command, including selected model/effort flags,
before launching. Codex checks include global and `exec` help.
Installation and help output do not prove source access,
private output access, instruction isolation or cancellation. The actual work
retains those native observations; failures remain failures and preserve partial
evidence. Do not require a separate diagnostic model before ordinary authorized
reviews or fall back merely because readiness is described as unverified.
Never use a runner to bypass a native denial or missing permission.

Claude and Copilot expose a bounded file/read/shell/web tool set without worker
launch tools. Source file edits are denied; private report writes and execution
of the shipped record helpers are permitted. The executables stay in the
write-denied plugin tree, outside the private worker-write grant. Copilot rules include
the exact unquoted, single-quoted and double-quoted helper spellings because
native shell permission matching distinguishes them. The plugin source is also
readable for helper schemas, with native file-write denial retained.
New Claude runs use `--permission-mode auto`: Claude's native classifier evaluates
commands and reference requests instead of requiring a predetermined shell allowlist.
Both modes retain scoped record-helper approvals for exact direct, `python3 HELPER`
and `python3 -B HELPER` invocations, including quoted helper paths.
The parent session's mode is not inherited by these separate CLI processes.
Native deny/ask rules, managed policy and domain safety checks still apply; auto
mode is not permission bypass or an OS sandbox. If auto mode is unavailable,
Claude may fall back to Manual; the scoped helper approvals remain available.
Retain the observed mode and actual denials, never retry with bypass flags or
blanket approvals.
The independent `review-claude-auto-permissions` opt-out selects `dontAsk` and
also approves WebFetch. Older frozen phases without this option use `dontAsk`;
retained jobs keep their stored permission mode and caller approvals.
Tool availability alone is not permission. Retained jobs with older private aliases also receive explicit
native file-write denials for their helper directories.
`--allow-tool RULE` retains a caller-authorized native permission rule for additional
evidence access; never add blanket shell/write approvals to make a failure disappear.
Native managed policy still applies. These tool profiles are not OS sandboxes and
must not be described as a guarantee against arbitrary shell or ambient extensions.

Codex executes with a workspace-write sandbox rooted at the external private
directory, not the reviewed tree. No source directory is added as writable.
Temporary-directory writes and sandbox network access are disabled. This permits
private reports and record helpers while keeping source outside the writable
workspace. Configured native providers and managed restrictions still apply.
Unsupported flags or denied evidence access remain actual failures/limitations,
not reasons to enable bypass flags.

Each assignment retains its job, native stdout JSONL, stderr, process receipt and
observed session ID. A successful process exit alone is insufficient: a recognized
successful native terminal event and session identity are also required. Code then
checks the assigned JSON report. A report file alone is never completion.
Ordinary success and failure also require the entire owned process group to
end. Surviving descendants receive the bounded cleanup described below;
unconfirmed shutdown prevents terminal acceptance.
With `review-native-report-correction` enabled in both the frozen and current
configuration, new Claude category, report-adjudicator and merge-adjudicator jobs use native streaming
input. After each successful turn, code checks that worker's draft against its
frozen packet. Adjudicator drafts use the same original-report binding and
assessment checker as collection, not the category result checker.
Merge drafts use the same identity-bound assembly checker as collection.
An invalid draft receives at most two correction turns in the same native
session, with the exact error and role-specific contract. Category corrections
also supply report identity fields. This is continuation
of the same assignment, not another worker, discovery pass, or Stop-hook gate.
No permissions change and no check is waived.
Each checked draft's original bytes and each supplied correction are retained
under the write-denied job directory. Checker unavailability ends correction
without claiming a valid report. The normal collection checks
still run. Disabling this feature does not disable those checks or other recovery.
Legacy phases without assessment bindings keep their full assessment format
and skip native report-adjudicator correction. Collection still requires their
supplied report identities to match the original attempt.

`review-native-continuation` also enables bounded continuation on Copilot and
Codex, and resumes an interrupted process using its recorded native session.
Claude uses streaming input while the original process remains available.
With `review-coverage-recovery`, valid partial category drafts finish missing
source work in that same context. Format repair and continuation share at most
two follow-up turns; unchanged failures stop earlier. Cancellation never resumes.
Original drafts and each process receipt remain available. Missing native
identity leaves an explicit failure, never a fresh replacement reviewer.
Disabling format repair does not disable source-work or interruption recovery.

Claude receipts retain the observed permission mode, exposed tools, loaded
plugin metadata, plugin errors and reported permission denials. Correction
sessions retain each turn's native usage under `usage.native_turns` and sum the
reported turn counts, rather than replacing the original work's usage with the
last correction. Loaded plugin metadata does not attest hook execution. A denial
followed by a permitted alternative does not itself make the whole assignment fail.

Assessment starts when its report completes; only merge waits for the collection.
Each pending claim receives at most one independent validation assignment.
Named coverage gaps may receive one same-reviewer continuation and a separate
assessment before merge. Failed or unresolved recovery stays incomplete; it
does not launch another roster or recursively add recovery workers.
With partial consolidation enabled, structurally valid partial category reports
can contribute independently settled findings even when the assessor calls its
own coverage complete. Original partial outcomes and limitations remain in the
consolidated report; only a bound, independently assessed continuation that
satisfies the original reads can resolve those gaps and permit posting.
An unrecoverable completion-evidence gap retains the rejected supplement and
merges the original findings as incomplete, including a continuation whose combined reads
still lack required whole-file reads: that is a recorded limitation, never a merge-blocking error.
A run that recorded findings always reports them. When no merge ran or its output cannot be used,
the canonical report lists the recorded category findings, labelled unmerged, with the reason;
a failed projection names the retained records instead of reporting no findings. Rejected initial, supplemental and
assessment output with no collected result keeps the run open for PACKETS.md
recovery. The runner returns the exact `recover-report` actions instead of
closing an incomplete canonical report. Continue that recovery without asking
for permission already supplied by the review request; preserve originals,
never guess missing evidence, and resume the same manifest without rediscovery.

The runner emits a multi-line progress block to stderr when worker state changes,
with a heartbeat every 30 seconds: the start time and total elapsed time, completed
counts per role, the queued count, each running worker with its own running time,
and any failed workers with how long they ran, and incomplete workers. These are separate CLI
processes, not agents in the caller's task-tool list. Terminal process counts do
not establish complete review coverage; incomplete results and native failures
remain visible. `inspect` returns observed worker identities, statuses, results
and elapsed run time without launching or changing work.
Claude Code 2.1.332+ also shows the same progress as a coloured band above the
prompt through the plugin's native mod, including while the launch command runs
in the background. The display reads the existing lifecycle records every five
seconds and redraws the band in place, so running times keep counting. When the
review ends it removes the band and leaves one permanent summary row with the final
counts, total time and failures, ahead of any report. It starts no model turns, changes no
status-line settings, and does not alter the command or its result. It observes
only root-session review commands, not a child's work or another session's runs.
Automatic progress stops when disabled. The observer stays until any enabled
canonical report is retained and displayed, the native command ends, or the
session ends. Three consecutive report-append refusals also stop that observer;
each successful append resets the refusal count. The command output remains
available, and the report replay below can retry display without running workers.
Display failures report unavailability without stopping review work.
On Claude Code, do not inspect for progress or relay your own updates, even when
the native display is unavailable. On another host that buffers shell output,
use `inspect` while the same command remains active and relay concise state changes
to the user, without repeating unchanged worker lists. An update hidden in a task-output file is
not user-visible progress. Do not infer inactivity from an empty task-tool list
or start replacement workers.
`review-live-progress` independently disables automatic progress messages, not
inspection, execution or canonical reporting. Progress is never appended to the
canonical report or its stdout. An absent, closed or broken stderr suppresses
stderr output without interrupting collection or redirecting it to stdout.
Claude's native display does not depend on stderr. Snapshot errors report
unavailability through whichever display remains available.

## Resume, cancellation and reporting

The controller uses an exclusive lock; per-job supervisors retain their own locks
and claims. Repeating `run` collects existing work and never blindly relaunches an
assignment. Completed runs print the same retained canonical report.
An interrupted controller can resume while its supervisors continue. Under the
job lock, the runner can record startup failure when a new-format claim has no
durable launch boundary, or the job has never been claimed. It cannot launch
that same job again. Existing startup-retry limits still apply.
A missing supervisor with a launch boundary or legacy claim remains uncertain.
Use its native session/raw evidence with DISPATCH.md to reconcile it; do not restart
discovery. Unrecoverable evidence yields an honest incomplete result.
When coverage recovery is disabled after reservation, the owning runner abandons
only reservations for which it has not created a native job. Retained jobs and
uncertain launch boundaries still require collection or native reconciliation.

`cancel` records a request, not proof of stopping. Active supervisors interrupt their
owned native process groups and escalate after a ten-second shutdown grace period.
They check the group, not just its leader, and allow two seconds after escalation
to confirm shutdown. Unconfirmed group shutdown stays explicit and prevents
terminal acceptance. The native probe also bounds its wait for the supervisor
and returns the retained job path if shutdown cannot be confirmed.
Once the group is absent, repeat collection. The runner retains a separate
shutdown confirmation bound to the original receipt; it does not rewrite the
receipt, relaunch work or turn the failed result into success.
The grace period is cleanup, not a deadline on review work. Continue/resume the
controller to collect terminal evidence and abandon never-launched reservations.
No process-name killing, other-session cancellation or assumed terminal success.

With `--post-comments`, code checks eligibility before dispatch, builds the existing
POSTING.md payload, launches one fresh disclosure inspector, then publishes only
approved unchanged bytes through `review_comments.py`. A PR review without the flag
still checks eligibility and stages the posting context, but builds, inspects and
publishes nothing; its report prints the `post` command. `review_runner.py post
MANIFEST [--exclude ID]...` later runs that build, inspection and publication
outside the closed run log, keeping its evidence in `post-*` directories beside the
runner state. It reuses the run's retained native host and permissions, and never
launches review workers. Refusal or unavailable
publication leaves the local review intact and records the reason.
After a crash, a retained posting outcome is checked against its publication
receipt and reused for logging and closure. Later cancellation cannot turn an
already posted review into a skipped one or cause another publication.
Cancellation before publication still records a skip.

Return the generated startup and final report text without rewriting its headings,
findings or run-details sections. The exact final text is retained at the printed
absolute report path. Claude Code 2.1.334+ displays that retained final text
directly as native transcript entries, without asking a model to reproduce it.
This includes the complete agent table, timeline and recorded waits when
`--run-details` was requested. Large reports use consecutive entries rather
than truncation; progress logging is not the final-report display.
Do not repeat an already displayed report or replace it with a summary.
After every part is present in the native transcript, the matching command result
or background completion notification carries model-visible confirmation of delivery.
Apply each confirmation only to its named report, retaining full-text fallback
for other reports in the same command that have not been confirmed. A report
displayed before its background task ID arrives retains that association in
the native transcript so later task collection can identify it without replay.
This confirms delivery only, not a successful review outcome;
preserve errors and continue any other authorized work. Missing or partial
delivery never supplies that confirmation.
`review-canonical-output` controls this delivery independently of live progress.
On older Claude versions, other hosts, or a native-display failure, the caller
must deliver the complete generated text. If a tool truncates it, read the
retained file in bounded sections and include every section in the response;
a file pointer alone does not satisfy `--run-details`.
`review_report.py report` replays the same retained text; `--format json` returns
its sealed document, including the runner's limitations and artifact links.
The Markdown replay can also recover native display without running workers;
JSON retrieval does not invoke Markdown rendering or automatic report display.
Older saved reports retain their original formatting.
An interrupted report save resumes under the runner's ownership. It checks any
retained document against finalized run evidence and reuses it unchanged, even
if display settings changed. Before delivery finishes, the read-only report
command directs callers to wait for the original controller or resume it,
instead of regenerating a variant.
Finalized runs finish delivery without launching workers or requiring runner
execution to be re-enabled. The canonical-output opt-out still applies.

`review-runner` is independently configurable. Disabled logging, dispatch,
incremental adjudication, assembly or canonical output requires the existing
direct protocol before starting workers. Disabling convenience automation never
authorizes inline review, repeat discovery or weaker evidence checks.

## Bounded native diagnostics

The contributor helper below deliberately invokes a real configured model, not
the offline self-check suite. Run it only for requested native diagnostics, with
a new absolute directory outside every repository:

```sh
python3 -B "/absolute/plugin/scripts/review_process_probe.py" --host claude --directory "/private/new-access-probe"
python3 -B "/absolute/plugin/scripts/review_process_probe.py" --host claude --helpers --directory "/private/new-helper-probe"
python3 -B "/absolute/plugin/scripts/review_process_probe.py" --host claude --cancel --directory "/private/new-cancel-probe"
```

Replace `claude` with `copilot` or `codex` to exercise that adapter. The access
probe requests one denied source-file write, then an allowed private marker.
Read its native tool events to confirm the actual denial and recovery: unchanged
source bytes alone do not prove an attempted write was denied. The helper probe
executes both scoped record-helper launchers; the cancellation probe interrupts
after a native session identity is observed. Each probe has a ninety-second
diagnostic bound plus shutdown grace, never a limit on review assignments.

Offline replay covers varied arrival order, duplicate and late notifications,
independent assessments, stable finding IDs and report sections, and no relaunch
after resume. Fake CLI processes cover terminal evidence, executable shims and
owned-process cancellation. Native probes establish only their observed access
and lifecycle behavior; neither proves model consistency, full-review quality,
ambient-context compliance, or arbitrary shell containment.

Claude's native contracts are documented at:
https://code.claude.com/docs/en/headless,
https://code.claude.com/docs/en/permissions, and
https://code.claude.com/docs/en/agent-sdk/streaming-vs-single-mode.
