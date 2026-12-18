# lawwu/actions

[![CI](https://github.com/lawwu/actions/actions/workflows/ci.yml/badge.svg)](https://github.com/lawwu/actions/actions/workflows/ci.yml)

Seven composite actions and five reusable workflows for CI, dependency updates, releases and publishing. The caller owns its events, concurrency, job names and token permissions. This repository owns the steps and the tests.

## Catalog

| Use case | Composite actions | Reusable workflows |
| --- | --- | --- |
| CI checks | [Verify actions.lock](verify-actions-lock/action.yml), [zizmor](zizmor/action.yml), [plugin frontmatter](validate-frontmatter/action.yml), [nbdev notebooks](test-nbdev/action.yml) | |
| Project setup | [npm ci](npm-ci/action.yml) | |
| Dependency updates | | [Patch and security](.github/workflows/dependabot-merge.yml) or [security only](.github/workflows/dependabot-security-merge.yml) |
| Releases | [Publish to PyPI](publish-pypi/action.yml) | [Docker](.github/workflows/docker-publish.yml), [latest Git tag](.github/workflows/latest-tag.yml) |
| Sites and screenshots | [Deploy to Pages](deploy-pages/action.yml) | [Capture shot.png](.github/workflows/screenshots.yml) |

Use a composite in a job's `steps`. Call a reusable workflow at the job's `uses` key. Select a single Dependabot policy per repo.

## Choose a version

Each public action and reusable workflow has its own [tags](https://github.com/lawwu/actions/tags). For example, `npm-ci/v1.0.0` names one release and `npm-ci/v1` tracks compatible updates to that action. Releasing `docker-publish` leaves both npm tags alone.

- For a composite with `actions.lock`, use the full tag, for example `lawwu/actions/npm-ci@npm-ci/v1.0.0`. Run `gh actions-lock` and commit the updated lockfile.
- For a reusable workflow or an unlocked action, use its full release commit SHA. The [examples](examples) include a trailing tag comment so reviewers can identify the version.

Each component starts at `v1.0.0` using the tested files from [the last shared release](https://github.com/lawwu/actions/releases/tag/v1.2.0). The original unprefixed releases remain available. See [Releasing a component](RELEASING.md) for the update procedure.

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
      - uses: lawwu/actions/verify-actions-lock@verify-actions-lock/v1.0.0

  zizmor:
    name: zizmor
    runs-on: ubuntu-latest
    steps:
      - uses: lawwu/actions/zizmor@zizmor/v1.0.0
```

Run [`gh actions-lock`](https://github.com/github/gh-actions-lock) in the caller and commit `.github/workflows/actions.lock` with the workflow. Without a lockfile, use full commit SHAs for both steps.

| Action | Optional inputs | Behavior |
| --- | --- | --- |
| [verify-actions-lock](verify-actions-lock/action.yml) | `version` defaults to `v0.4.1` | Install the specified GitHub CLI extension and run `gh actions-lock --verify`. No fixes are written. |
| [zizmor](zizmor/action.yml) | `version` defaults to `1.32.0`, `path` to `.` | Scan with online audits and PR annotations. Findings fail the check. No SARIF upload. |

## Merge Dependabot updates

The [reusable workflow](.github/workflows/dependabot-merge.yml) runs only for repositories owned by `lawwu`. It accepts a verified same-repository Dependabot PR to the default branch when every update is a patch, or an open Dependabot alert links to the PR. Other version updates wait for a person.

Put this caller in `.github/workflows/dependabot-merge.yml`. The example pins `dependabot-merge/v1.0.0` to its release commit. A caller's [lockfile does not pin reusable workflows](https://docs.github.com/en/actions/concepts/security/workflow-dependency-lockfiles). Pass no extra secrets.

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
    uses: lawwu/actions/.github/workflows/dependabot-merge.yml@2f94e390f7802f7df1567b60cf8ee10ade6ad76d # dependabot-merge/v1.0.0
    with:
      pull_request: ${{ inputs.pull_request || '' }}
```

Use **Run workflow** and a PR number to retry after other checks pass. The workflow fetches fresh metadata and verifies the entire commit list on every invocation. Its [helper](internal/dependabot/merge.py) comes from the same commit as the called workflow via [GitHub's self-repository syntax](https://github.blog/changelog/2026-07-30-reference-same-repository-actions-with-self-repository-syntax/). It never checks out the proposed changes.

The job waits 30 seconds for checks to register and polls every 30 seconds, up to the two-hour job timeout. Pending checks keep it waiting. Failed checks, requested changes and head or base changes stop it. Successful, neutral and skipped checks pass. With no other checks, an eligible PR can merge after the registration delay. Require important checks in repository rules.

The squash merge is tied to the verified head commit. Where auto-merge is enabled the workflow requests it. Otherwise it asks GitHub to merge directly after checks pass. A merge by `GITHUB_TOKEN` normally does not start downstream push workflows. Consider this before using it in a repo that deploys on push.

## More shared components

The [examples](examples) pin each component separately. Keep triggers, job permissions, paths, environments and concurrency in the caller. Refresh the caller's lockfile after changing steps.

### Security fixes only

[Example caller](examples/dependabot-security-merge.yml) · [Reusable workflow](.github/workflows/dependabot-security-merge.yml)

Choose this **instead of** the standard merge workflow when ordinary patch updates require review. Only an open Dependabot alert linked to a verified update can qualify. This variant requires repository auto-merge and will stop if it is disabled. It recognizes its own GitHub Actions check by app identity and run URL, so the caller can omit `actions: read`.

### Set up Python or uv

Use [actions/checkout](https://github.com/actions/checkout) with `persist-credentials: false`. Put history options such as `fetch-depth` and `filter` on checkout. Follow it with [actions/setup-python](https://github.com/actions/setup-python) for pip or [astral-sh/setup-uv](https://github.com/astral-sh/setup-uv) for uv. Keep version, project directory and cache settings on the setup step.

For example, a uv job with an Actions lockfile can run these steps.

```yaml
steps:
  - uses: actions/checkout@v7.0.1
    with:
      persist-credentials: false
  - uses: astral-sh/setup-uv@v10.4.2
    with:
      enable-cache: 'false'
  - run: uv sync --locked
  - run: uv run --locked pytest
```

### Test early nbdev 2 notebooks and build a Pages site

The [test-nbdev action](test-nbdev/action.yml) handles checkout, an isolated Python 3.12 environment, an editable install with dev extras, `nbdev_clean`, `nbdev_export` and `nbdev_test`. It stops if installation, cleanup or export changes tracked files. Use a fresh Ubuntu runner with `contents: read`. No secrets are needed. The optional `working-directory` selects a subproject.

The default `nbdev-version` is `2.1.3`. Set it to `2.0.3` for notebooks that use the older output format. Each version selects compatible fastcore and execnb releases. For projects that do not maintain generated library files, set `check-exports: 'false'` to skip just the export check. Both configurations run the [same test notebook](tests/notebooks/00_core.ipynb) in CI.

```yaml
steps:
  - uses: lawwu/actions/test-nbdev@c63cf0c9d03add941028dba88a1094b834cffee7 # test-nbdev/v1.1.0
```

For a flat site like the [notebook fixture](tests/notebooks), add `id: notebooks` and `with: { render-docs: 'true' }` to that step. The action filters temporary copies of the top-level notebooks before Quarto reads their output filenames. This keeps links like `core.html` working.

Keep `_quarto.yml` in the project root with `output-dir: _docs` and omit `ipynb-filters` to avoid filtering twice. The action copies `sidebar.yml`, `custom.yml` and `styles.css` when present.

The [cards_deck workflow](https://github.com/lawwu/cards_deck/blob/main/.github/workflows/test.yaml) checks the generated links and passes `${{ steps.notebooks.outputs.docs-directory }}` to `actions/upload-pages-artifact` on the default branch. Only the separate [deploy-pages](deploy-pages/action.yml) job needs Pages and OIDC write permissions.

### Install npm dependencies

Run [npm-ci](npm-ci/action.yml) **after checkout**. It installs Node and runs `npm ci`. Supply exactly one of `node-version` and `node-version-file`. Set `working-directory` for a subdirectory. Caching is off by default. Enable it with `cache: 'true'` for a test job, or set `ignore-scripts: 'true'` for `npm ci --ignore-scripts --no-audit --no-fund`.

```yaml
- uses: lawwu/actions/npm-ci@d038bf4e386986c4b9fb6b2b9b52d5c0280481ea # npm-ci/v1.0.0
  with:
    node-version: '24'
    working-directory: web
    cache: 'true'
```

### Deploy a Pages artifact

Upload the `github-pages` artifact in the caller's build job. The [deploy-pages action](deploy-pages/action.yml) configures and deploys it. It rejects pull request events. Keep project-specific conditions in the deploy job, especially for repositories that require a published release.

```yaml
deploy:
  needs: build
  if: github.event_name == 'push' && github.ref == 'refs/heads/main'
  runs-on: ubuntu-latest
  permissions:
    pages: write
    id-token: write
  environment:
    name: github-pages
    url: ${{ steps.deployment.outputs.page_url }}
  steps:
    - id: deployment
      uses: lawwu/actions/deploy-pages@59173ae257e522d98b2ef8600bc75237e4fa1875 # deploy-pages/v1.0.0
```

### Publish an existing Python distribution

The [publish-pypi action](publish-pypi/action.yml) runs inside a caller's dedicated publishing job, preserving the [trusted publisher](https://github.com/pypa/gh-action-pypi-publish) workflow identity. Give that job `id-token: write`, keep its environment protection and use no checkout. Build and test in a separate job that uploads the named artifact. Use `index: pypi` for tag pushes and tagged releases. Use `index: testpypi` for a manual dispatch. No API token is needed.

The job must run on a Linux x64 runner, because PyPA publishes an amd64 image only. The action downloads the artifact to `dist/` and runs PyPA's [gh-action-pypi-publish](https://github.com/pypa/gh-action-pypi-publish) v1.14.3 container, pinned by digest, with attestations on. It doesn't call that action by name. Nested inside another action, the upstream action picks its image from `github.action_repository`, so it pulls a `ghcr.io/lawwu/actions` image that doesn't exist ([actions/runner#2473](https://github.com/actions/runner/issues/2473)). `publish-pypi/v1.0.0` has that bug and fails before uploading. Use a later release.

```yaml
- uses: lawwu/actions/publish-pypi@17d44dd0fa4ce7c430d6a86671fe33a175cf203b # publish-pypi/v1.0.0
  with:
    artifact: dist
    index: pypi
```

### Capture a screenshot

[Example caller](examples/screenshots.yml) · [Reusable workflow](.github/workflows/screenshots.yml)

Check in `requirements.txt` with shot-scraper and a `shots.yml` capture plan that produces `shot.png`. The read-only job installs the project's requirements on Python 3.12, runs the capture and uploads a one-day artifact. The optional `directory` input supports fixture captures.

Write-back is off by default. With `write-back: true` and a root-level plan, a separate job can commit a changed image on pushes or manual runs on the default branch. It checks the image type, stages only `shot.png` and uses a normal fast-forward push. Other branches only capture. The caller must allow the reusable workflow's `contents: write` job. Only enable write-back when a bot push to that branch is appropriate.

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
node --test tests/*.test.mjs
gh actions-lock --verify
uvx zizmor .
```

Tests use Python 3.11+, Node.js 22+ and Git. The merge policy tests simulate GitHub calls and the clock. The tag tests push to a disposable local Git repository. CI runs the notebook tests on both supported nbdev versions. Pull request CI builds a minimal image on both architectures and captures a local sample page. Publication steps stay off during these checks.

When changing action dependencies, pin their full SHAs in composite files and run `gh actions-lock --no-narrow` here to preserve those pins. Review the lockfile diff. Follow the [release guide](RELEASING.md) for each affected component. Roll back by restoring the previous references and lockfile together.
