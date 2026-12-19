# Pattern reference

Source: Wikipedia, [Signs of AI writing](https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing),
an advice page from WikiProject AI Cleanup. Its signs are observations, not
rules. Humans write this way too, and the strongest signal is several patterns
together. Use this list to revise your own drafts.

Contents:

- [Content](#content)
- [Vocabulary](#vocabulary)
- [Grammar and rhythm](#grammar-and-rhythm)
- [Format](#format)
- [Chatbot residue and placeholders](#chatbot-residue-and-placeholders)
- [Historical patterns](#historical-patterns)
- [Fixing a flagged sentence](#fixing-a-flagged-sentence)

## Content

The common cause is regression to the mean: a specific fact is replaced by
generic positive language. Example from the guide: "inventor of the first
train-coupling device" becomes "a revolutionary titan of industry".

| Pattern | Watch for | Repair |
| --- | --- | --- |
| Significance and legacy | "stands/serves as", "is a testament/reminder", "a pivotal/crucial/key role/moment", "underscores/highlights its importance", "reflects broader", "setting the stage for", "key turning point", "evolving landscape", "focal point", "indelible mark", "deeply rooted" | State the event or effect. Drop the claim of importance unless a named source makes it. |
| Influence on discussion | "has shaped conversations/debate about" | Name who was influenced and how. |
| Notability and media | "independent coverage", "local/regional/national media outlets", "cited/featured/profiled in", listing outlets instead of what they said | Say what a source reported, not that sources exist. |
| Identification by databases | "records/listings/filings identify X as", "is listed in" for trivial facts | State the fact and cite the source once. |
| Online presence | "maintains an active digital presence", "social media presence" | Cut, or name the actual channel and what it is used for. |
| Trailing analysis | participle clauses: "highlighting", "underscoring", "emphasizing", "ensuring", "reflecting", "symbolizing", "contributing to", "cultivating", "fostering", "encompassing", "enhancing", "valuable insights", "align/resonate with" | Remove the clause or make it a separate, checkable sentence. Do not attach a claim to a source that does not make it. |
| Vague connection | "in connection with", "connected to", "in association with", "particularly associated with" | Name the relationship: founded, funded, wrote, reports to. |
| Vague attribution | "industry reports", "observers have cited", "experts argue", "some critics argue", "several sources" with few cited, "such as" before an exhaustive-looking list | Name the source and what it said, or cut. Do not present one source as several. |
| Outline conclusions | "Despite its... faces several challenges...", "Despite these challenges", "Challenges and Legacy", "Future Outlook" | Include a challenge only when there is a concrete one, stated concretely. |
| Awards section | "Awards and recognition" or "Recognition" in material with no awards to report | Omit the section. |
| Hedging disclaimers | "it's important to note", "it is crucial to differentiate", "based on available information", "details are limited", "not widely documented", "should not be confused with", "maintains a low profile" | Say what is known and what is not, specifically, once. |

## Vocabulary

Words that language models overuse relative to people. Density is the signal:
one or two can be coincidence, many in one passage is one of the strongest
tells. The guide stresses these are specific words; their synonyms are not
implicated, and context matters ("underscore" can be literal).

Core list: Additionally (opening a sentence), align with, boasts (meaning
"has"), bolstered, crucial, deep dive, delve, emphasizing, enduring, enhance,
fostering, garner, highlight (verb), interplay, intricate/intricacies,
landscape (abstract noun), meticulous/meticulously, pivotal, robust, showcase,
tapestry (abstract noun), testament, underscore (verb), valuable, vibrant.

Drift over time, roughly:

- 2023 to mid-2024: delve, tapestry, testament, pivotal, intricate, garner,
  meticulously, interplay, landscape, plus "key".
- Mid-2024 to mid-2025: align with, fostering, highlighting, showcasing,
  enhance, enduring.
- Mid-2025 onward: emphasizing, enhance, highlighting, showcasing, and the
  notability and media phrasing above. Later models are reported to lean on
  words such as challenge, leverage, foster, prioritize, multifaceted,
  practical, steady, quietly, dependable, with short sentences of similar length
  and heavy comma and period use. The guide marks that source as unreliable.
- Some models have their own habits; Grok overuses "causal", "empirical",
  "correlate" and "underscore".

Since the list shifts, treat it as a prompt to ask "is this sentence
specific?", not as a ban list.

## Grammar and rhythm

- Copula avoidance: "serves as", "stands as", "marks", "functions as",
  "operates as", "represents a", "boasts/features/maintains/offers a",
  "refers to". Also elaborate forms such as "ventured into politics as a
  candidate" for "was a candidate", "began his career as" for "was". Plain
  "is", "are" and "has" are the human default. (Present perfect "has been
  featured" is normal.)
- Negative parallelism, in three shapes:
  - "not just X, but also Y", "not only... but", "it is not just X, it's Y"
  - "not X, but Y", "it's not X, it's Y", "no X, no Y, just Z"
  - "Y rather than X", reportedly common in recent output
  Say the positive claim directly. Contrast is fine when someone really holds
  the mistaken view you are correcting.
- Rule of three: "adjective, adjective, adjective" or three short parallel
  phrases, used to make a shallow point look comprehensive. It is a stronger
  tell in places people rarely decorate, such as commit messages.
- Elegant variation: synonyms rotated to avoid repeating a noun. Repeat the
  word people would repeat.
- Section summaries: "In summary", "In conclusion", "Overall", or a closing
  paragraph that restates the section.
- Title-as-noun openings: "X refers to...", "The list of Y is a curated
  compilation of...". Start with what the subject is.

## Format

- Title Case headings instead of sentence case.
- Frequent bold in running prose; bullet lists whose items start with a bold
  label and colon, used where a paragraph would do.
- Emoji at the start of headings or bullets.
- Curly quotation marks and apostrophes where straight ones are standard.
- A level 1 heading that repeats the title, or several level 1 headings.
- Markdown (asterisks, hash headings, dividers, fenced blocks) pasted into a
  medium that does not render it.
- Em dashes where humans would use commas, parentheses, colons or hyphens,
  especially spaced and in "punched up" parallelisms. The guide calls this most
  useful in combination with other signs, and notes newer models are tuned to
  avoid it, which leaves uniform commas and periods as a different tell.

## Chatbot residue and placeholders

- Collaborative filler: "I hope this helps", "Of course!", "Certainly!",
  "You're absolutely right!", "Would you like...", "let me know", "here is a...".
- Knowledge-cutoff statements: "as of my last knowledge update".
- Refusal boilerplate: "As an AI language model".
- Placeholders left in: "[Your Name]", "[Year]", "INSERT_SOURCE_URL_HERE",
  "2025-XX-XX", example.com subpages used as sources.
- Hidden instructions to the editor ("add citations before publishing").
- Tracking parameters on links such as `utm_source=chatgpt.com`, which show the
  link came from a chatbot; strip them.
- Citation defects: links that 404, complete citations that point to a
  homepage, invalid DOIs or ISBNs, DOIs resolving to unrelated papers, books
  cited without page numbers for claims they do not contain. Check every
  reference.
- Edit and commit summaries that only assure policy compliance ("adheres to",
  "ensured", "preserving", "enhanced") or list that sources were added.

## Historical patterns

Common in older models and still seen where cheap or old models run.

- Promotional prose (2023 to 2025): "boasts a", "vibrant", "rich", "profound",
  "showcasing", "exemplifies", "commitment to", "natural beauty", "nestled",
  "in the heart of", "groundbreaking", "renowned", "diverse array".
- Added "Conclusion" sections and paragraph-ending restatements.
- Abrupt cut-offs at a token limit.
- Stale access dates on citations.

## Fixing a flagged sentence

1. Ask what fact the sentence is meant to convey.
2. If there is one, state it with the name, number or cause. If two facts are
   hiding in it, write two sentences.
3. If there is none, delete the sentence.
4. Reread the paragraph for rhythm. Uniform sentence length, tidy triplets and
   an upbeat closing line are each worth a second look.

Example:

- Before: "The new cache stands as a testament to the team's commitment to
  performance, significantly enhancing the user experience."
- After: "The cache cut median page load from 1.8 s to 0.6 s."

If you do not have the numbers, the honest edit is "The cache speeds up page
loads", or nothing.
