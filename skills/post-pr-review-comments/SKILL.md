---
name: post-pr-review-comments
description: Use when a human is driving a PR review and wants comments written up, added to a review, replied to in existing published threads, or edited, including authorised wording edits to submitted review comments; never submits the review. Turns verified review findings into brief, natural GitHub PR comments with enough context to act.
metadata:
  author: Mark Jubenville
  tags: "pull-requests, review-comments"
---

# PR Review Comment Process

Write like an engineer talking to another engineer in a review thread.
Give the author enough to understand the issue and act, not the investigation
that led to it. Keep the full reasoning and supporting evidence in working notes.

Keep local-only work local. Never submit or discard a review.
Before planning or performing GitHub comment/review operations, or assessing
another reviewer's comments, read [references/github-review.md](references/github-review.md).
That reference is mandatory for those tasks, not for local drafting alone.

## Voice and length

Write short notes, not an essay: informative, with a possible direction.
The default unit is a sentence fragment on its own line, with a blank line
between fragments. Fragments are lowercase, with no final full stop; preserve
the exact case of identifiers and quoted text.

Questions are always complete sentences, capitalised and ending with a question
mark. When two pieces only make sense together, keep them in one paragraph as
proper sentences with capitals and punctuation. This includes a question and
its follow-up reason, or an "It works today..." / "But..." pair.

Put three or more parallel items, such as affected callers or error messages,
in a short bullet list introduced by a fragment ending in a colon.
Give the author enough to understand and act, but cut clauses that add no fact.
Splitting into fragments must not pad length; dense packing must not disguise it.
These layout rules apply to PR comments, not implementation comments or general
documentation.

Use everyday words, contractions, and direct phrasing. Do not polish a normal
review comment into formal prose or force casual quirks into every comment.
First person is optional.

Offer an observation, question, or suggestion, never an authoritative verdict
that the engineer is wrong. The register is tentative and collaborative, even
for verified findings. Leave room for the author to disagree, explain, or supply
context you may have missed without burying the point.

Vary phrasing and sentence structure naturally from comment to comment, as a
person writing each one would. Do not prescribe a list of stock phrases or turn
the examples into reusable openings. Variation is not mechanically swapping
synonyms in the same template.

Explain the problem and what needs to change. Include the trigger or connecting
step the author needs. Do not repeat what the anchored code already makes clear.
A useful link can replace a long explanation of an external contract.

For a metadata-ownership comment the human has chosen:

```text
metadata keys spelled out here, and again where they're read: `locale` and `duration_months` in `buildRenewalSchedule`, `duration_months` in `buildOrderFields`

if they drift apart nothing errors: no `duration_months` and `buildRenewalSchedule` skips the order, no `locale` and translated purchases get default-language prices

each file's tests hard-code their own copy of the keys, so a one-sided rename stays green

Could `services/billing/checkout-metadata.js` own both writing and reading this metadata? That would also remove this block's reliance on `options.recurring_data`, which only exists because the `if (plan.recurring)` branch above created it.
```

For a helper-reuse comment the human has chosen:

```text
the same defaults copied into three callers:

- `startWorker`
- `reloadWorker`
- `previewSettings`

Would `loadSettings` fit here? It already supplies these defaults.
```

These illustrate the voice, not mandatory openings or claims to reuse.
Avoid review-bot jargon, formal conclusions, defensive filler, hypothetical
objections, and drafting history. Never write "just want to call out."
Use identifiers only when they help locate or explain the issue, not to dump
the call stack. Follow repository spelling without altering identifiers.
Keep triage/severity markers outside comment bodies.

## Terminology

Use the exact name from the code, README, or vendor documentation: the route
(`GET /orders/checkout`, not "completion"), function (`buildSchedule`, not
"the handler"), flag by its key, test by its title, and error by its message text.
Name a field's owner when it could mean another system's field: "the identity
provider user's `data.product_id`", not just `data.product_id`.

Replace bare references that make the reader guess. Use "the
`if (plan.recurring)` branch above", not "the branch above". When two flags
matter, name both keys rather than saying "the flag". Replace vague states such
as "unconfigured" with the missing setting or exact condition.
Distinguish our webhook route from the webhook endpoint registered with the
vendor, and the vendor's test account from the deployed development app.

Quote a document's actual wording. Do not put a paraphrase in quotation marks
or add qualifiers such as "only". Name functions or files for cross-file context;
never cite line references into other files.

## Process

1. Establish the requested action and relevant PR or thread. Reuse established
   context; resolve the base or sibling PRs only when a claim or anchor needs it.
   If asked to perform an automated review, read
   [../review-code/SKILL.md](../review-code/SKILL.md), follow it and finish it
   before posting. If the human supplies findings, verify those without
   starting an unsolicited review. Keep PR-specific details out of this skill.
