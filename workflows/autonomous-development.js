export const meta = {
  name: 'autonomous-development-run',
  description: 'Run one script-generated worker batch; Python owns state, validation and recovery.'
}

const handoff = null
if (!handoff || !Array.isArray(handoff.jobs) || handoff.jobs.length === 0) {
  throw new Error('Use development_handoff.py prepare, then claim and launch its generated scriptPath without args')
}
if (handoff.jobs.some(job => job.role === 'fixer') && handoff.jobs.length !== 1) {
  throw new Error('A fixer must run alone; regenerate the batch using the pinned helper')
}

/**
 * Runs one frozen purpose, leaving report validation and collection to scripts.
 * @param {object} job - Script-generated job with native model options
 * @param {number} index - Zero-based job index within this batch
 * @returns {Promise<object>} Advisory native outcome, never development acceptance
 * @example
 * const observation = await launch(handoff.jobs[0], 0)
 */
async function launch(job, index) {
  try {
    const result = await agent(
      job.prompt,
      { label: job.role, ...job.native_options, schema: {
        type: 'object', additionalProperties: false, required: ['reported'],
        properties: { reported: { type: 'boolean' }, error: { type: 'string' } }
      } }
    )
    return { job: index + 1, role: job.role, returned: result !== null,
      ...(result?.error ? { error: result.error } : {}) }
  } catch (error) {
    return { job: index + 1, role: job.role, error: String(error) }
  }
}

phase(handoff.jobs[0].role)
const observations = await Promise.all(handoff.jobs.map(launch))
return { batch: handoff.batch, action: 'collect', observations }
