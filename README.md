# lawwu/actions

[![CI](https://github.com/lawwu/actions/actions/workflows/ci.yml/badge.svg)](https://github.com/lawwu/actions/actions/workflows/ci.yml)

Shared checks and a Dependabot merge policy. The caller owns its events, concurrency, job names and token permissions. This repository owns the steps and the tests.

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

## Development

```sh
python3 -m unittest discover -s tests -v
gh actions-lock --verify
uvx zizmor .
```

Tests use Python 3.11+ and the standard library. The GitHub calls and clock are simulated. CI runs both public actions from the current revision.

When changing action dependencies, pin their full SHAs in composite files and run `gh actions-lock --no-narrow` here to preserve those pins. Review the lockfile diff. Publish a new semantic version from a green commit, then review the caller updates. Roll back by restoring the previous references and lockfile together.
