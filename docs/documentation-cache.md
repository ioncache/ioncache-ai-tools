# Documentation cache

Installation and basic usage: [../README.md](../README.md).
Disable with `docs-cache` in [configuration.md](configuration.md).

## Review-scoped source evidence

Marked root reviewers and authorized review children use `review-research-cache`, independently of
`docs-cache`. It is enabled by default. The registered review context selects a
private research directory, target root, phase and pinned snapshot. A working
directory or root session alone never activates it. No agent messaging is used.

This cache captures successful native fetch outputs immediately in PostToolUse,
without launching a model, network client or background summarizer. It does not
publish reviewer opinions. Entries contain the exact native request and result,
source URL, query, question, offsets, requested length, provenance, timestamps
and coverage limits. File references let other authorized reviewers and
adjudicators read the same evidence. Claude answers and Codex excerpts remain
reference-only; response byte counts and total line counts are not page coverage.
Native citation IDs may only work in their original session.

Supported operations are Claude `WebFetch`, single literal-URL Codex opens
(including explicit line offsets), and Copilot `web_fetch` (including raw output
and requests without an explicit length). Search, batched opens and session-local
Codex references remain uncached. Unlike the global cache, a run can capture a
volatile URL: its timestamp identifies when the source was observed, not an
assurance that the page remains current.

Keys include the host, exact request arguments, target, phase and snapshot.
Question case and spacing, versioned URLs, query strings, raw mode, offsets and
lengths are not merged. Native results are not silently truncated; records over
2 MiB are declined. A displayed hit may include only an excerpt and points to the
complete native output on disk.

Identical concurrent misses have one fetch owner. Other callers receive a
tool-specific cache denial naming the pending source file and a fixed 90-second
lease deadline. They can continue independent work, read the completed source,
or retry the same fetch once after expiry. They must not poll, message a worker
or rerun a reviewer. A terminal failed result, including Copilot's registered
`postToolUseFailure` callback, releases only its matching owner's claim; missing
callbacks recover through lease expiry. Expired or replaced owners cannot
overwrite a replacement's evidence.

The live markers below bypass completed run evidence, but cannot replace an
unexpired identical fetch. Repeating a completed cache hit also permits a native
refresh. This recovery state is separate for each host, native worker identity and review packet.
Lock waits are bounded to 250 ms. Cache and context errors report unavailability
without granting or denying native fetch permission.

When run caching is active, new evidence and questions stay run-local even if
`docs-cache` is also enabled. Existing suitable global facts can still be read,
but run evidence is never promoted to the global cache. Disabling
`review-research-cache` restores the ordinary global behavior described below,
including its question-storage and distillation costs.

The hook contract requires a resolver-established marked root or child context and a native
tool-call ID: `toolCallId` on Copilot, or `tool_use_id` on Claude and Codex.
Absent call IDs leave permissions unchanged and skip capture; they cannot
safely correlate late completions. Offline tests exercise native payload
parsing and multi-process hook boundaries with fake sources and context
resolution. They do not establish that every installed host supplies these
fields for every root or child fetch, or verify live host delivery of cache denials.

## Reuse and live fetches

Claude Code, Codex, and Copilot CLI share short facts distilled from successful
documentation fetches. Supported tools are Claude `WebFetch`, Codex single-URL
`web.run` opens, and Copilot `web_fetch`.

A cache hit supplies facts, source URL, and fetch date instead of downloading
the page again. Verified conversation facts or fresh cached facts can be reused
only when they cover the required detail and version. Summaries are not full pages.

To skip the cache, start a Claude `WebFetch` prompt with `[live]`, or add
`#live` to the URL for Codex `web.run` and Copilot `web_fetch`, which take no
prompt. The marker is case-insensitive and is never stored as part of a
question. Fragments stay on the client under RFC 3986, so `#live` should not
change the fetched page, but host acceptance of fragment URLs is unverified.
Every cache hit names the marker for its tool. Repeating the identical denied
call also fetches live, and later repeats in that session keep fetching live.
A live `WebFetch` is still an answer drawn from at most the page's first
100,000 characters; use `curl` for the raw page
(https://code.claude.com/docs/en/tools-reference).
Retry-state updates are serialized. A concurrent call that cannot acquire the
cache lock proceeds to the live fetch without changing another call's allowance.

Copilot requests need an explicit positive `max_length`. Cached chunks must
start at the same offset and cover at least the requested length. Claude
answers and Codex excerpts are reference-only summaries; URL-level requests
can reuse their stated facts, not infer page coverage. A Claude `WebFetch`
asks a question, so it is served only facts distilled for that same question,
ignoring case and spacing. Answers to other questions and page or chunk
summaries never stand in for it. Codex and Copilot requests ask no question
and keep URL-level reuse.

Codex caches a single literal HTTP(S) URL opened from the beginning. Searches,
batched operations, session-local references, line continuations, and hosted
search stay live. Claude redirects and Codex results without a matching source
stay uncached. Raw HTML, failed or empty results, and volatile pages such as
release notes, changelogs, and `/latest` always fetch live.

## Storage and model usage

The cache lives at
`${XDG_CACHE_HOME:-~/.cache}/ioncache-ai-tools/docs-cache/`, shared across
projects, sessions, and hosts. Bypass and notification state remain separate
per host and session.

Claude cache entries retain the original `WebFetch` question alongside the
distilled fact. A later hit for the same URL can show that question in another
project or host. Disable `docs-cache` before submitting sensitive questions.

Facts expire after seven days, with up to three facts per URL/chunk and a
20 MB entry budget. The summarizer is asked to aim for about 150
whitespace-separated words, and output up to a hard cap of 300 words is
accepted. Output over the cap is rejected rather than truncated into partial
facts.
New URL metadata omits userinfo, query strings, and fragments; cache keys hash
the full normalized URL. Existing files are not scrubbed.

Distillation runs outside the conversation through the originating host's CLI
and login. It uses Haiku for Claude and `gpt-6-luna` with low reasoning effort
for Codex and Copilot. These fixed model choices consume additional host usage.
Claude and Copilot distillers disable tools. Codex runs read-only with shell,
web, and native subagent tools disabled, but may expose utility tools.
The plugin suppresses its own adapters in these runs.

## Troubleshooting

Cache failures leave normal fetch permissions unchanged. Post-tool and Stop
hooks report each distinct problem once per host/session until notification
state expires. Diagnostics use host display output, not extra model context or
mandatory answer text.

Silent or noninteractive interfaces can suppress warnings. Inspect
`events.jsonl` in the cache directory for misses, hits, bypasses, marked live
fetches (`live`), stores, and distiller outcomes. `distill-status.json` holds the latest problem.

Removing the cache's contents resets it, including previously stored URL
metadata. Cache limits and cleanup do not govern the CLI's own session history.
When testing a live plugin checkout, refresh installed copies too so background
distillers use the intended adapter version.