2. Verify candidates against code and sources; reviewer conclusions are leads,
   not evidence. Keep unresolved concerns in separate notes with the missing
   evidence, not among ready comments.
3. Draft in a session-scratchpad Markdown file. Follow the readiness check below,
   using independent readers only when required, before presenting its full path.
   Never post an unpresented draft or re-render the comment list in the terminal.
4. Apply requested edits; the request authorises them, including systemic
   feedback across the file. Report which comments changed. Answer questions
   without editing; a question alone is not approval.
5. Before revising a rejected comment, explain whether its finding survives
   without the rejected claim; otherwise propose dropping it.
   Do not ask again for edits or removals already authorised.
6. Follow the requested action. "Add comments to a review" normally means using
   a pending review; this is the recommended method, not a prerequisite for
   new inline comments. Honour requests to publish new comments directly.
   "Reply" or "respond" to an existing published PR comment authorises posting
   the response directly, without a pending review or another posting approval.
   Requests to draft, edit, or suggest a response do not authorise posting.
   Honour explicit instructions to keep a reply local or pending. Presentation
   does not require another approval when posting is already authorised.
   Follow the GitHub procedures. Never submit the review.

## What counts as a finding

When selecting findings yourself, include user, operational, or business
misbehaviour, security/privacy failures, and unusable documentation/runbooks.
Exclude duplication, helper reuse, style, wording-only issues, log-message
noise, and speculative typo guards.

When the human has chosen an item, help write it even if it is about reuse,
style, or another preference. Verify its factual claims without inventing a
bug or overstating its impact to make it qualify. If the premise is wrong,
explain that rather than posting it as fact.

For internal contracts, inspect callers for producible inputs; for external
boundaries, check the input contract and existing validation. Values rejected
upstream need no further guard. Another helper's defensive code is not evidence.
Outside-diff findings need a PR-changed input making the failure reachable;
explain that dependency in the comment. Exclude untouched pre-existing problems.

Flag missing tests only for newly enabled business logic with no other coverage
and no stated branch-specific test policy. Check that policy first.

## Verify fully, explain briefly

For claims needing verification, read the relevant functions and tests, then
trace intervening callers, transformations, validation, and error handling.
Expand reads when a dependency requires it, not to complete whole files.
A shared helper or indirect call alone proves nothing; do not assume inputs
arrive unchanged or errors escape their callers. Reuse applicable evidence for
unchanged claims rather than repeating the trace after a wording edit.

Keep the connection to the anchored change clear. Include a non-obvious trigger
or intermediate step when leaving it out would make the finding confusing or
misleading, for example: "`findOne` finds no record and throws
`No record for session ...` after the schedule is built".

Before saying "everywhere" or listing affected places, check every candidate
and name the full set actually affected. A caller that reads the value but gets
the same result either way is not affected. Use a short list for three or more.
If an existing test looks as though it covers the case, name it by title and
explain why it does not.

Describe the needed behaviour rather than prescribing an implementation, unless
the fix is trivial or the human requested it. For a proposed fix, state the
exact condition and check that it preserves neighbouring paths served by the
same code. For a test request, name assertions that would fail under the
described regression, not merely assertions that pass today.

State the evidence's scope when it matters, for example, "every two-line session
inspected in the vendor's test account returned the items in this order".
Say what could not be checked, such as production; do not generalise test-account
observations into a production guarantee.

There is no stock opening or closing; order the facts to make the point clear.
Tentative wording is a tone choice, not a substitute for verification.
If the causal link is unverified, keep the concern in working notes until
checked. Evidence supports the observation; it does not require an
authoritative tone.

## Anchoring

For new inline threads, check the current diff. Anchor added/context lines inside
a hunk, not removed-only lines, using `path:start-end` headings.
Anchor the whole relevant prose construct
unless one line is the subject. For cross-file findings, use where the change
introduces the behaviour, not merely any available hunk.
Never cite line references into other files.

Without a valid anchor for a new thread, retain `path (non-inline, unposted)` and
ask how to proceed; do not invent an anchor or drop the finding.
Replies use the existing thread's anchor; they do not need a new current-diff hunk.
Keep independent fixes separate.
Repeated findings may refer back but must explain their own connection and impact.
Order by file in diff order then line, or by severity, never mixed.
Do not renumber remaining comments after removal.

## Citing third-party documentation

