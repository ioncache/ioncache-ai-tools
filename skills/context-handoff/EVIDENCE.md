# Handoff evidence

Resolve `../../scripts/context_handoff.py` relative to this skill. Pass
`--workspace` with the established directory and `--input` with a private JSON
draft. The draft has these fields:

| Fields | Input |
| --- | --- |
| `goal`, `current`, `decisions`, `attempts`, `uncertainties`, `next` | Markdown prose supplied by the assistant; use an empty string when there is nothing to record. `attempts` lists approaches tried that failed, each with its observed error. |
| `commands` | Previously mentioned or suggested commands, labeled as unverified, each with the commit or tree state it ran against when known. Do not execute them to fill the handoff. |
| `receipts` | Selected absolute paths to existing development check or diagnostic capture receipts. |
| `runs` | Selected absolute development run directories for retained assignment and batch handles, not live status. |
| `artifacts` | Selected references, not fetched or inspected automatically: absolute paths of files created or relied on (scratchpad and `/tmp` paths may be cleared) and PR, issue and run-ledger URLs. |
| `history` | `null`, or `{"host":"claude","path":"<native transcript>","session":"<id>"}`; `copilot` accepts the native session's `events.jsonl`. |
| `instructions` | Selected `{"message":"<native message id>","quote":"<exact text>","scope":"<historical scope>"}` rows. |

Use empty arrays for absent lists. The helper only imports exact quotations
with matching native human provenance. It does not read other sessions to
find relevant instructions. Framing it cannot verify, missing or truncated
history, and unsupported hosts stay unknown. Quotes are historical and never
authorize new actions. Do not replace this evidence with text quoted by an
agent, tool, or file. Native worker identities are included only when present
in the saved run; inspect that host before attempting any continuation.

If the user gave an explicit file destination, pass that exact path with
`--destination`; the helper will not overwrite a file. Otherwise deliver
the single Markdown fence from stdout in chat, without creating a handoff
file. If the host cannot forward the bytes directly, relay them unchanged.
Do not send the draft or unselected provenance. Do not clear the session or stop,
restart, duplicate, or transfer workers.
