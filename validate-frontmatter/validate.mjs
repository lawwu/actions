import { execFileSync } from 'node:child_process'
import { lstatSync, readFileSync, realpathSync } from 'node:fs'
import { basename, dirname, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { parse } from 'yaml'

export function kind(path) {
  // A skill can contain examples with their own agents/ and commands/ folders.
  if (/(^|\/)skills\/[^/]+\//.test(path)) {
    return /(^|\/)skills\/[^/]+\/SKILL\.md$/.test(path) ? 'skill' : null
  }
  if (/(^|\/)agents\/[^/]+\.md$/.test(path)) return 'agent'
  if (/(^|\/)commands\/[^/]+\.md$/.test(path)) return 'command'
  return null
}

export function problems(path, markdown, strict = true) {
  const type = kind(path)
  if (!type) return []
  const header = /^---[ \t]*\r?\n([\s\S]*?)\r?\n---[ \t]*(?:\r?\n|$)/.exec(markdown)
  if (!header) return ['Expected YAML frontmatter at the start of the file']

  // Bare globs such as **/*.ts are common in plugin metadata. Leave quoted
  // values, collections and block scalar indicators to the YAML parser.
  const source = header[1].replace(
    /^([\w-]+:[ \t]+)([*@][^\r\n]*)$/gm,
    (_, field, glob) => field + JSON.stringify(glob),
  )
  let data
  try {
    data = parse(source, { prettyErrors: false, maxAliasCount: 25 })
  } catch (error) {
    return ['Invalid YAML (' + error.message.split('\n', 1)[0] + ')']
  }
  if (!data || typeof data !== 'object' || Array.isArray(data)) return ['Expected a YAML mapping']

  const issues = []
  const hasText = value => typeof value === 'string' && value.trim().length > 0
  if (type === 'skill' && !strict) {
    return hasText(data.description) || hasText(data.when_to_use)
      ? []
      : ['Missing description or when_to_use']
  }
  if (!hasText(data.description)) issues.push('Missing description')
  if (type !== 'command' && !hasText(data.name)) issues.push('Missing name')
  if (type === 'skill') {
    if (hasText(data.name)) {
      if (data.name !== basename(dirname(path))) issues.push('Skill name must match its directory')
      if (data.name.length > 64 || !/^[a-z0-9]+(-[a-z0-9]+)*$/.test(data.name)) {
        issues.push('Use up to 64 lowercase letters, digits and single hyphens for the skill name')
      }
    }
    if (hasText(data.description) && data.description.length > 1024) {
      issues.push('Skill description exceeds 1024 characters')
    }
  }
  return issues
}

function run() {
  const { PR_BASE: base, STRICT_SKILLS: strict = 'true', GITHUB_EVENT_NAME: event } = process.env
  if (!['true', 'false'].includes(strict)) throw Error('strict-skills must be true or false')
  if (event === 'pull_request_target') throw Error('Use pull_request for frontmatter checks')
  if (event === 'pull_request' && !base) throw Error('Missing pull request base SHA')
  if (base && !/^[a-f0-9]{40}$/.test(base)) throw Error('Invalid pull request base SHA')

  // GitHub checks out the synthetic merge commit for pull_request. Its first
  // parent is the base commit. NUL delimiting keeps arbitrary filenames intact.
  const args = base
    ? ['diff', '--no-renames', '--name-only', '-z', '--diff-filter=ACMT', base, 'HEAD', '--']
    : ['ls-files', '-z', '--']
  const paths = execFileSync('git', args, { encoding: 'utf8', maxBuffer: 32 * 1024 * 1024 })
    .split('\0').filter(kind)
  let errors = 0
  for (const path of paths) {
    if (!lstatSync(path).isFile() || realpathSync(path) !== resolve(path)) {
      throw Error('Expected a regular file inside the checkout: ' + JSON.stringify(path))
    }
    for (const issue of problems(path, readFileSync(path, 'utf8'), strict === 'true')) {
      console.error(JSON.stringify(path) + ' — ' + issue)
      errors++
    }
  }
  console.log('Checked ' + paths.length + ' frontmatter files, ' + errors + ' errors.')
  if (errors) process.exitCode = 1
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) run()
