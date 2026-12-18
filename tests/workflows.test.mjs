import assert from 'node:assert/strict'
import { execFileSync, spawnSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import test from 'node:test'

const { parse } = createRequire(new URL('../validate-frontmatter/package.json', import.meta.url))('yaml')
const yaml = path => parse(readFileSync(new URL('../' + path, import.meta.url), 'utf8'))
const workflow = name => yaml('.github/workflows/' + name + '.yml')
const steps = name => yaml(name + '/action.yml').runs.steps
const run = (script, env, cwd) =>
  spawnSync('bash', ['-eo', 'pipefail', '-c', script], {
    cwd, env: { PATH: process.env.PATH, ...env }, encoding: 'utf8',
  })

test('each merge entry point fixes its policy and never checks out proposed code', () => {
  for (const [file, mode] of [
    ['dependabot-merge', 'patch-or-security'],
    ['dependabot-security-merge', 'security-only'],
  ]) {
    const job = workflow(file).jobs.merge
    assert.equal(job.steps.length, 1)
    assert.equal(job.steps[0].uses, '$/internal/dependabot')
    assert.equal(job.steps[0].env.MERGE_POLICY, mode)
    assert.equal(job.permissions.actions, mode === 'security-only' ? undefined : 'read')
  }
})

test('Pages and PyPI cannot deploy from pull request events', () => {
  for (const event of ['pull_request', 'pull_request_target', 'workflow_run']) {
    const env = { GITHUB_EVENT_NAME: event, GITHUB_REF: 'refs/tags/v1.0.0' }
    assert.equal(run(steps('deploy-pages')[0].run, env).status, 1)
    for (const index of ['pypi', 'testpypi']) {
      assert.equal(run(steps('publish-pypi')[0].run, { ...env, RUNNER_OS: 'Linux', INDEX: index, ARTIFACT: 'dist' }).status, 1)
    }
  }
  const pages = yaml('deploy-pages/action.yml')
  assert.equal(pages.outputs.page_url.value, '${{ steps.deploy.outputs.page_url }}')
  for (const event of ['push', 'workflow_dispatch', 'release']) {
    assert.equal(run(pages.runs.steps[0].run, { GITHUB_EVENT_NAME: event }).status, 0)
  }
})

test('PyPI accepts tagged push or release, TestPyPI only accepts manual builds', () => {
  const guard = steps('publish-pypi')[0].run
  const check = (index, event, ref, artifact = 'dist', os = 'Linux') =>
    run(guard, { INDEX: index, GITHUB_EVENT_NAME: event, GITHUB_REF: ref, ARTIFACT: artifact, RUNNER_OS: os }).status
  assert.equal(check('pypi', 'push', 'refs/tags/v1.0.0'), 0)
  assert.equal(check('pypi', 'release', 'refs/tags/v1.0.0'), 0)
  assert.equal(check('pypi', 'push', 'refs/heads/main'), 1)
  assert.equal(check('pypi', 'workflow_dispatch', 'refs/tags/v1.0.0'), 1)
  assert.equal(check('testpypi', 'workflow_dispatch', 'refs/heads/main'), 0)
  assert.equal(check('testpypi', 'push', 'refs/tags/v1.0.0'), 1)
  assert.equal(check('other', 'release', 'refs/tags/v1.0.0'), 1)
  assert.equal(check('pypi', 'release', 'refs/tags/v1.0.0', ''), 1)
  assert.equal(check('pypi', 'release', 'refs/tags/v1.0.0', 'dist', 'macOS'), 1)
})

test('PyPI publishing runs the digest-pinned PyPA image with every upstream input', () => {
  // Nested pypa/gh-action-pypi-publish derives its image from github.action_repository,
  // which names this repository (actions/runner#2473). Run PyPA's image directly.
  const publish = steps('publish-pypi').at(-1)
  assert.match(publish.uses, /^docker:\/\/ghcr\.io\/pypa\/gh-action-pypi-publish@sha256:[0-9a-f]{64}$/)
  // twine-upload.sh runs with `set -u` and a docker:// step gets no input defaults.
  const inputs = ['user', 'password', 'repository-url', 'packages-dir', 'verify-metadata',
    'skip-existing', 'verbose', 'print-hash', 'attestations']
  assert.deepEqual(Object.keys(publish.with).sort(), [...inputs].sort())
  assert.equal(publish.with.user, '__token__')
  assert.equal(publish.with.password, '')
  assert.equal(publish.with['packages-dir'], 'dist')
  assert.equal(publish.with.attestations, 'true')
  assert.equal(steps('publish-pypi')[1].with.path, 'dist/')

  const smoke = workflow('ci').jobs.pypi.steps.find(step => step.uses?.startsWith('docker://'))
  assert.equal(smoke.uses, publish.uses)
  assert.deepEqual(Object.keys(smoke.with).sort(), [...inputs].sort())
})

test('npm ci requires exactly one Node source and explicit boolean flags', () => {
  const valid = { VERSION: '24', CACHE: 'false', IGNORE_SCRIPTS: 'true' }
  const check = overrides => run(steps('npm-ci')[0].run, { ...valid, ...overrides }).status
  assert.equal(check({}), 0)
  assert.equal(check({ VERSION: '', VERSION_FILE: 'app/.nvmrc' }), 0)
  assert.equal(check({ VERSION_FILE: '.nvmrc' }), 1)
  assert.equal(check({ VERSION: '' }), 1)
  assert.equal(check({ CACHE: 'yes' }), 1)
  assert.equal(check({ IGNORE_SCRIPTS: 'oops' }), 1)
})

test('Docker metadata sees the release tag on a shallow SHA checkout, including manual backfills', t => {
  const { check, publish } = workflow('docker-publish').jobs
  for (const job of [check, publish]) {
    assert.equal(job.steps[0].with.ref, '${{ needs.resolve.outputs.revision }}')
  }
  const meta = publish.steps.findIndex(step => step.uses?.startsWith('docker/metadata-action@'))
  assert.ok(meta > 0)
  assert.equal(publish.steps[meta].with.context, 'git')
  const restore = publish.steps.slice(1, meta).find(step => step.env?.RELEASE_TAG)
  assert.ok(restore, 'the publish job must supply a named ref before Docker reads its Git context')
  assert.equal(restore.env.RELEASE_TAG, '${{ needs.resolve.outputs.ref }}')

  const root = mkdtempSync(join(tmpdir(), 'docker-publish-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  const git = (...args) => execFileSync('git', args, { cwd: root, encoding: 'utf8' }).trim()
  git('init', '-q', '-b', 'main')
  git('config', 'user.name', 'Test')
  git('config', 'user.email', 'test@example.invalid')
  git('config', 'commit.gpgsign', 'false')
  git('commit', '-qm', 'Release', '--allow-empty')
  const revision = git('rev-parse', 'HEAD')
  git('commit', '-qm', 'Newer work on main', '--allow-empty')

  for (const event of ['push', 'workflow_dispatch']) {
    const checkout = (...args) => git('-C', event, ...args)
    git('init', '-q', event)
    checkout('fetch', '-q', '--no-tags', '--depth=1', '..', revision)
    checkout('checkout', '-q', '--detach', 'FETCH_HEAD')
    assert.equal(checkout('tag', '--points-at', 'HEAD'), '')
    const result = run(restore.run, {
      HOME: root, RELEASE_TAG: 'v0.31.0', GITHUB_EVENT_NAME: event,
      GITHUB_SHA: event === 'push' ? revision : git('rev-parse', 'main'),
    }, join(root, event))
    assert.equal(result.status, 0, result.stderr)
    assert.equal(checkout('tag', '--points-at', 'HEAD'), 'v0.31.0')
    assert.equal(checkout('rev-parse', 'HEAD'), revision)
  }
  assert.equal(git('tag'), '') // Only the publish checkout gets a tag.
})

test('only the opt-in write job can save screenshots and it pushes only a changed image', t => {
  const shots = workflow('screenshots')
  assert.equal(shots.on.workflow_call.inputs['write-back'].default, false)
  assert.deepEqual(shots.permissions, { contents: 'read' })
  assert.equal(shots.jobs.capture.steps[0].with['persist-credentials'], false)
  assert.equal(shots.jobs.commit.permissions.contents, 'write')
  assert.match(shots.jobs.commit.if, /default_branch/)
  assert.match(shots.jobs.commit.if, /inputs.write-back/)
  assert.doesNotMatch(shots.jobs.commit.if, /pull_request/)
  const root = mkdtempSync(join(tmpdir(), 'screenshots-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  const cwd = join(root, 'repo')
  mkdirSync(cwd)
  const git = (...args) => execFileSync('git', args, { cwd, encoding: 'utf8' }).trim()
  git('init', '--quiet', '--bare', '-b', 'main', '../remote')
  git('init', '--quiet', '-b', 'main')
  git('config', 'commit.gpgsign', 'false')
  git('config', 'user.name', 'Test')
  git('config', 'user.email', 'test@example.invalid')
  git('commit', '--allow-empty', '-qm', 'Base')
  git('remote', 'add', 'origin', '../remote')
  git('push', '-q', 'origin', 'main')
  mkdirSync(join(root, 'capture'))
  const image = join(root, 'capture', 'shot.png')
  const save = () => run(shots.jobs.commit.steps.at(-1).run,
    { RUNNER_TEMP: root, GITHUB_REF: 'refs/heads/main', HOME: root }, cwd)
  writeFileSync(join(cwd, 'untracked'), 'should never be committed')
  writeFileSync(image, 'this is not a screenshot')
  assert.equal(save().status, 1)
  const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=', 'base64')
  writeFileSync(image, png)
  const pushed = save()
  assert.equal(pushed.status, 0, pushed.stderr)
  assert.equal(git('--git-dir=../remote', 'ls-tree', '--name-only', 'main'), 'shot.png')
  const first = git('rev-parse', 'HEAD')
  assert.equal(save().status, 0)
  assert.equal(git('rev-parse', 'HEAD'), first)
  // A concurrent update must survive a stale run.
  git('commit', '--allow-empty', '-qm', 'Somebody else')
  git('push', '-q', 'origin', 'main')
  const newer = git('rev-parse', 'HEAD')
  git('checkout', '-q', '--detach', first)
  writeFileSync(image, Buffer.concat([png, Buffer.from('changed')]))
  assert.notEqual(save().status, 0)
  assert.equal(git('--git-dir=../remote', 'rev-parse', 'main'), newer)
})
