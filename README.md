# lawwu/actions

[![CI](https://github.com/lawwu/actions/actions/workflows/ci.yml/badge.svg)](https://github.com/lawwu/actions/actions/workflows/ci.yml)

Shared checks, a Dependabot merge policy and release workflows. The caller owns its events, concurrency, job names and token permissions. This repository owns the steps and the tests.

## Check workflows

Both composite actions check out the calling repository with credentials disabled. Run each in its own job on a fresh GitHub-hosted Ubuntu runner. Existing branch rules can keep the check names below.

```yaml
name: actions
on:
  push:
    branches: [main]
  pull_request:
permissions:
  contents: read
jobs:
  lockfile:
    name: Actions lock
    runs-on: ubuntu-latest
    steps:
      - uses: lawwu/actions/verify-actions-lock@v1.0.0

  zizmor:
    name: zizmor
    runs-on: ubuntu-latest
    steps:
      - uses: lawwu/actions/zizmor@v1.0.0
```

Run [`gh actions-lock`](https://github.com/github/gh-actions-lock) in the caller and commit `.github/workflows/actions.lock` with the workflow. Without a lockfile, use full commit SHAs for both steps.

| Action | Optional inputs | Behavior |
| --- | --- | --- |
| [verify-actions-lock](verify-actions-lock/action.yml) | `version` defaults to `v0.4.1` | Install the specified GitHub CLI extension and run `gh actions-lock --verify`. No fixes are written. |
| [zizmor](zizmor/action.yml) | `version` defaults to `1.32.0`, `path` to `.` | Scan with online audits and PR annotations. Findings fail the check. No SARIF upload. |

## Merge Dependabot updates

The [reusable workflow](.github/workflows/dependabot-merge.yml) runs only for repositories owned by `lawwu`. It accepts a verified same-repository Dependabot PR to the default branch when every update is a patch, or an open Dependabot alert links to the PR. Other version updates wait for a person.

Put this caller in `.github/workflows/dependabot-merge.yml`. The example pins the [v1.0.0 release](https://github.com/lawwu/actions/releases/tag/v1.0.0) to its full commit SHA. A caller's [lockfile does not pin reusable workflows](https://docs.github.com/en/actions/concepts/security/workflow-dependency-lockfiles). Pass no extra secrets.

```yaml
name: Dependabot merge
on:
  pull_request:
    types: [opened, reopened, synchronize, ready_for_review]
  workflow_dispatch:
    inputs:
      pull_request:
        description: Pull request number to recheck
        required: true
        type: string

permissions: {}
concurrency:
  group: dependabot-merge-${{ github.event.pull_request.number || inputs.pull_request }}
  cancel-in-progress: true

jobs:
  merge:
    if: github.event_name == 'workflow_dispatch' || github.event.pull_request.user.login == 'dependabot[bot]'
    permissions:
      actions: read
      checks: read
      contents: write
      pull-requests: write
      statuses: read
      vulnerability-alerts: read
    uses: lawwu/actions/.github/workflows/dependabot-merge.yml@85d94b04e8ab4ebeb4810c19467bf94cbfccfbdc
    with:
      pull_request: ${{ inputs.pull_request || '' }}
```

Use **Run workflow** and a PR number to retry after other checks pass. The workflow fetches fresh metadata and verifies the entire commit list on every invocation. Its [helper](internal/dependabot/merge.py) comes from the same commit as the called workflow via [GitHub's self-repository syntax](https://github.blog/changelog/2026-07-30-reference-same-repository-actions-with-self-repository-syntax/). It never checks out the proposed changes.

The job waits 30 seconds for checks to register and polls every 30 seconds, up to the two-hour job timeout. Pending checks keep it waiting. Failed checks, requested changes and head or base changes stop it. Successful, neutral and skipped checks pass. With no other checks, an eligible PR can merge after the registration delay. Require important checks in repository rules.

The squash merge is tied to the verified head commit. Where auto-merge is enabled the workflow requests it. Otherwise it asks GitHub to merge directly after checks pass. A merge by `GITHUB_TOKEN` normally does not start downstream push workflows. Consider this before using it in a repo that deploys on push.

## Preview workflows and actions

The following examples require a revision after `v1.0.0`. Replace `REVIEWED_SHA` in each example with the full commit SHA you reviewed. Keep triggers, permissions, paths and concurrency in the calling repository. Refresh the caller's lockfile after changing steps.

### Update the latest Git tag

[Example caller](examples/latest.yml) · [Reusable workflow](.github/workflows/latest-tag.yml)

Run on stable tag pushes, published releases and manual dispatches from the default branch. Keep the caller's `latest-tag` concurrency group. The helper compares numeric version components across all `vX.Y.Z` tags, including annotated tags. It does nothing when no stable versions exist or the current target is already correct.

This job needs `contents: write` and permission to update `refs/tags/latest`. It pushes only that annotated tag and checks the previously observed remote value with `--force-with-lease`. If another run changed it, rerun against fresh history. Protect the release tag namespace and restrict who can create stable tags.

### Test and publish a Docker image

[Example caller](examples/docker.yml) · [Reusable workflow](.github/workflows/docker-publish.yml)

- Pull requests build the proposed merge commit on native Linux amd64 and arm64 runners. Each job loads a local image and runs the caller's executable `scripts/docker-smoke.sh local:check <platform>` with `linux/amd64` or `linux/arm64`. These jobs have read-only repository access.
- A tag push or manual dispatch from the default branch must identify a stable tag on the default branch's history. Its root `package.json` version or `pyproject.toml` project version must match the tag. Builds use the resolved commit. For Python, set `manifest: pyproject.toml` and update the caller's path filters to cover its lockfile and entrypoint.
- After both smoke tests pass, the publish job uses `packages: write` to push a multi-architecture image to `ghcr.io/<owner>/<repo>` with provenance and an SBOM. Set `title`, `description` and optionally `license` for the image. The caller needs permission to publish to the package.
- Image tags include the full version, major.minor, nonzero major and short commit SHA. Only the highest stable version also gets `latest`. A manual backfill can move the corresponding major and minor aliases.
- `context` defaults to the repository root. It holds the Dockerfile and smoke test. When manually rebuilding a public release that predates the Dockerfile, the workflow retrieves the Dockerfile, .dockerignore, smoke test and optional `scripts/docker-entrypoint.sh` from the dispatch commit. That fallback uses an unauthenticated fetch.

### Check plugin frontmatter

[Example caller](examples/validate-frontmatter.yml) · [Composite action](validate-frontmatter/action.yml)

Run in a fresh Ubuntu job with `contents: read`. The action installs its locked YAML parser with npm lifecycle scripts disabled, then checks out the caller without persisted credentials. On `pull_request`, it compares the synthetic merge commit with the PR base, including rename destinations and skipping deletions. On a push or manual run it scans all tracked documents.

Agents require a name and description. Commands require a description. Nested agent and command examples inside a skill are ignored.

By default, a skill needs a description of up to 1,024 characters and a name matching its directory. Use up to 64 lowercase ASCII letters, digits or single separating hyphens for the name. Set `strict-skills: 'false'` for legacy skills that require only a nonempty `description` or `when_to_use`. This setting leaves agent and command checks unchanged.

## Development

```sh
python3 -m unittest discover -s tests -v
npm ci --ignore-scripts --no-audit --no-fund --prefix validate-frontmatter
node --test tests/frontmatter.test.mjs
gh actions-lock --verify
uvx zizmor .
```

Tests use Python 3.11+, Node.js 22+ and Git. The merge policy tests simulate GitHub calls and the clock. The tag tests push to a disposable local Git repository. Pull request CI builds a minimal image on both architectures without publishing it.

When changing action dependencies, pin their full SHAs in composite files and run `gh actions-lock --no-narrow` here to preserve those pins. Review the lockfile diff. Publish a new semantic version from a green commit, then review the caller updates. Roll back by restoring the previous references and lockfile together.