Use applicable verified documentation; reuse it when the claim and version
still match. A summary establishes only its stated details, not unstated
behaviour or proof that documentation is silent. A reviewer's verdict alone is
not evidence. Identify the version actually used, including client overrides;
check names/shapes against installed types or versioned schemas. Prefer
pinned-version evidence; newer-only removals or deprecations are not findings
for the pinned version.

Read and link human-facing pages, not alternate Markdown or filtered views.
Use supported version-specific URLs, never invented parameters; if unavailable,
identify the documented version and verify applicability. Verify rendered anchor
IDs. For unanchored fields, link the containing section and name the field.
Include a link when it helps the author verify or act on the point, not as a
mandatory appendix. Do not paste documentation into every comment. Quote only
when the exact wording matters, keep it short, and preserve it verbatim.
Missing required evidence stays unverified, not ready to post.

## GitHub suggestion blocks

Use `suggestion` only for a literal same-file replacement requiring no design
decision. Use the smallest changed range without unchanged enclosing code.
For cross-file, outside-diff, or judgement-dependent fixes, use prose and name
where the fix belongs. Before posting, reread the current source and refresh the
PR-head diff; verify the whole range is inside a hunk and replacement syntax is valid.

## Readiness check

Choose checks by changed meaning and available evidence, not line count.

For a reply using already-verified claims, or a wording-only revision, the author
checks the final text against the evidence and for clarity; do not launch
subagents just to repeat those checks. Confirm the supporting code, documentation
version and relevant thread context still apply. Keep a brief source reference
with each claim in the existing working notes, not a new ledger or full history.
Being published or previously approved is not evidence. Missing or stale
evidence, an unresolved reader finding, or changed meaning requires the affected
independent check below.

New review comments and new or materially changed claims require separate
fresh-context correctness and comprehensibility readers. A short reply can still
introduce a new claim. Changing "may" to "will", removing a condition, broadening
the affected set, or adding a proposed fix is not merely rewording.

Give each reader only its single-purpose instructions and the comments it must
check. Name the relevant functions, tests or documentation sections rather than
providing whole files or transcripts. Readers must ignore ambient review and
whole-file-reading guidance, load no other skills, and spawn no review layer.
Set a finite source-read or tool-call allowance in each brief; a token target
alone is not an enforced cap. Readers may follow relevant dependencies within
that allowance, then report missing evidence instead of starting a broader audit.

1. **Correctness:** provide the claims needing verification, source locations
   and any prior evidence, not just the author's conclusions. Verify the causal
   path, applicable anchor, affected set, proposed fixes against neighbouring
   paths, and requested test assertions. Use focused source reads and applicable
   vendor documentation; use authorised read-only live data for deployed-state
   claims. Absence claims need coverage of the relevant documentation, including
   separate guides; a failed search or one silent page is insufficient.
   Report evidence or gaps for each assigned claim and a verdict:
   verified, incorrect, or unverified. Label human-selected preferences honestly.
2. **Comprehensibility:** provide the comment, its anchored lines or existing
   thread, access to the PR, and the Voice and length and Terminology sections,
   never the correctness report or private reasoning. Check exact terms, missing
   causal steps, relevance, readable sentences, the supplied voice and layout,
   and an invitation to discuss rather than a verdict.
   Report specific ambiguities and a verdict: clear or needs revision. Do not
   perform a second correctness investigation.

After revision, send only the affected comments and changes to the reader whose
check was invalidated. Keep correctness and clarity workers separate; reuse a
worker only for the same purpose. Wording that preserves verified meaning gets
the author's final clarity check, not another correctness pass. An unresolved
clarity finding goes back to the clarity reader; changed meaning needs both.
Do not restart checks on unchanged comments or rerun successful checks merely
because an unchanged, ready draft is now being posted. Still refresh the posting
target and any evidence affected by intervening changes.

Keep the existing three-round limit per comment unless the human sets another
finite limit; revisions or replacement readers do not reset it. A check that
succeeds on the last permitted read or round remains valid. At a limit, keep
comments unposted only if a required check remains incomplete or failed.
Also withhold comments when a required reader or evidence is unavailable.
Report any gap and continue other authorised work. Limits never make a failed
check pass. Do not silently drop a comment or delete it:
explain a wrong finding and propose removal unless already authorised.

Before presentation, read the final comments together for clarity and repetition,
and compare them with the requested edits. Do not add a finding, remove an agreed
point, or change the requested posting action as a side effect of rewording.
Make authorised edits without another approval round; ask only about changes
not already authorised.

## File format

```
# PR #NNN review comments

Ordered by file in diff order, then line.

---

## 1. path/to/file.js:120-134

the locale default copied from `loadSettings`

a one-sided change would leave `startWorker` using a different default

Could `startWorker` use `loadSettings`? It already supplies the locale default.

---
```
