#!/usr/bin/env node
// Wraps the git worktree add command and applies the repo's
// .worktree-setup.json, so a new worktree isn't missing untracked local
// config, generated caches, or per-repo setup steps that the main worktree has.
//
// Usage: node create-worktree.js <same args you'd pass to the git command>
// Self-test: node create-worktree.js --self-test
//
// A repo with no .worktree-setup.json gets one written with generic defaults
// (Claude Code local config symlinks) on first use, so the file is always
// there to extend with repo-specific copies, symlinks and commands.

const { execFileSync, spawnSync } = require('child_process')
const fs = require('fs')
const path = require('path')

const SETUP_FILE = '.worktree-setup.json'

/**
 * @typedef {Object} AfterCopyEntry
 * @property {string} path - Destination, relative to the worktree root
 * @property {string} content - File body; `${worktreePath}` and `${mainRoot}` are expanded
 * @typedef {Object} WorktreeSetup
 * @property {string[]} [copies]
 * @property {AfterCopyEntry[]} [afterCopy]
 * @property {string[]} [symlinks]
 * @property {string[]} [commands]
 * @property {string} [worktreeDirectory] - Directory, relative to the main worktree root, that every new worktree must be created inside
 */

const DEFAULT_SETUP = {
  copies: [],
  afterCopy: [],
  symlinks: [
    '.claude/settings.local.json',
    '.claude/ioncache-ai-tools.local.json',
    '.claude/hooks',
    'CLAUDE.local.md',
    '.claude/hookify.*.local.md',
    '.github/copilot/settings.local.json',
    '.github/copilot/ioncache-ai-tools.local.json'
  ],
  commands: []
}

/**
 * Reads unquoted worktree paths, including paths containing line breaks.
 * @param {string} cwd - Directory within the repository
 * @returns {string[]} Registered paths, with the main worktree first
 * @throws {Error} If Git cannot list the worktrees
 * @example
 * const roots = listWorktrees('/repo')
 */
function listWorktrees(cwd) {
  const out = execFileSync('git', ['worktree', 'list', '--porcelain', '-z'], {
    cwd,
    encoding: 'utf8'
  })
  return out
    .split('\0')
    .filter((line) => line.startsWith('worktree '))
    .map((line) => line.slice('worktree '.length))
}

/**
 * Finds the destination operand without inferring ownership from other worktrees.
 * Git still validates the complete invocation before any setup is applied.
 * @param {string[]} args - Arguments following git worktree add
 * @returns {string} Requested destination, relative to the invocation directory
 * @throws {Error} If the destination operand is missing
 * @example
 * const destination = worktreeDestination(['-b', 'feature', '../feature'])
 */
function worktreeDestination(args) {
  for (let index = 0; index < args.length; index += 1) {
    const argument = args[index]
    if (argument === '--') {
      if (args[index + 1]) return args[index + 1]
      break
    }
    if (!argument.startsWith('-') || argument === '-') return argument
    if (/^-[qfdt]*[bB]$/.test(argument) ||
        (argument.startsWith('--') && '--reason'.startsWith(argument))) {
      index += 1
    }
  }
  throw new Error('Missing worktree destination; pass a path after the add options and retry')
}

