# Prepare inert npm evidence

With a retained [npm inventory](NPM.md), run `python3` with the absolute path
to `../../scripts/npm_review_artifacts.py` resolved relative to this skill:

```sh
python3 /absolute/plugin/scripts/npm_review_artifacts.py "$RUN" "$PACKAGE_ID" \
  --comparison-base "$COMPARISON_BASE" --target-tip "$TARGET_TIP" --head "$HEAD_SHA"
```

The download path handles exact HTTPS public npm registry sources with
supported lockfile integrity. It checks the locked origin and the strongest
supported integrity entry before reading the package manifest. The retained
name, version, variants, observed digest and source are separate evidence.
Only regular files and directories under the npm package directory are
accepted; archives with links, special members, ambiguous paths or excessive
size remain gaps. Copies are non-executable; do not import or run them.
Workspace links, forks or other sources that cannot use this path need
manual, non-executing inspection of their exact pinned content.

If trustworthy upstream evidence identifies a GitHub release repository for
this package, pass `--release-repo OWNER/REPO`. The helper compares the
registry's published versions against every REST release page, includes
prereleases within the version interval, and records gaps for unmatched notes
or missing endpoints. By default it accepts only release tags in
`PACKAGE@VERSION` or `PACKAGE@vVERSION` form. Add `--version-only-tags` only
when upstream evidence establishes that unqualified version tags refer to
the reviewed package. Git tags alone are not published release notes. For
other repositories, unusual tags or non-semantic versions, use the
appropriate manual upstream path. Additions, removals and same-version
artifact changes do not invent a release interval.

References: https://docs.npmjs.com/cli/v11/configuring-npm/package-lock-json/,
https://github.com/npm/registry/blob/main/docs/REGISTRY-API.md and
https://docs.github.com/en/rest/releases/releases#list-releases.

Re-run with the same pins to reuse byte-checked copies and complete saved
release evidence. Use `--refresh-releases` when mutable upstream evidence
needs updating. `gaps` are explicit missing evidence, not compatibility
findings. After reviewing the copies and sources, write the package's
`release` and `source` records through the inventory helper.
