import { isAbsolute } from 'node:path'
import { controller } from './copilot-process.mjs'

const provider = 'copilot-workflows'
const schema = {
  type: 'object', additionalProperties: false, required: ['reported'],
  properties: { reported: { type: 'boolean' }, error: { type: 'string' } }
}

export function argumentsFor(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)
      || typeof value.store !== 'string' || !isAbsolute(value.store)
      || Object.keys(value).some(key => !['store', 'batch', 'models_file', 'configured_models'].includes(key))
      || (value.models_file !== undefined && (typeof value.models_file !== 'string' || !isAbsolute(value.models_file)))
      || (value.batch !== undefined && !/^B[0-9]{6,}$/.test(value.batch))
      || (value.configured_models !== undefined && typeof value.configured_models !== 'boolean')) {
    throw new Error('Use an absolute private store and optional batch/models_file/configured_models; never pass job JSON')
  }
  return value
}

async function capabilities(ctx) {
  for (const method of ['getRunDetail', 'getRunProgress', 'pause', 'cancel']) {
    if (typeof ctx.session?.workflow?.[method] !== 'function') {
      throw new Error(`Copilot native workflow capability ${method} is unavailable; no assignment was reserved`)
    }
  }
  await ctx.session.workflow.getRunDetail(ctx.runId)
  const catalog = await ctx.session.rpc.model.list()
  if (!Array.isArray(catalog.list)) {
    throw new Error('Copilot session model catalog is unavailable; no assignment was reserved')
  }
  return {
    protocol: 1, provider, session: ctx.session.sessionId, run: ctx.runId,
    models: catalog.list.map(model => ({
      id: model.id,
      ...(model.policy ? { policy: model.policy } : {}),
      ...(model.supportedReasoningEfforts ? { supportedReasoningEfforts: model.supportedReasoningEfforts } : {})
    }))
  }
}

async function prepare(ctx, helper, args, evidence, invoke) {
  if (args.batch) return { batch: args.batch, helper, action: 'launch' }
  const command = ['prepare', args.store, '--provider', provider, '--native-capabilities']
  if (args.models_file) command.push('--models-file', args.models_file)
  if (args.configured_models) command.push('--configured-models')
  return ctx.step('prepared-batch-v1', () => invoke(helper, command, {
    input: evidence, signal: ctx.signal
  }))
}

export async function runBatch(ctx, runtime) {
  const args = { ...argumentsFor(ctx.args), store: runtime.store }
  let helper = runtime.helper
  const invoke = runtime.invoke ?? controller
  const evidence = await capabilities(ctx)
  const prepared = await prepare(ctx, helper, args, evidence, invoke)
  if (prepared.action === 'inspect') return prepared
  helper = prepared.helper
  const batch = await invoke(helper, ['native-batch', args.store, '--batch', prepared.batch], { signal: ctx.signal })
  if (batch.status === 'collected') return { action: 'prepare', batch: prepared.batch }
  if (batch.native && (batch.native.run !== ctx.runId || batch.native.session !== ctx.session.sessionId)) {
    return { action: 'reconcile', batch: prepared.batch, native: batch.native,
      reason: 'Resume or inspect the recorded native owner; never redispatch a claimed batch' }
  }
  const launch = batch.launch
  if (launch.execution.provider !== provider || launch.batch !== prepared.batch
      || launch.store !== args.store || !launch.jobs.length
      || (launch.jobs.some(job => job.role === 'fixer') && launch.jobs.length !== 1)) {
    throw new Error('Frozen batch identity or reader/fixer barrier is invalid')
  }
  await invoke(helper, ['claim', args.store, '--batch', prepared.batch, '--native-capabilities'], {
    input: evidence, signal: ctx.signal
  })
  ctx.phase('Dispatch')
  const outcomes = await Promise.allSettled(launch.jobs.map(async (job, index) => ctx.agent(job.prompt, {
    label: `${launch.batch}:${index + 1}:${job.role}`, ...job.native_options, schema
  })))
  try {
    const detail = await ctx.session.workflow.getRunDetail(ctx.runId)
    await invoke(helper, ['observe-native', args.store, '--batch', launch.batch,
      '--native-session', ctx.session.sessionId], { input: {
      runId: ctx.runId, status: detail.status, agents: detail.agents
    } })
  } catch (error) {
    if (!ctx.signal.aborted) ctx.log(`Native observations unavailable: ${error.message}`)
  }
  ctx.signal.throwIfAborted()
  const failure = outcomes.find(outcome => outcome.status === 'rejected')
  if (failure) throw failure.reason
  return {
    batch: launch.batch, action: 'collect',
    observations: outcomes.map((outcome, index) => ({
      job: index + 1, role: launch.jobs[index].role, returned: outcome.value !== null,
      ...(outcome.value?.error ? { error: outcome.value.error } : {})
    }))
  }
}
