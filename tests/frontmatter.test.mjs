import assert from 'node:assert/strict'
import { execFileSync, spawnSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, renameSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import { kind, problems } from '../validate-frontmatter/validate.mjs'

const skill = 'plugins/demo/skills/build-preview/SKILL.md'
const doc = fields => '---\n' + fields + '\n---\nBody\n'

test('handles globs, block descriptions, and CRLF', () => {
  const text = doc('name: build-preview\ndescription: >-\n  First line\n  Second line\nfiles: **/*.ts')
  assert.deepEqual(problems(skill, text.replaceAll('\n', '\r\n')), [])
  assert.deepEqual(problems('commands/preview.md', doc('description: Preview the build')), [])
  assert.equal(problems('agents/reviewer.md', doc('description: Check a diff')).length, 1)
  assert.equal(kind('skills/one/agents/example.md'), null)
  assert.equal(kind('plugins/demo/skills/one/commands/example.md'), null)
})

test('rejects absent, duplicate, malformed and non-mapping headers', () => {
  for (const text of [
    'no header', '---\nname: bad\n', doc('- name: item'), doc('description: ['),
    doc('description: first\ndescription: second'), doc('description: "  "'),
  ]) assert.ok(problems('commands/go.md', text).length)
})

test('strict skill policy checks names and lengths without changing the basic policy', () => {
  const text = doc('name: Wrong--Name\ndescription: ' + 'x'.repeat(1025))
  assert.deepEqual(problems(skill, text, false), [])
  assert.equal(problems(skill, text).length, 3)
  assert.equal(problems(skill, doc('name: build-preview\ndescription: ' + 'x'.repeat(1024))).length, 0)
  assert.ok(problems(skill, doc('name: ' + 's'.repeat(65) + '\ndescription: Test')).length)
})

test('legacy skills may omit the name and use when_to_use without relaxing agent rules', () => {
  const legacy = doc('when_to_use: Run this before a release')
  assert.deepEqual(problems(skill, legacy, false), [])
  assert.deepEqual(problems(skill, doc('description: Publish a package'), false), [])
  assert.deepEqual(problems(skill, legacy), ['Missing description', 'Missing name'])
  assert.ok(problems(skill, doc('name: build-preview'), false).length)
  assert.ok(problems('agents/reviewer.md', legacy, false).length)
  assert.ok(problems('commands/preview.md', legacy, false).length)
})

test('a PR checks only added and changed files, including renames and unusual names', t => {
  const cwd = mkdtempSync(join(tmpdir(), 'frontmatter-'))
  t.after(() => rmSync(cwd, { recursive: true, force: true }))
  const git = (...args) => execFileSync('git', args, { cwd, encoding: 'utf8' }).trim()
  const write = (path, content) => {
    mkdirSync(dirname(join(cwd, path)), { recursive: true })
    writeFileSync(join(cwd, path), content)
  }
  git('init', '-q')
  git('config', 'user.name', 'Test')
  git('config', 'user.email', 'test@example.invalid')
  write('commands/untouched.md', 'invalid')
  write('commands/deleted.md', 'invalid')
  write('draft.md', doc('description: Ready'))
  git('add', '.')
  git('commit', '-qm', 'Base')
  const env = { ...process.env, PR_BASE: git('rev-parse', 'HEAD'), GITHUB_EVENT_NAME: 'pull_request' }
  const run = () => spawnSync(process.execPath, [fileURLToPath(new URL('../validate-frontmatter/validate.mjs', import.meta.url))], { cwd, env, encoding: 'utf8' })
  rmSync(join(cwd, 'commands/deleted.md'))
  renameSync(join(cwd, 'draft.md'), join(cwd, 'commands/new name\nhere.md'))
  git('add', '-A')
  git('commit', '-qm', 'Rename and delete')
  const ok = run()
  assert.equal(ok.status, 0, ok.stderr)
  assert.match(ok.stdout, /Checked 1 frontmatter files/)
  write(skill, 'invalid')
  git('add', '.')
  git('commit', '-qm', 'Invalid document')
  assert.equal(run().status, 1)
  rmSync(join(cwd, skill))
  symlinkSync('missing', join(cwd, skill))
  git('add', '.')
  git('commit', '-qm', 'Alias')
  assert.match(run().stderr, /regular file/)
})
