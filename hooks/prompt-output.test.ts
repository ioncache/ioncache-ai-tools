import { expect, test } from 'claude-code/testing';

const TEXT = '```markdown\na\n```\n';

for (const mode of ['display', 'denied', 'unsupported', 'truncated', 'disabled', 'manual', 'child', 'composed']) {
  test(`renders prompts explicitly and retains the ${mode} tool result`, async ($, on) => {
    const shown = [];
    const script = decodeURIComponent(new URL('../scripts/prompt_output.py', import.meta.url).pathname);
    const command = `python3 -B "${script}" --display --base64 'YQo='`;
    const result = {
      context: ['Original context'],
      result: { stdout: mode === 'truncated' ? '{"markdown":' : JSON.stringify({ markdown: TEXT }),
        stderr: mode === 'disabled' ? 'Prompt renderer is disabled' : '', interrupted: false },
    };
    on('tool.run', () => result);
    on('session.messages', () => {
      if (mode === 'unsupported') throw new Error('No named transcript rows');
      return { value: [] };
    });
    on('session.append', async (_, event, next) => {
      if (mode === 'denied') return { deny: 'unavailable' };
      shown.push(event.message);
      return next(event);
    });
    const observed = await $.tool.run({ tool: 'Bash', tool_use_id: 'render',
      command: mode === 'manual' ? `python3 -B "${script}"`
        : mode === 'composed' ? `${command} && printf unrelated` : command,
      ...(mode === 'child' ? { agentId: 'worker' } : {}) });
    expect(observed.result).toEqual(result.result);
    if (mode === 'display') {
      expect(shown.length).toBe(1);
      expect(shown[0].content).toEqual([{ type: 'text', text: TEXT }]);
      expect(observed.context.join(' ')).toMatch('full rendered prompt is already displayed');
    } else {
      expect(shown.length).toBe(0);
      expect(observed.context).toEqual(result.context);
    }
  });
}
