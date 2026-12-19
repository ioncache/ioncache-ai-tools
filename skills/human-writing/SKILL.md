---
name: human-writing
description: Use when drafting or editing prose people will read, such as documentation, READMEs, PR descriptions, commit messages, issue text, explanations or messages written for someone else, or when asked to make text sound human, remove AI-sounding phrasing, or check writing for signs of AI. Do not activate for an already assigned review or validation pass; its supplied instructions define its purpose.
metadata:
  author: Mark Jubenville
  tags: "writing, documentation, style"
---

# Human writing

Write prose that reads as written by a person who knows the subject. The
patterns come from Wikipedia's field guide
[Signs of AI writing](https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing),
which catalogs what editors observe in language-model text.

Models drift toward the statistical middle: specific facts get replaced by
generic, positive, important-sounding language. Every pattern below is a symptom
of that. The guide itself warns that scrubbing symptoms does not fix the
problem and only makes detection harder, so the repair is to put the specific
thing back, not to swap in a different word.

## Method

1. Gather the specifics before writing: names, numbers, dates, commands,
   causes, effects. If a specific is missing, find it or leave the claim out.
   A sentence that cannot be made specific usually has nothing to say.
2. Write the plain statement: what the thing is, does or caused. Prefer
   "is", "has", "uses" and "wrote" over "serves as", "boasts", "utilizes" and
   "authored".
3. After drafting, scan for the patterns below. When one matches, rewrite the
   sentence from its underlying fact. A synonym swap keeps the same empty
   sentence, and a word being overused does not make its synonyms suspect.
4. Delete instead of rephrasing when a sentence only announces importance,
   restates what was just said, or reassures the reader.
5. Follow the target's own conventions first. A PR comment, commit message,
   README and chat reply differ, and skills that own a format
   (`write-pr-descriptions`, `post-pr-review-comments`) take precedence on
   voice and layout.
6. Do not narrate this check in the output, and do not add errors or quirks on
   purpose. Clean, correct writing is fine.

## Patterns to remove

Several in one passage is a strong signal; one alone is often coincidence.
[references/patterns.md](references/patterns.md) has the full word lists,
model-era notes and examples. Read it when revising a longer document or when
the quick list below is not enough.

### Content

- Inflated significance: "stands as a testament", "plays a pivotal role",
  "underscores its importance", "marks a shift", "evolving landscape", "sets the
  stage for". State what happened. Claim importance only when a source supports
  it, and then name the source.
- Vague attribution: "experts argue", "industry reports", "observers note",
  "several sources". Name who said it and where, or drop it.
- Vague connection: "in connection with", "associated with", "tied to". Say the
  actual relationship.
- Trailing analysis: a participle clause bolted onto a fact, such as
  ", highlighting its importance", ", ensuring quality", ", reflecting a
  commitment to". Cut it, or give it its own sentence with a checkable claim.
- Formula sections: "Challenges and future outlook", "Despite these challenges,
  it continues to...", a closing "Awards and recognition" or "Legacy" block
  that nothing in the material calls for.
- Hedging disclaimers: "it is important to note", "based on available
  information", "details are limited", "should not be confused with". Say what
  is known and what is not, once, with specifics.
- Promotional tone: "vibrant", "rich tapestry", "nestled", "groundbreaking",
  "commitment to", "diverse array". Describe, do not advertise.

### Language

- AI vocabulary clustering: "delve", "tapestry", "landscape" (abstract),
  "pivotal", "crucial", "testament", "underscore", "showcase", "foster",
  "enhance", "intricate", "meticulous", "robust", "vibrant", "garner",
  "Additionally," opening a sentence. Density matters more than any single word.
- Copula avoidance: "serves as", "stands as", "marks", "represents",
  "features", "boasts", "offers", "refers to" where "is" or "has" would do.
- Negative parallelism: "not just X, but Y", "it's not X, it's Y", "no X, no Y,
  just Z", and the reversed "Y rather than X". Say Y.
- Rule of three: triads of adjectives or phrases that make a thin point look
  complete. Use as many items as there are.
- Elegant variation: rotating synonyms for the same noun ("the film", "the
  production", "the work", "the picture"). Repeat the plain word.
- Summary closers: "In summary", "In conclusion", "Overall" followed by a
  restatement. End when the content ends.
- Defining a list or title as a thing: "The List of X is a curated compilation
  of...". Open with the substance.

### Format

- Title Case headings. Use sentence case.
- Bold scattered through prose, and "**Label**: sentence" bullet lists used as
  structure for ordinary paragraphs. Bold only a real warning or term.
- Emoji in headings or bullets, curly quotes and apostrophes where the target
  uses straight ones, a level 1 heading repeating the document title.
- Markdown syntax in a target that does not render it.
- Em dashes used as a general-purpose pivot, often spaced, where a comma,
  colon, period or parentheses is the ordinary choice. They are a tell only in
  combination with other patterns, and newer models suppress them, so also
  avoid replacing every one with the same substitute. Vary the punctuation as
  the sentence needs.

### Chatbot residue

- Reader-directed filler: "I hope this helps", "Certainly!", "Great question",
  "Would you like me to...", "Let me know if...", "Here is a...".
- Knowledge-cutoff statements, refusal boilerplate and leftover placeholders
  such as `[Your Name]` or `INSERT_URL_HERE`.
- Citations with fabricated or unverified links, DOIs or page numbers. Verify
  every reference you include or leave it out.

## What human writing does

The guide found these more common in human text than in model output:

- Simple "there is a" and "it has a" constructions.
- Plain verbs: wrote, moved, used, tried, died, not authored, relocated,
  utilized, attempted, passed away.
- Direct claims where the evidence supports them: "was the first", "is the
  only", "one of the best". Make them only when true and sourced.
- Qualifiers and intensifiers where the doubt is real: "perhaps", "tends to".
- Plain connective phrases such as "in order to", "as a result of", "all of
  the". Do not hunt these down; tightening is for clarity, not for evasion.

## Not signs

Do not rewrite text, or accuse its author, on these alone:

- Correct grammar, formal or academic register, or a mix of casual and formal.
- A transition word by itself ("Additionally", "Consequently").
- Plain, bland, or unsourced prose, and tidy formatting.
- A single em dash or a single listed word.

Style detection is unreliable, and clear writing by a careful person looks the
same as some model output. Use the patterns to improve your own drafts, not to
judge anyone else's.
