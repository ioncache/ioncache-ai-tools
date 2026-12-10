const assert = require('node:assert/strict')
const { execFileSync } = require('node:child_process')
const { mkdtemp, mkdir, readFile, rm, writeFile } = require('node:fs/promises')
const { tmpdir } = require('node:os')
const { join, resolve } = require('node:path')
const { pathToFileURL } = require('node:url')

const plugin = resolve(__dirname, '..')
const projectSkill = '---\nname: review-code\ndescription: Repository review fixture\ndisable-model-invocation: true\n---\nPROJECT_REVIEW_FIXTURE\n'

async function checkSession(client, options) {
  const session = await client.createSession({
    workingDirectory: options.project,
    configDirectory: process.env.COPILOT_HOME,
    enableConfigDiscovery: true,
    model: 'offline/fixture',
    inference: {
      providers: [{ name: 'offline', type: 'openai', baseUrl: 'http://127.0.0.1:1/v1' }],
      models: [{ id: 'fixture', provider: 'offline' }]
    },
    github: { capi: { enabled: false }, telemetryEnabled: false },
    tools: { availableTools: [] },
    skills: { enabled: true, disabledSkills: options.disabled ? ['review'] : [] },
    hooks: { enableHostHooks: false, enableRepositoryHooks: false },
    extensions: { enabled: false },
    plugins: { directories: [plugin] }
  })
  try {
    const { skills } = await session.rpc.skills.list()
    const alias = skills.find(skill => skill.name === 'review' && skill.pluginName === 'ioncache-ai-tools')
    assert.ok(alias, 'the plugin review entry must survive a project review-code collision')
    assert.equal(alias.enabled, !options.disabled)
    const canonical = skills.find(skill => skill.name === 'review-code')
    assert.equal(canonical.source, options.collision ? 'project' : 'plugin')
    const command = options.collision ? '/review-code' : '/ioncache-ai-tools:review-code'
    const original = await session.rpc.commands.invoke({ name: command, input: '--help' })
    assert.equal(original.kind, 'agent-prompt')
    assert.ok(original.prompt.includes(options.collision ? 'PROJECT_REVIEW_FIXTURE' : '# Read-only code review'))
    if (options.disabled) {
      await assert.rejects(session.rpc.commands.invoke({ name: '/ioncache-ai-tools:review' }), /Unknown slash command/)
      return
    }
    const result = await session.rpc.commands.invoke({ name: '/ioncache-ai-tools:review', input: '--help' })
    assert.equal(result.kind, 'agent-prompt')
    assert.equal(result.displayPrompt, '/ioncache-ai-tools:review --help')
    assert.ok(result.prompt.includes('../../../../skills/review-code/SKILL.md'))
    assert.ok(result.prompt.includes(join(plugin, '.github/plugin/skills/review')))
    assert.ok(!result.prompt.includes('PROJECT_REVIEW_FIXTURE'))
    const target = resolve(alias.path, '..', '../../../../skills/review-code/SKILL.md')
    assert.equal(await readFile(target, 'utf8'), await readFile(join(plugin, 'skills/review-code/SKILL.md'), 'utf8'))
  } finally {
    await session.disconnect()
  }
}

async function main() {
  const bundle = process.argv[2]
  if (!bundle) throw new Error('Usage: node scripts/copilot_skill_self_check.js /absolute/copilot-bundle')
  const root = await mkdtemp(join(tmpdir(), 'copilot-skill-check-'))
  let client
  try {
    const home = join(root, 'home')
    await mkdir(home)
    Object.assign(process.env, {
      HOME: home, COPILOT_HOME: join(home, '.copilot'), CODEX_HOME: join(home, '.codex'),
      XDG_CONFIG_HOME: join(home, '.config'), XDG_STATE_HOME: join(home, '.state'),
      XDG_CACHE_HOME: join(home, '.cache'), COPILOT_OFFLINE: 'true',
      COPILOT_PROVIDER_BASE_URL: 'http://127.0.0.1:1/v1', COPILOT_MODEL: 'skill-discovery-fixture'
    })
    const { CopilotClient, RuntimeConnection } = await import(pathToFileURL(join(bundle, 'copilot-sdk/index.js')).href)
    client = new CopilotClient({
      mode: 'coding-agent',
      runtime: RuntimeConnection.forSpawnedStdio({
        path: join(bundle, 'index.js'), baseDirectory: process.env.COPILOT_HOME, workingDirectory: root
      })
    })
    for (const collision of [true, false]) {
      const project = join(root, collision ? 'collision project' : 'outside project')
      const directory = join(project, '.github/skills/review-code')
      await mkdir(collision ? directory : project, { recursive: true })
      if (collision) await writeFile(join(directory, 'SKILL.md'), projectSkill)
      const listed = JSON.parse(execFileSync(process.execPath, [
        join(bundle, 'index.js'), '--plugin-dir', plugin, 'skill', 'list', '--json'
      ], { cwd: project, env: process.env, encoding: 'utf8', timeout: 15000 }))
      assert.ok(listed.some(skill => skill.name === 'review' && skill.source === 'plugin'),
        'copilot skill list must discover the plugin review entry')
      await checkSession(client, { project, collision, disabled: false })
      await checkSession(client, { project, collision, disabled: true })
      if (collision) assert.equal(await readFile(join(directory, 'SKILL.md'), 'utf8'), projectSkill)
      console.log(`${collision ? 'collision' : 'outside'}: discovery, invocation and native opt-out passed`)
    }
  } finally {
    if (client) await client.stop()
    await rm(root, { recursive: true, force: true })
  }
}

main().catch(error => {
  console.error(error)
  process.exitCode = 1
})
