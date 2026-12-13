# Comments

These rules cover inline implementation comments: notes inside code that
explain non-obvious reasoning. Docblocks, docstrings, Javadoc and other
caller-facing API documentation state a contract and follow the documentation
guidance, not the why-only rules below.

## Implementation comment rules

1. Default to no comment; add one only when a reader could not follow the
   decision without it.
2. Explain why, not what. The code already shows what it does.
3. Describe present code only, never removed, refactored or changed code; a
   later reader has no use for the history.
4. Leave out narration of the assistant's own edits ("imported function",
   "removed code", "refactored").
5. Fix unclear code instead of commenting it.

A comment must also be true of the code it sits on. A stale or wrong rationale
misleads more than a missing one, so check each comment's claim against the
implementation and its callers. If the implementation looks wrong, do not
write a comment that presents the bug as intended behavior.

## When implementation comments are useful

Add a why comment only when the reader would genuinely struggle to understand
the decision without it:

- **Non-obvious decisions**: Why this approach over alternatives
- **Edge cases**: Why special handling is needed
- **Performance trade-offs**: Why we accept certain costs
- **Magic numbers**: Why this specific value

## Implementation comment examples

```javascript
// BAD: Describing what code does
// Loop through items and sum prices
const total = items.reduce((sum, item) => sum + item.price, 0)

// BAD: Redundant with function name
// Calculate the total
function calculateTotal() {}

// BAD: Describing removed code
// Removed the old validation logic

// BAD: Mentioning refactoring
// Refactored to use new helper function

// BAD: LLM action commentary
// Imported the helper function
// Updated this section per requirements

// GOOD: Explains WHY
// Using reduce instead of forEach to avoid mutation
const total = items.reduce((sum, item) => sum + item.price, 0)

// GOOD: Explains non-obvious decision
// 0.7 threshold balances precision/recall based on historical data analysis
const DETECTION_THRESHOLD = 0.7
```

## Implementation comment checklist

- [ ] No comment added unless truly necessary
- [ ] Comment explains why, never what
- [ ] No mention of removed, refactored or changed code
- [ ] No assistant action descriptions ("imported", "removed", "refactored")
- [ ] Comment is about present behavior only
- [ ] Comment's claim matches the code
- [ ] Could not make code clearer instead of commenting
