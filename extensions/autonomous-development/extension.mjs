import { fileURLToPath, pathToFileURL } from 'node:url'
import { realpath } from 'node:fs/promises'
import { defineWorkflow, joinSession } from '@microsoft/copilot-sdk/extension'
import { argumentsFor } from '../../workflows/copilot-development.mjs'
import { controller } from '../../workflows/copilot-process.mjs'

const helper = fileURLToPath(new URL('../../scripts/development_handoff.py', import.meta.url))
const workflow = defineWorkflow({
  meta: {
    name: 'ioncache-ai-tools-autonomous-development-run',
    description: 'Prepare and execute one approved frozen development batch. Python owns claims and report acceptance.',
    phases: [{ title: 'Dispatch' }],
    argsSchema: {
      type: 'object', required: ['store'],
      properties: {
        store: { type: 'string' },
        batch: { type: 'string' },
        models_file: { type: 'string' },
        configured_models: { type: 'boolean' }
      },
      additionalProperties: false
    }
  },
  run: async ctx => {
    const args = argumentsFor(ctx.args)
    const store = await ctx.step('resolved-store-v1', () => realpath(args.store))
    const pinned = await controller(helper, ['locate', store], { signal: ctx.signal })
    const { runBatch } = await import(pathToFileURL(pinned.module).href)
    return runBatch(ctx, { helper: pinned.helper, store })
  }
})

await joinSession({ workflows: [workflow] })
