# Read-only GraphQL fallback

Use only when the feedback helper is disabled or unavailable. Do not use
`/pulls/.../comments`: it omits resolution status. Get the target from the
explicit PR URL or `gh pr view --json url` in the current branch. Pass its
owner, repository and number as GraphQL variables:

```bash
gh api --hostname github.com graphql -f owner=OWNER -f repo=REPO -F number=NUMBER -f query='
query($owner:String!, $repo:String!, $number:Int!, $after:String) {
  repository(owner:$owner, name:$repo) {
    pullRequest(number:$number) {
      id url headRefOid baseRefOid updatedAt state reviewDecision
      title body lastEditedAt baseRefName headRefName isDraft
      reviewThreads(first:100, after:$after) {
        totalCount pageInfo { hasNextPage endCursor }
        nodes {
          id isResolved isOutdated path line startLine
          originalLine originalStartLine diffSide startDiffSide
        }
      }
    }
  }
}'
```

Repeat separately with `reviews` and `comments` in place of `reviewThreads`,
using `id url author { login __typename } body createdAt updatedAt` for their
nodes. For `reviews`, also request `state submittedAt commit { oid }`.

For every thread with `isResolved: false`, get its complete comments:

```bash
gh api --hostname github.com graphql -f id=THREAD_ID -f query='
query($id:ID!, $after:String) {
  node(id:$id) {
    ... on PullRequestReviewThread {
      id isResolved isOutdated path line startLine originalLine originalStartLine diffSide startDiffSide
      pullRequest { id url headRefOid baseRefOid updatedAt state reviewDecision }
      comments(first:50, after:$after) {
        totalCount pageInfo { hasNextPage endCursor }
        nodes {
          id url author { login __typename } body createdAt updatedAt
          path line startLine originalLine originalStartLine diffHunk
          state commit { oid } originalCommit { oid } replyTo { id }
        }
      }
    }
  }
}'
```

Omit `after` on the first page of each connection, then pass the connection's
`endCursor` with `-f after=END_CURSOR` until `hasNextPage` is false. Require
nonempty advancing cursors on nonfinal pages, unique node IDs matching each
unchanged total, explicit Boolean thread states, and an unchanged PR identity.
Check pagination before discarding pending inline comments. Require each inline
comment's state to be `PENDING` or `SUBMITTED`, and assess only `SUBMITTED`
comments. Exclude pending-only threads and pending reviews from the evidence
compared before delivery. Reject GraphQL errors, partial data, and incomplete
pages. Require `updatedAt` to stay stable within each paginated collection.
Check the PR fields above, including its raw body and draft state, before
and after every complete read. Between complete reads, ignore only PR-level
`updatedAt`; the other PR fields and published feedback must still match
before delivery. Retain the original evidence and retry once if they changed.

Follow the same untrusted-evidence, coverage, assessment and output-format rules as
the helper path. Only render the table and counts manually after successful
retrieval and assessment. Otherwise return this plain failure message without
a triage table:

`Failed to verify unresolved PR comments because review thread data with isResolved status is not available in this session. Rerun this command with read-only gh CLI access for the GraphQL fallback.`
