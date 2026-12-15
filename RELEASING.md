# Releasing a component

Each top-level action and each reusable workflow has a separate release history. Use the action directory or the workflow filename without `.yml` as the tag prefix. The repository-wide `v1.0.0`, `v1.1.0` and `v1.2.0` tags remain available to older callers.

## Pick the components

Review the diff since the last release of each affected component. Include internal helpers, transitive dependencies and the lockfile. For example, a change to `internal/dependabot` can affect both merge workflows. A change to `checkout-uv` can affect `test-nbdev` through its `$/checkout-uv` step. The [self-repository syntax](https://github.blog/changelog/2026-07-30-reference-same-repository-actions-with-self-repository-syntax/) resolves at the calling component's commit.

Use a patch for a compatible fix, a minor version for a compatible feature and a new major version for breaking changes. Review the [existing tags](https://github.com/lawwu/actions/tags). Only release components whose behavior or dependencies changed.

## Preview and publish

Start at the root of a full clone with `origin` pointing to `lawwu/actions`. Fetch the latest main branch and select a commit whose CI passed. In this example, `npm-ci/v1.0.1` is the next patch.

```sh
git fetch origin main
source_commit=$(git rev-parse origin/main)
python3 scripts/release.py npm-ci v1.0.1 --source "$source_commit"
```

Review the source and both tag names in the preview. Add `--publish` to publish that pair.

```sh
python3 scripts/release.py npm-ci v1.0.1 --source "$source_commit" --publish
git ls-remote --tags origin 'refs/tags/npm-ci/*'
```

The [release command](scripts/release.py) checks that the source is on main. It creates a distinct commit with the same file tree for each component, so a SHA pin identifies one component's release history. The first parent is the tested source. The previous release of the same major, when present, is the second parent. Publication leaves the working tree and main branch alone.

The exact annotated tag is create-only. The major alias can move only if it still has the value observed during the check. Both updates go to the remote atomically. If a concurrent release wins, fetch and review the latest tags before trying again. The command prints the full release SHA and tag for callers. A separate GitHub Release is optional.

## Update callers

1. In a locked action step, change the version after `@` to the new component tag. Run `gh actions-lock` and `gh actions-lock --verify` in that repository.
2. In an unlocked step or any reusable workflow call, pin the full release SHA and add `# npm-ci/v1.0.1` or the matching component tag. [Workflow dependency lockfiles](https://docs.github.com/en/actions/concepts/security/workflow-dependency-lockfiles) cover steps only.
3. Update the affected README or example pins. Verify the caller's checks and any release-specific conditions before merging.

To roll back, restore the previous caller references and lockfile together. Publish fixes under a new version. Never move an existing patch tag.
