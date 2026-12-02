#!/usr/bin/env node
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const { execFileSync } = require('node:child_process')

const source = fs.readFileSync(path.join(__dirname, '../workflows/autonomous-development.js'), 'utf8')
const modelRoles = ['development-control', 'preflight', 'prepare', 'implement', 'review-owner',
  'reviewer', 'adjudicator', 'validator', 'fixer', 'commit', 'draft', 'audit-initial', 'audit-final',
  'evidence', 'ready', 'publish', 'verify', 'draft-status', 'audit-incomplete', 'refresh']
const fixtureModels = Object.fromEntries(modelRoles.map(role => [role, {
  model: `fixture-${role}`, effort: role === 'development-control' ? 'low' : 'high', fallback: 'fail'
}]))

let pending = Buffer.alloc(0)
function readMessage() {
  while (!pending.includes(10)) {
    const buffer = Buffer.alloc(65536)
    const count = fs.readSync(0, buffer, 0, buffer.length, null)
    assert(count > 0, 'Python fixture closed the helper transport')
    pending = Buffer.concat([pending, buffer.subarray(0, count)])
  }
  const end = pending.indexOf(10)
  const result = JSON.parse(pending.subarray(0, end).toString('utf8'))
  pending = pending.subarray(end + 1)
  return result
}

/**
 * Executes a generated batch with a fake native agent boundary.
 * @param {string} script - Complete workflow source
 * @param {Function} agent - Offline worker callback
 * @returns {Promise<object>} Advisory native observations
 * @example
 * const result = await execute(script, fakeAgent)
 */