function escapeRegExp(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

// Only a single `*` wildcard within one path segment is supported - the one
// real use case is matching a set of sibling files (e.g. `rules.*.local.md`).
function expandGlob(root, pattern) {
  if (!pattern.includes('*')) return [pattern]

  const dir = path.dirname(pattern)
  const base = path.basename(pattern)
  const regex = new RegExp('^' + base.split('*').map(escapeRegExp).join('.*') + '$')
  const absDir = path.join(root, dir)
  if (!fs.existsSync(absDir)) return []

  return fs
    .readdirSync(absDir)
    .filter((name) => regex.test(name))
    .map((name) => path.join(dir, name))
}

/**
 * Reads the repo's setup file, writing the generic default first if none exists.
 *
 * @param {string} mainRoot - Absolute path of the main worktree
 * @returns {WorktreeSetup} Parsed setup config
 * @throws {SyntaxError} When an existing setup file is not valid JSON
 *
 * @example
 * const config = loadSetup('/Users/mark/projects/my-repo')
 * // config.copies, config.afterCopy, config.symlinks, config.commands
 */
function loadSetup(mainRoot) {
  const configPath = path.join(mainRoot, SETUP_FILE)
  if (fs.existsSync(configPath)) {
    return JSON.parse(fs.readFileSync(configPath, 'utf8'))
  }
  fs.writeFileSync(configPath, JSON.stringify(DEFAULT_SETUP, null, 2) + '\n')
  console.log(
    `create-worktree: wrote default ${SETUP_FILE} to ${mainRoot} - extend it with repo-specific copies, symlinks and commands`
  )
  return DEFAULT_SETUP
}

/**
 * Reads the directory the repo requires new worktrees to live in, without
 * creating a setup file as a side effect.
 *
 * @param {string} mainRoot - Absolute path of the main worktree
 * @returns {string | null} Absolute directory, or null when the repo does not constrain the location
 * @throws {Error} If the setting is not a non-empty string or escapes the main worktree
 *
 * @example
 * requiredWorktreeDirectory('/repo') // '/repo/.worktrees'
 */
function requiredWorktreeDirectory(mainRoot) {
  const configPath = path.join(mainRoot, SETUP_FILE)
  if (!fs.existsSync(configPath)) return null
  const { worktreeDirectory } = JSON.parse(fs.readFileSync(configPath, 'utf8'))
  if (worktreeDirectory === undefined) return null
  if (typeof worktreeDirectory !== 'string' || !worktreeDirectory.trim()) {
    throw new Error(`${SETUP_FILE} worktreeDirectory must be a non-empty path relative to the main worktree`)
  }
  return resolveWithinRoot(mainRoot, worktreeDirectory)
}

/**
 * Rejects a destination outside the repo's required worktree directory before
 * Git creates anything, and names a destination that would be accepted.
 *
 * @param {string} cwd - Directory the destination is relative to
 * @param {string} destination - Requested worktree path
 * @param {string} directory - Absolute directory every worktree must be inside
 * @returns {void}
 * @throws {Error} If the destination is the directory itself or outside it
 *
 * @example
 * assertInsideWorktreeDirectory('/repo', '.worktrees/feature', '/repo/.worktrees')
 */
function assertInsideWorktreeDirectory(cwd, destination, directory) {
  const resolved = path.resolve(cwd, destination)
  const relative = path.relative(directory, resolved)
  if (relative && relative !== '..' && !relative.startsWith(`..${path.sep}`) && !path.isAbsolute(relative)) return
  throw new Error(
    `${SETUP_FILE} requires worktrees inside ${directory}, but the destination is ${resolved}. ` +
    `Retry with a destination inside it, for example ${path.join(directory, path.basename(resolved) || 'name')}`
  )
}

/**
 * Runs a repo's post-create setup commands in the new worktree, in order.
 * The first failing command stops the run and exits the process; every item
 * applied so far (including from earlier setup steps) is reported first, so
 * a half-applied setup is visible rather than silently skipped.
 *
 * @typedef {Object} RunSetupCommandsOptions
 * @property {WorktreeSetup} config - Parsed setup config
 * @property {string} worktreePath - Absolute path of the new worktree
 * @property {(text: string) => string} expand - Substitutes `${worktreePath}`/`${mainRoot}` placeholders
 * @property {string[]} applied - Descriptions of setup already applied; mutated with one entry per command run
 *
 * @param {RunSetupCommandsOptions} options
 * @returns {void}
 */
function runSetupCommands({ config, worktreePath, expand, applied }) {
  for (const command of config.commands || []) {
    const expanded = expand(command)
    const result = spawnSync(expanded, { cwd: worktreePath, shell: true, stdio: 'inherit' })
    if (result.status !== 0) {
      report(applied, worktreePath)
      console.error(`create-worktree: command failed (exit ${result.status}): ${expanded}`)
      process.exit(result.status ?? 1)
    }
    applied.push(`ran ${expanded}`)
  }
}

/**
 * Confirms `absPath`'s real, symlink-resolved location stays within
 * `resolvedRoot`. A lexically-safe path (no literal `..`) can still land
 * outside root if a symlink anywhere along it redirects there, so this
 * resolves the nearest existing entry, including dangling symlinks.
 * Dangling links are rejected because a later write could create their
 * targets outside the validated directory.
 *
 * @param {string} resolvedRoot - Root directory, already path.resolve'd
 * @param {string} absPath - Absolute path to check
 * @param {string} rel - Original relative path, for the error message
 * @returns {void}
 * @throws {Error} If a symlink is dangling or redirects the real path outside root,
 * or the filesystem cannot be inspected
 *
 * @example
 * assertRealPathWithinRoot('/repo', '/repo/cache/file', 'cache/file')
 */
function assertRealPathWithinRoot(resolvedRoot, absPath, rel) {
  const realRoot = fs.realpathSync(resolvedRoot)
  let existing = absPath
  while (!fs.lstatSync(existing, { throwIfNoEntry: false })) {
    const parent = path.dirname(existing)
    if (parent === existing) break
    existing = parent
  }
  if (!fs.existsSync(existing)) {
    throw new Error(`.worktree-setup.json path contains a dangling symlink (${resolvedRoot}): ${rel}`)
  }
  const real = fs.realpathSync(existing)
  const relative = path.relative(realRoot, real)
  if (relative === '..' || relative.startsWith(`..${path.sep}`) || path.isAbsolute(relative)) {
    throw new Error(`.worktree-setup.json path escapes its root via a symlink (${resolvedRoot}): ${rel}`)
  }
}

/**
 * Resolves `rel` against `root` and rejects it if the result would land
 * outside `root`, lexically (a `..`-escaping entry) or via a symlink
 * component. .worktree-setup.json is committed repo content, not
 * necessarily trustworthy.
 *
 * @param {string} root - Absolute path the result must stay inside
 * @param {string} rel - Path from the setup config, relative to root
 * @returns {string} The resolved absolute path
 * @throws {Error} If the resolved path escapes root
 */
function resolveWithinRoot(root, rel) {
  const resolvedRoot = path.resolve(root)
  const resolved = path.resolve(resolvedRoot, rel)
  const relative = path.relative(resolvedRoot, resolved)
  if (relative === '..' || relative.startsWith(`..${path.sep}`) || path.isAbsolute(relative)) {
    throw new Error(`.worktree-setup.json path escapes its root (${root}): ${rel}`)
  }
  assertRealPathWithinRoot(resolvedRoot, resolved, rel)
  return resolved
}

/**
 * Applies a repo's .worktree-setup.json to a freshly created worktree:
 * copies, generated files, symlinks, then post-create commands, in order.
 *
 * @param {string} mainRoot - Absolute path of the main worktree
 * @param {string} worktreePath - Absolute path of the new worktree
 * @returns {void}
 */
function applySetup(mainRoot, worktreePath) {
  const config = loadSetup(mainRoot)
  const expand = (text) =>
    text.replaceAll('${worktreePath}', worktreePath).replaceAll('${mainRoot}', mainRoot)
  const applied = []

  for (const rel of config.copies || []) {
    const src = resolveWithinRoot(mainRoot, rel)
    if (!fs.existsSync(src)) continue
    fs.cpSync(src, resolveWithinRoot(worktreePath, rel), {
      recursive: true,
      /**
       * Rejects escaping descendants before the copy can write through them.
       * @param {string} _source - Source entry
       * @param {string} destination - Destination entry
       * @returns {boolean} Whether the entry may be copied
       * @throws {Error} If a destination escapes or cannot be inspected
       */
      filter: (_source, destination) => {
        resolveWithinRoot(worktreePath, path.relative(worktreePath, destination))
        return true
      }
    })
    applied.push(`copied ${rel}`)
  }

  for (const { path: rel, content } of config.afterCopy || []) {
    const dest = resolveWithinRoot(worktreePath, rel)
    fs.mkdirSync(path.dirname(dest), { recursive: true })
    fs.writeFileSync(dest, expand(content))
    applied.push(`wrote ${rel}`)
  }

  for (const pattern of config.symlinks || []) {
    for (const rel of expandGlob(mainRoot, pattern)) {
      const src = resolveWithinRoot(mainRoot, rel)
      if (!fs.existsSync(src)) continue

      const dest = resolveWithinRoot(worktreePath, rel)
      fs.mkdirSync(path.dirname(dest), { recursive: true })
      try {
        fs.symlinkSync(src, dest, fs.statSync(src).isDirectory() ? 'dir' : 'file')
        applied.push(`linked ${rel}`)
      } catch (err) {
        if (err.code !== 'EEXIST') {
          report(applied, worktreePath)
          throw err
        }
      }
    }
  }

  runSetupCommands({ config, worktreePath, expand, applied })
  report(applied, worktreePath)
}

/**
 * Prints the list of setup items applied to a worktree.
 *
 * @param {string[]} applied - Human-readable descriptions of each applied item
 * @param {string} worktreePath - Absolute path of the new worktree
 * @returns {void}
 */
function report(applied, worktreePath) {
  console.log(`create-worktree: applied ${SETUP_FILE} (${applied.length} item(s)) into ${worktreePath}`)
  for (const item of applied) console.log(`  ${item}`)
}

/**
 * Exercises setup when a registered worktree directory has been removed.
 * @param {string} tmp - Isolated fixture directory
 * @returns {void}
 * @throws {Error} If Git, the helper, or a setup assertion fails
 * @example
 * selfTestRestoredWorktree(fixtureDirectory)
 */
function selfTestRestoredWorktree(tmp) {
  const assert = require('assert')
  const main = path.join(tmp, 'recovery-main')
  const linked = path.join(tmp, 'recovery linked\nwith "quotes"')
  const stale = path.join(tmp, 'recovery-a-stale')
  const env = { ...process.env, GIT_CONFIG_GLOBAL: '/dev/null', GIT_CONFIG_NOSYSTEM: '1' }
  execFileSync('git', ['init', '--quiet', main], { env })
  execFileSync('git', [
    '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
    'commit', '--quiet', '--allow-empty', '-m', 'Fixture'
  ], { cwd: main, env })
  fs.writeFileSync(path.join(main, SETUP_FILE), JSON.stringify({
    afterCopy: [{ path: 'ready.txt', content: 'configured\n' }]
  }))
  execFileSync(process.execPath, [__filename, '--detach', stale], { cwd: main, env, stdio: 'pipe' })
  fs.rmSync(stale, { recursive: true })
  execFileSync(process.execPath, [__filename, '--detach', linked], { cwd: main, env, stdio: 'pipe' })
  assert.strictEqual(fs.readFileSync(path.join(linked, 'ready.txt'), 'utf8'), 'configured\n')
  fs.rmSync(linked, { recursive: true })
  execFileSync(process.execPath, [__filename, '--force', '--detach', linked], { cwd: main, env, stdio: 'pipe' })
  assert.strictEqual(fs.readFileSync(path.join(linked, 'ready.txt'), 'utf8'), 'configured\n')
}

/**
 * Exercises the required worktree directory: a misplaced destination is
 * refused without side effects, the suggested destination then succeeds, and
 * an unconstrained or invalid setting behaves as documented.
 * @param {string} tmp - Isolated fixture directory
 * @returns {void}
 * @throws {Error} If Git, the helper, or an assertion fails
 * @example
 * selfTestWorktreeDirectory(fixtureDirectory)
 */
function selfTestWorktreeDirectory(tmp) {
  const assert = require('assert')
  const main = path.join(tmp, 'directory-main')
  const env = { ...process.env, GIT_CONFIG_GLOBAL: '/dev/null', GIT_CONFIG_NOSYSTEM: '1' }
  const create = (destination, cwd = main) => spawnSync(process.execPath,
    [__filename, '--detach', destination], { cwd, env, encoding: 'utf8' })
  execFileSync('git', ['init', '--quiet', main], { env })
  execFileSync('git', [
    '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
    'commit', '--quiet', '--allow-empty', '-m', 'Fixture'
  ], { cwd: main, env })
  const setup = (value) => fs.writeFileSync(path.join(main, SETUP_FILE), JSON.stringify(value))
  const directory = path.join(fs.realpathSync(main), '.worktrees')

  setup({ worktreeDirectory: '.worktrees' })
  const refused = create('../directory-sibling')
  assert.notStrictEqual(refused.status, 0)
  assert(refused.stderr.includes(directory), 'the refusal names the required directory')
  assert(refused.stderr.includes(path.join(directory, 'directory-sibling')), 'the refusal names a destination that works')
  assert(!fs.existsSync(path.join(tmp, 'directory-sibling')), 'a refused destination creates nothing')
  assert.strictEqual(listWorktrees(main).length, 1)
  assert.notStrictEqual(create('.worktrees').status, 0, 'the directory itself is not a worktree')
  assert.notStrictEqual(create('.worktrees-other/x').status, 0, 'a sibling that shares the name prefix is outside')

  const accepted = create('.worktrees/inside')
  assert.strictEqual(accepted.status, 0, accepted.stderr)
  const linked = path.join(directory, 'inside')
  assert.strictEqual(create(path.join(directory, 'second'), linked).status, 0,
    'a linked worktree resolves the directory from the main worktree')
  assert.strictEqual(listWorktrees(main).length, 3)

  setup({})
  assert.strictEqual(create('../directory-unconstrained').status, 0, 'no setting leaves the location to the caller')
  setup({ worktreeDirectory: '../escape' })
  assert.match(create('.worktrees/x').stderr, /escapes its root/)
  setup({ worktreeDirectory: '' })
  assert.match(create('.worktrees/x').stderr, /non-empty path/)
}

/**
 * Interleaves another worktree creation before this invocation starts setup.
 * @param {string} tmp - Isolated fixture directory
 * @returns {void}
 * @throws {Error} If Git fails or setup reaches the wrong worktree
 * @example
 * selfTestConcurrentWorktree(fixtureDirectory)
 */
function selfTestConcurrentWorktree(tmp) {
  const assert = require('assert')
  const main = path.join(tmp, 'concurrent-main')
  const linked = path.join(tmp, 'concurrent-z-owned')
  const other = path.join(tmp, 'concurrent-a-other')
  const env = {
    ...process.env, GIT_CONFIG_GLOBAL: '/dev/null', GIT_CONFIG_NOSYSTEM: '1',
    FIXTURE_MAIN: main, FIXTURE_OTHER: other
  }
  execFileSync('git', ['init', '--quiet', main], { env })
  execFileSync('git', [
    '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
    'commit', '--quiet', '--allow-empty', '-m', 'Fixture'
  ], { cwd: main, env })
  fs.writeFileSync(path.join(main, SETUP_FILE), JSON.stringify({
    afterCopy: [{ path: 'ready.txt', content: 'owned setup\n' }]
  }))
  fs.writeFileSync(path.join(main, '.git/hooks/post-checkout'), [
    '#!/bin/sh',
    'unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE',
    'exec git -C "$FIXTURE_MAIN" -c core.hooksPath=/dev/null worktree add --detach "$FIXTURE_OTHER"',
    ''
  ].join('\n'), { mode: 0o700 })
  execFileSync(process.execPath, [
    __filename, '--lock', '--reason', 'fixture lock', '-bconcurrent-linked',
    path.relative(main, linked), 'HEAD'
  ], { cwd: main, env, stdio: 'pipe' })
  assert(fs.existsSync(path.join(other, '.git')), 'the competing worktree must actually exist')
  assert(!fs.existsSync(path.join(other, 'ready.txt')), 'another caller must not receive setup')
  assert.strictEqual(fs.readFileSync(path.join(linked, 'ready.txt'), 'utf8'), 'owned setup\n')
  fs.unlinkSync(path.join(main, '.git/hooks/post-checkout'))
  selfTestWorktreeArguments(main, env)
  selfTestPhysicalDestination(main, env)
}

/**
 * Checks that symlink-parent operands cannot redirect setup into another checkout.
 * @param {string} main - Isolated fixture repository
 * @param {import('node:process').ProcessEnv} env - Isolated Git environment
 * @returns {void}
 * @throws {Error} If creation fails or setup changes the wrong checkout
 * @example
 * selfTestPhysicalDestination(fixtureRepository, fixtureEnvironment)
 */
function selfTestPhysicalDestination(main, env) {
  const assert = require('assert')
  const physical = path.join(path.dirname(main), 'physical-parent')
  fs.mkdirSync(path.join(physical, 'nested'), { recursive: true })
  fs.symlinkSync(path.join(physical, 'nested'), path.join(main, 'alias'))
  const unrelated = path.join(main, 'occupied')
  execFileSync('git', ['worktree', 'add', '--detach', unrelated], { cwd: main, env, stdio: 'pipe' })
  fs.writeFileSync(path.join(unrelated, 'ready.txt'), 'unrelated content\n')
  for (const name of ['occupied', 'physical-only']) {
    execFileSync(process.execPath, [__filename, '--detach', `alias/../${name}`],
      { cwd: main, env, stdio: 'pipe' })
    assert.strictEqual(fs.readFileSync(path.join(unrelated, 'ready.txt'), 'utf8'),
      'unrelated content\n', 'lexically matching worktree must remain untouched')
    assert.strictEqual(fs.readFileSync(path.join(physical, name, 'ready.txt'), 'utf8'), 'owned setup\n')
  }
}

/**
 * Exercises option operands, attached short options, and literal path arguments.
 * @param {string} main - Isolated fixture repository
 * @param {import('node:process').ProcessEnv} env - Isolated Git environment
 * @returns {void}
 * @throws {Error} If Git fails or the requested destination is not configured
 * @example
 * selfTestWorktreeArguments(fixtureRepository, fixtureEnvironment)
 */
function selfTestWorktreeArguments(main, env) {
  const assert = require('assert')
  const cases = [
    { options: ['-b', 'separated'], destination: '../separated path' },
    { options: ['-Battached'], destination: '../attached path' },
    { options: ['-qfb', 'clustered'], destination: '../clustered path' },
    { options: ['--lock', '--reason=fixture reason', '--detach'], destination: '../equals path' },
    { options: ['--lock', '--rea', 'fixture reason', '--det'], destination: '../abbreviated path' },
    { options: ['--detach', '--'], destination: '-literal-path' }
  ]
  for (const { options, destination } of cases) {
    execFileSync(process.execPath, [__filename, ...options, destination, 'HEAD'],
      { cwd: main, env, stdio: 'pipe' })
    assert.strictEqual(fs.readFileSync(path.resolve(main, destination, 'ready.txt'), 'utf8'),
      'owned setup\n')
  }
}

function selfTest() {
  const assert = require('assert')
  const os = require('os')

  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'create-worktree-self-test-'))
  try {
    const root = fs.mkdtempSync(path.join(tmp, 'root-'))
    const outside = fs.mkdtempSync(path.join(tmp, 'outside-'))

    assert.strictEqual(resolveWithinRoot(root, 'a/b.txt'), path.resolve(root, 'a/b.txt'))
    assert.throws(() => resolveWithinRoot(root, '../../etc/passwd'), /escapes its root/)
    assert.throws(() => resolveWithinRoot(root, `../${path.basename(outside)}/x`), /escapes its root/)

    // Symlink-based escape: no literal ".." in the config, but an existing
    // ancestor is a symlink that redirects outside root once resolved.
    fs.symlinkSync(outside, path.join(root, 'escape-link'), 'dir')
    fs.writeFileSync(path.join(outside, 'x'), 'secret')
    assert.throws(() => resolveWithinRoot(root, 'escape-link/x'), /escapes its root/, 'source path via a symlinked ancestor should be rejected')
    assert.throws(() => resolveWithinRoot(root, 'escape-link/new-file.txt'), /escapes its root/, 'destination path via a symlinked ancestor should be rejected, even though the file itself does not exist yet')

    const missingTarget = path.join(outside, 'not-created.txt')
    fs.symlinkSync(missingTarget, path.join(root, 'dangling-link'))
    fs.writeFileSync(path.join(root, SETUP_FILE), JSON.stringify({
      afterCopy: [{ path: 'dangling-link', content: 'must not escape' }]
    }))
    assert.throws(() => applySetup(root, root), /symlink/, 'a dangling link must not redirect an afterCopy write')
    assert(!fs.existsSync(missingTarget), 'the outside target must remain absent')
    fs.unlinkSync(path.join(root, SETUP_FILE))
    fs.symlinkSync(path.join(outside, 'missing-directory'), path.join(root, 'dangling-directory'))
    assert.throws(() => resolveWithinRoot(root, 'dangling-directory/file'), /symlink/)
    assert(!fs.existsSync(path.join(outside, 'missing-directory')))

    // Filesystem-root regression: a root that already ends with path.sep
    // (e.g. "/" on POSIX) made a naive `startsWith(realRoot + path.sep)`
    // check require a doubled separator, wrongly rejecting every real child.
    const fsRoot = path.parse(tmp).root
    const relFromFsRoot = path.relative(fsRoot, tmp)
    assert.doesNotThrow(() => resolveWithinRoot(fsRoot, relFromFsRoot), 'a real child of the filesystem root should not be rejected as escaping it')

    const configFiles = [
      '.claude/ioncache-ai-tools.local.json',
      '.github/copilot/settings.local.json',
      '.github/copilot/ioncache-ai-tools.local.json'
    ]
    fs.mkdirSync(path.join(root, '.github/copilot'), { recursive: true })
    fs.mkdirSync(path.join(root, '.claude'), { recursive: true })
    for (const rel of configFiles) fs.writeFileSync(path.join(root, rel), '{}\n')
    fs.writeFileSync(path.join(root, '.graphifyignore'), 'private/\n')
    const worktree = fs.mkdtempSync(path.join(tmp, 'worktree-'))
    applySetup(root, worktree)
    assert(!fs.existsSync(path.join(worktree, '.graphifyignore')))
    assert.strictEqual(fs.readFileSync(path.join(root, '.graphifyignore'), 'utf8'), 'private/\n')
    for (const rel of configFiles) {
      assert(fs.lstatSync(path.join(worktree, rel)).isSymbolicLink())
      assert.strictEqual(fs.realpathSync(path.join(worktree, rel)), fs.realpathSync(path.join(root, rel)))
    }

    fs.mkdirSync(path.join(root, 'cache/nested'), { recursive: true })
    fs.writeFileSync(path.join(root, 'cache/nested/x'), 'copied')
    fs.writeFileSync(path.join(root, SETUP_FILE), JSON.stringify({ copies: ['cache'] }))
    fs.mkdirSync(path.join(worktree, 'cache'))
    fs.symlinkSync(outside, path.join(worktree, 'cache/nested'), 'dir')
    assert.throws(() => applySetup(root, worktree), /symlink/)
    assert.strictEqual(fs.readFileSync(path.join(outside, 'x'), 'utf8'), 'secret')
    fs.unlinkSync(path.join(worktree, 'cache/nested'))

    fs.symlinkSync(path.join(outside, 'missing-cache'), path.join(worktree, 'cache/nested'), 'dir')
    assert.throws(() => applySetup(root, worktree), /symlink/)
    assert(!fs.existsSync(path.join(outside, 'missing-cache')))
    fs.unlinkSync(path.join(worktree, 'cache/nested'))

    applySetup(root, worktree)
    assert.strictEqual(fs.readFileSync(path.join(worktree, 'cache/nested/x'), 'utf8'), 'copied')
    selfTestRestoredWorktree(tmp)
    selfTestConcurrentWorktree(tmp)
    selfTestWorktreeDirectory(tmp)
    for (const failure of ['setup', 'assertion']) {
      const before = fs.readdirSync(tmp).sort()
      const probe = `
        const fs = require('fs')
        const assert = require('assert')
        const make = fs.mkdtempSync
        let allocations = 0
        fs.mkdtempSync = (...args) => {
          if (++allocations === 2 && process.argv[2] === 'setup') {
            throw new Error('injected early self-test failure')
          }
          return make(...args)
        }
        assert.strictEqual = () => { throw new Error('injected early self-test failure') }
        const script = process.argv[1]
        process.argv = [process.execPath, script, '--self-test']
        require(script)
      `
      const result = spawnSync(process.execPath, ['-e', probe, __filename, failure],
        { env: { ...process.env, TMPDIR: tmp, TMP: tmp, TEMP: tmp }, encoding: 'utf8', timeout: 10000 })
      assert.strictEqual(result.status, 1, result.stderr)
      assert.match(result.stderr, /injected early self-test failure/)
      assert.deepStrictEqual(fs.readdirSync(tmp).sort(), before, 'failed self-test must remove its fixture')
    }
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
  console.log('create-worktree self-test passed')
}

/**
 * Runs Git creation and setup for the explicitly requested worktree.
 * @returns {void}
 * @throws {Error} If the destination or its repository cannot be verified, or setup fails
 * @example
 * // CLI: node scripts/create-worktree.js -b feature ../feature
 */
function main() {
  if (process.argv[2] === '--self-test') {
    selfTest()
    return
  }

  const args = process.argv.slice(2)
  if (args.length === 0) {
    console.error('usage: create-worktree.js <same args as the git command>')
    process.exit(1)
  }

  const cwd = process.cwd()
  const destination = worktreeDestination(args)
  const mainWorktree = listWorktrees(cwd)[0]
  const directory = requiredWorktreeDirectory(mainWorktree)
  if (directory) assertInsideWorktreeDirectory(cwd, destination, directory)

  const result = spawnSync('git', ['worktree', 'add', ...args], { cwd, stdio: 'inherit' })
  if (result.status !== 0) process.exit(result.status ?? 1)

  const newWorktree = fs.realpathSync.native(destination)
  if (!listWorktrees(cwd).includes(newWorktree)) {
    throw new Error(`Requested worktree is not registered after creation: ${newWorktree}`)
  }
  applySetup(mainWorktree, newWorktree)
}

main()