function execute(script, agent) {
  assert.match(script, /^export const meta = \{\n/)
  const body = script.replace(/^export const meta = \{[\s\S]*?^\}/m, '')
  return vm.compileFunction(`return (async () => { ${body} })()`, ['agent', 'phase'])(
    agent, title => assert.equal(typeof title, 'string'))
}

/**
 * Runs Python-owned dispatches against real private state using fake workers.
 * @param {object} fixture - Isolated store and injected failure scenario
 * @returns {Promise<object>} Durable controller status and launched roles
 * @throws {Error} If an offline fixture command fails
 * @example
 * const observed = await persistedScenario(fixture)
 */
async function persistedScenario(fixture) {
  const { runBatch } = await import('../workflows/copilot-development.mjs')
  const roles = []
  let review = null
  const modelFile = path.join(fixture.store, 'fixture-models.json')
  fs.writeFileSync(modelFile, JSON.stringify(fixtureModels))
  function python(argv, options = {}) {
    if (!fixture.bridge) return execFileSync(fixture.python, argv, options)
    fs.writeSync(1, JSON.stringify({ call: {
      argv, cwd: options.cwd || process.cwd(), input: options.input || ''
    } }) + '\n')
    const result = readMessage()
    if (result.returncode !== 0) {
      const error = new Error(result.stderr || result.stdout)
      error.stdout = result.stdout
      error.stderr = result.stderr
      throw error
    }
    return result.stdout
  }
  /**
   * Executes a deterministic helper with closed stdin and a bounded runtime.
   * @param {string} script - Helper filename
   * @param {string[]} argv - Literal arguments
   * @param {object} [input] - Optional JSON stdin
   * @returns {object} Parsed helper output
   * @example
   * const state = call('development_run.py', ['status', fixture.store])
   */
  function call(script, argv, input) {
    return JSON.parse(python([path.join(__dirname, script), ...argv], {
      input: input === undefined ? '' : JSON.stringify(input), encoding: 'utf8',
      stdio: 'pipe', maxBuffer: 16 * 1024 * 1024, timeout: 30000
    }))
  }
  /** @returns {object} Current persisted status. */
  function status() {
    return call('development_run.py', ['status', fixture.store])
  }
  /** @param {string} reason - Native or collector error. @returns {void} */
  function interrupt(reason) {
    call('development_run.py', ['interrupt', fixture.store, '--revision', String(status().revision), '--reason', reason])
  }
  /** @param {string} action - Fixture review action. @returns {object} Ledger-backed fixture. */
  function reviewWorker(action) {
    return call('development_run_self_check.py', ['--workflow-review-fixture'], { store: fixture.store, action })
  }
  /** @returns {void} Closes the accepted ledger at a dispatch boundary. */
  function closeAcceptedReview() {
    const state = status()
    const accepted = state.prs[state.assignment.pr].review
    const ledger = JSON.parse(fs.readFileSync(accepted.ledger, 'utf8'))
    python([path.join(__dirname, 'review_ledger.py'), 'apply',
      accepted.ledger, '--revision', String(ledger.events.length)], {
      cwd: state.assignment.root, input: JSON.stringify({
        type: 'stop', outcome: 'failed', actor: 'fixture', reason: 'Closed at the dispatch boundary'
      }), stdio: 'pipe', timeout: 30000
    })
  }
  /**
   * Produces actual report files; returned native JSON has no control authority.
   * @param {string} prompt - Frozen job instructions
   * @param {object} options - Native role/model options
   * @returns {Promise<object|null>} Advisory native result
   * @throws {Error} For the selected simulated worker failure
   * @example
   * const result = await agent(prompt, options)
   */
  async function agent(prompt, options) {
    roles.push(options.label)
    assert.equal(prompt.includes('# Writing quality'), options.label === 'implement')
    if (options.label === 'implement') {
      assert(prompt.includes('Before reporting, self-check your actual diff'))
      assert(prompt.includes('read and reconcile the surrounding context'))
      assert(prompt.includes('Writing standards: '))
    }
    const expected = fixture.expected_models?.[options.label]
    if (expected) {
      assert.equal(options.model, expected.model)
      assert.equal(options.effort, expected.effort)
    }
    const start = JSON.parse(prompt.match(/^Start arguments: (.+)$/m)[1])
    python(start.slice(1), { input: '', stdio: 'pipe', timeout: 30000 })
    const assignment = status().assignment
    const resultFile = JSON.parse(prompt.match(/^Assigned result file: (.+)$/m)[1])
    const submit = JSON.parse(prompt.match(/^Submit arguments: (.+)$/m)[1])
    assert.equal(submit[submit.indexOf('--candidate') + 1], `${resultFile}.candidate.json`)
    const modelArgs = JSON.parse(prompt.match(/^Model report arguments: (.+)$/m)[1])
    const modelRecord = JSON.parse(python([...modelArgs.slice(1),
      '--actual-model', `observed-${options.label}`, '--source', 'native-context'],
    { input: '', encoding: 'utf8', stdio: 'pipe', timeout: 30000 }))
    let report, candidate
    if (fixture.scenario.startsWith('lifecycle')) {
      assert.equal(assignment.lifecycle, 2)
      assert.match(prompt, /Lifecycle|published|verified|approved/i)
      report = call('development_run_self_check.py', ['--workflow-lifecycle-fixture'],
        { store: fixture.store, role: options.label })
      if (options.label === 'review-owner') report.report.model_report = modelRecord.model_report
      else report.model_report = modelRecord.model_report
      candidate = submit[submit.indexOf('--candidate') + 1]
      if (options.label === 'verify' && fixture.scenario === 'lifecycle-malformed') {
        const malformed = structuredClone(report)
        delete malformed.data.verification_receipt
        fs.writeFileSync(candidate, JSON.stringify(malformed))
        assert.throws(() => python(submit.slice(1), { input: '', stdio: 'pipe', timeout: 30000 }),
          /verification_receipt/)
      }
      if (options.label === 'verify' && fixture.scenario === 'lifecycle-stale') {
        fs.appendFileSync(path.join(assignment.root, 'app.txt'), 'Drift after verification\n')
      }
    } else if (options.label === 'review-owner' && fixture.scenario.startsWith('review-')) {
      if (fixture.scenario === 'review-recovered') report = reviewWorker('finish-recovered')
      else if (review) report = reviewWorker('finish')
      else {
        review = reviewWorker('prepare')
        const requests = review.packets.map(packet => ({
          role: 'reviewer', prompt: '', result_file: packet.result_file, packet
        }))
        if (fixture.scenario === 'review-budget') {
          while (requests.length < assignment.limits.review_dispatches) requests.push({
            role: 'adjudicator', prompt: 'Independent fixture assessment',
            result_file: `${fixture.store}/reports/${assignment.id}/budget-${requests.length}.json`
          })
        }
        if (fixture.scenario === 'review-path') requests[0].result_file = '/outside/report.json'
        if (fixture.scenario === 'review-missing-packet') requests[0].packet = null
        report = { outcome: 'dispatch', result_file: '', requests }
      }
      report.requests ||= []
    } else if (options.label === 'reviewer') {
      const retained = review || JSON.parse(fs.readFileSync(path.join(fixture.store, 'reports/workflow-review.json'), 'utf8'))
      const handoff = JSON.parse(fs.readFileSync(retained.handoff, 'utf8'))
      const packet = JSON.parse(prompt.slice(prompt.indexOf('\nFrozen packet: ') + '\nFrozen packet: '.length))
      const attempt = handoff.attempts.find(item => item.packet.identity === packet.identity)
      assert.deepEqual(packet, attempt.packet)
      report = attempt.result
      report.selection.model_report = modelRecord.model_report
    } else {
      assert(['implement', 'review-owner', 'commit'].includes(options.label))
      if (options.label === 'implement') {
        fs.writeFileSync(path.join(assignment.root, fixture.scenario === 'scope' ? 'unapproved.txt' : 'app.txt'), 'after\n')
        if (fixture.scenario === 'throw') throw new Error('Fixture native call failed')
        if (fixture.scenario === 'missing') return null
        if (fixture.scenario === 'missing-input') {
          fs.unlinkSync(assignment.artifacts.find(item => item.id === 'design').snapshot)
        }
      }
      const committing = options.label === 'commit' && fixture.scenario === 'close-after-dispatch'
      const data = {}
      if (committing) {
        execFileSync('git', ['add', 'app.txt'], { cwd: assignment.root, stdio: 'pipe' })
        execFileSync('git', ['commit', '-qm', 'Fixture claimed commit'], { cwd: assignment.root, stdio: 'pipe' })
        data.commit = execFileSync('git', ['rev-parse', 'HEAD'], { cwd: assignment.root, encoding: 'utf8' }).trim()
      }
      const outcome = options.label === 'implement' || committing ? 'complete' : 'blocked'
      // Development workers submit a candidate; the helper supplies assignment and artifact identities.
      const development = {
        outcome, summary: 'Offline fixture result',
        evidence: ['Local fixture worker only; no model or network calls'],
        data, model_report: modelRecord.model_report
      }
      report = options.label === 'review-owner' ? { outcome, requests: [], report: development } : development
      candidate = submit[submit.indexOf('--candidate') + 1]
      if (fixture.scenario === 'full-reports') {
        const complete = { ...development, assignment: assignment.id, worker: null,
          artifacts: Object.fromEntries(assignment.artifacts.map(item => [item.id, item.sha256])) }
        if (options.label === 'review-owner') {
          fs.writeFileSync(assignment.result_file, JSON.stringify(complete))
          report = { outcome, requests: [], result_file: assignment.result_file }
        } else report = complete
        candidate = undefined
      }
    }
    fs.writeFileSync(candidate || resultFile, JSON.stringify(report))
    if (options.label === 'reviewer' && fixture.scenario === 'review-throw') {
      throw new Error('Fixture review native call failed')
    }
    const finish = JSON.parse(prompt.match(/^Finish arguments: (.+)$/m)[1])
    try {
      const precheck = JSON.parse(prompt.match(candidate
        ? /^Candidate check arguments: (.+)$/m
        : /^Check arguments: (.+)$/m)[1])
      assert.equal(precheck[precheck.indexOf(candidate ? '--candidate' : '--report') + 1], candidate || resultFile)
      python(precheck.slice(1), { input: '', stdio: 'pipe', timeout: 30000 })
      python((candidate ? submit : finish).slice(1), { input: '', stdio: 'pipe', timeout: 30000 })
    } catch (error) {
      throw new Error(String(error.stdout || error.stderr || error))
    }
    if (options.label === 'implement' && fixture.scenario === 'lost-finished-reply') {
      throw new Error('Fixture lost native reply after successful finish')
    }
    return { outcome: 'completed', revision: 0, assignment: null }
  }
  for (let step = 0; step < 100; step += 1) {
    try {
      if (fixture.provider === 'copilot-workflows') {
        const agents = []
        const ctx = {
          args: { store: fixture.store, models_file: modelFile },
          runId: `${fixture.invocation}-${step}`,
          signal: new AbortController().signal,
          step: async (key, producer) => producer(),
          phase: () => {}, log: () => {},
          session: {
            sessionId: 'offline-session',
            rpc: { model: { list: async () => ({ list: modelRoles.map(role => ({
              id: `fixture-${role}`, supportedReasoningEfforts: ['low', 'high']
            })) }) } },
            workflow: {
              getRunDetail: async () => ({ status: 'running', agents }),
              getRunProgress: async () => ({}), pause: async () => {}, cancel: async () => {}
            }
          },
          agent: async (prompt, options) => {
            assert.equal(options.effort, undefined)
            const role = options.label.split(':').at(-1)
            agents.push({ agentId: `worker-${agents.length}`, runId: ctx.runId,
              label: options.label, status: 'completed', model: { resolved: `observed-${role}` } })
            return agent(prompt, { ...options, label: role, effort: options.reasoningEffort })
          }
        }
        const invoke = async (helper, args, options = {}) => call('development_handoff.py', args, options.input)
        let observed
        try {
          observed = await runBatch(ctx, { store: fixture.store,
            helper: path.join(__dirname, 'development_handoff.py'), invoke })
        } catch (error) {
          const saved = JSON.parse(fs.readFileSync(path.join(fixture.store, 'RUN.json'), 'utf8'))
          const batch = saved.active?.handoff
          if (!batch) throw error
          try {
            call('development_handoff.py', ['collect', fixture.store, '--batch', batch])
          } catch {
            throw error
          }
          continue
        }
        if (observed.action === 'inspect') break
        if (observed.action !== 'collect') throw new Error('Outstanding native owner needs reconciliation')
        const receipt = call('development_handoff.py', ['collect', fixture.store, '--batch', observed.batch])
        if (fixture.scenario.startsWith('lifecycle')) {
          const before = fs.readFileSync(path.join(fixture.store, 'RUN.json'), 'utf8')
          assert.deepEqual(call('development_handoff.py', ['collect', fixture.store, '--batch', observed.batch]), receipt)
          assert.equal(fs.readFileSync(path.join(fixture.store, 'RUN.json'), 'utf8'), before)
        }
        continue
      }
      const batch = call('development_handoff.py', ['prepare', fixture.store, '--models-file', modelFile])
      if (batch.action === 'inspect') break
      if (batch.action === 'collect') {
        const receipt = call('development_handoff.py', ['collect', fixture.store, '--batch', batch.batch])
        if (fixture.scenario.startsWith('lifecycle')) {
          const before = fs.readFileSync(path.join(fixture.store, 'RUN.json'), 'utf8')
          assert.deepEqual(call('development_handoff.py', ['collect', fixture.store, '--batch', batch.batch]), receipt)
          assert.equal(fs.readFileSync(path.join(fixture.store, 'RUN.json'), 'utf8'), before)
        }
        continue
      }
      if (batch.action !== 'launch') {
        interrupt('Outstanding native batch; inspect its reports and reconcile shutdown')
        break
      }
      if (fixture.scenario === 'close-before-dispatch' && status().assignment.role === 'commit') closeAcceptedReview()
      call('development_handoff.py', ['claim', fixture.store, '--batch', batch.batch])
      const observed = await execute(fs.readFileSync(batch.script, 'utf8'), agent)
      if (fixture.scenario === 'close-after-dispatch' && status().assignment.role === 'commit') closeAcceptedReview()
      try {
        call('development_handoff.py', ['collect', fixture.store, '--batch', batch.batch])
      } catch (error) {
        const failures = observed.observations.filter(item => item.error || !item.returned)
        throw new Error([String(error.stdout || error.stderr || error),
          ...failures.map(item => item.error || 'Missing native result')].join('\n'))
      }
    } catch (error) {
      interrupt(String(error.stdout || error.stderr || error))
      break
    }
  }
  return { result: status(), roles }
}

async function copilotBoundary() {
  const { runBatch, argumentsFor } = await import('../workflows/copilot-development.mjs')
  assert.throws(() => argumentsFor({ store: 'relative' }), /absolute private store/)
  assert.throws(() => argumentsFor({ store: '/private/run', jobs: [] }), /never pass job JSON/)
  const launch = { batch: 'B000001', store: '/private/run', execution: { provider: 'copilot-workflows' },
    jobs: ['reviewer', 'reviewer'].map(role => ({
      role, prompt: 'The same single-purpose packet', native_options: { model: 'fixture', reasoningEffort: 'high' }
    })) }
  const abort = new AbortController()
  const native = { session: 'session', run: 'native-run' }
  let batch = { status: 'prepared', launch }
  let active = 0
  let maximum = 0
  let finished = 0
  let claims = 0
  let observations = 0
  const memoized = new Map()
  const ctx = {
    args: { store: launch.store }, runId: native.run, signal: abort.signal,
    session: {
      sessionId: native.session,
      rpc: { model: { list: async () => ({ list: [{ id: 'fixture' }] }) } },
      workflow: {
        getRunDetail: async () => ({ status: 'running', agents: [] }),
        getRunProgress: async () => ({}), pause: async () => {}, cancel: async () => {}
      }
    },
    step: async (key, producer) => producer(), phase: () => {}, log: () => {},
    agent: (prompt, options) => {
      assert.equal(prompt, launch.jobs[0].prompt)
      assert.equal(options.reasoningEffort, 'high')
      assert.equal(options.effort, undefined)
      const key = JSON.stringify([prompt, options])
      if (!memoized.has(key)) memoized.set(key, (async () => {
        active += 1
        maximum = Math.max(maximum, active)
        await new Promise(resolve => setImmediate(resolve))
        active -= 1
        finished += 1
        if (options.label.includes(':1:')) throw new Error('Lost native reply')
        return null
      })())
      return memoized.get(key)
    }
  }
  const runtime = {
    helper: '/private/helper.py', store: launch.store,
    invoke: async (helper, [command], options = {}) => {
      if (command === 'prepare') return { action: 'launch', batch: launch.batch, helper }
      if (command === 'native-batch') return batch
      if (command === 'claim') { claims += 1; batch = { ...batch, status: 'claimed', native }; return {} }
      assert.equal(command, 'observe-native')
      assert.equal(active, 0, 'Observe only after every already-started sibling drains')
      assert.equal(options.input.runId, native.run)
      observations += 1
      return {}
    }
  }
  await assert.rejects(runBatch(ctx, runtime), /Lost native reply/)
  assert.equal(maximum, 2)
  assert.equal(finished, 2)
  assert.equal(observations, 1)
  await assert.rejects(runBatch(ctx, runtime), /Lost native reply/)
  assert.equal(finished, 2, 'Identical resume inputs must reuse native agent identities')
  assert.equal(claims, 2)
  ctx.runId = 'other-run'
  assert.equal((await runBatch(ctx, runtime)).action, 'reconcile')
  assert.equal(claims, 2)
  ctx.runId = native.run
  batch.status = 'collected'
  assert.equal((await runBatch(ctx, runtime)).action, 'prepare')
  batch = { status: 'prepared', launch }
  launch.jobs[0].role = 'fixer'
  await assert.rejects(runBatch(ctx, runtime), /barrier is invalid/)
  assert.equal(claims, 2)
  launch.jobs = [launch.jobs[1]]
  ctx.agent = async () => { abort.abort(); return null }
  await assert.rejects(runBatch(ctx, runtime), { name: 'AbortError' })
  assert.equal(observations, 3, 'Cancellation retains native observations without accepting results')
  const missing = { ...ctx, session: { workflow: {} } }
  await assert.rejects(runBatch(missing, runtime), /capability.*unavailable/)
  ctx.session.rpc.model.list = async () => ({ models: [] })
  await assert.rejects(runBatch(ctx, runtime), /model catalog is unavailable/)
}

/**
 * Verifies bounded batching, draining failures, and ignoring fabricated state.
 * @returns {Promise<void>}
 * @example
 * await main()
 */
async function main() {
  if (process.argv[2] === '--capture-prompts') {
    const prompts = []
    const result = await execute(fs.readFileSync(0, 'utf8'), async prompt => {
      prompts.push(prompt)
      return null
    })
    assert(result.observations.every(item => !item.error))
    process.stdout.write(JSON.stringify(prompts))
    return
  }
  if (process.argv[2] === '--writer-prompts') {
    const jobs = JSON.parse(fs.readFileSync(0, 'utf8'))
    for (const job of jobs) {
      const spec = { batch: 'B000001', assignment: 'A0001', store: '/private/run',
        pluginRoot: '/plugin', jobs: [{ ...job, native_options: job.options }] }
      let calls = 0
      const result = await execute(source.replace('const handoff = null', `const handoff = ${JSON.stringify(spec)}`),
        async (prompt, options) => {
          calls += 1
          const writer = ['implement', 'fixer'].includes(options.label)
          assert.equal(prompt.includes('# Writing quality'), writer)
          assert.equal(prompt.includes('Before reporting, self-check your actual diff'), writer)
          if (writer) {
            assert(prompt.includes('read and reconcile the surrounding context'))
            assert(prompt.includes('Writing standards: '))
          }
          return null
        })
      assert.equal(calls, 1)
      assert.equal(result.observations.length, 1)
      assert(!result.observations[0].error, result.observations[0].error)
    }
    return
  }
  if (process.argv[2] === '--inprocess-controller') {
    const fixture = readMessage()
    const result = await persistedScenario({ ...fixture, bridge: true })
    fs.writeSync(1, JSON.stringify({ result }) + '\n')
    return
  }
  if (process.argv[2] === '--persisted-controller') {
    process.stdout.write(JSON.stringify(await persistedScenario(JSON.parse(fs.readFileSync(0, 'utf8')))))
    return
  }
  await assert.rejects(execute(source, null), /generated scriptPath/)
  const handoff = { batch: 'B000001', assignment: 'A0001', store: '/private/run', pluginRoot: '/plugin',
    jobs: ['reviewer', 'validator'].map(role => ({ role, prompt: 'Only this purpose',
      result_file: `/private/run/${role}.json`, native_options: { model: `fixture-${role}` } })) }
  let active = 0
  let maximum = 0
  let finished = 0
  const observed = await execute(source.replace('const handoff = null', `const handoff = ${JSON.stringify(handoff)}`),
    async (prompt, options) => {
      assert(!prompt.includes('development-control'))
      assert.equal(prompt, 'Only this purpose')
      assert.equal(options.model, `fixture-${options.label}`)
      active += 1
      maximum = Math.max(maximum, active)
      await new Promise(resolve => setTimeout(resolve, options.label === 'reviewer' ? 5 : 20))
      active -= 1
      finished += 1
      if (options.label === 'reviewer') throw new Error('Fixture transport failure')
      return { outcome: 'completed', assignment: null }
    })
  assert.equal(maximum, 2)
  assert.equal(finished, 2)
  assert.equal(observed.action, 'collect')
  assert.equal(observed.outcome, undefined)
  assert.match(observed.observations[0].error, /Fixture transport failure/)
  handoff.jobs[0].role = 'fixer'
  await assert.rejects(execute(source.replace('const handoff = null', `const handoff = ${JSON.stringify(handoff)}`), null),
    /fixer must run alone/)
  await copilotBoundary()
  console.log('Development workflow offline self-check passed')
}

main().catch(error => {
  console.error(error)
  process.exitCode = 1
})
