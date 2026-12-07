const NAME = 'ioncache-ai-tools.promptoutput';
const MAX_DISPLAY_CHARS = 24000;

function isDisplayCommand($, command) {
  const script = `${$.plugin.root}/scripts/prompt_output.py`;
  if (!/^[a-zA-Z0-9._/ -]+$/.test(script)) return false;
  const prefix = `python3 -B "${script}" --display --base64 '`;
  return typeof command === 'string' && command.startsWith(prefix)
    && /^[a-zA-Z0-9+/]*={0,2}'$/.test(command.slice(prefix.length));
}

async function append($, text) {
  const rows = await $.session.messages({ name: NAME, last: 1 });
  if (!Array.isArray(rows)) return false;
  const result = await $.session.append({ message: {
    type: 'system', name: 'ioncache-ai-tools.promptoutput', content: [{ type: 'text', text }],
  } });
  return !result.deny && result.message?.name === NAME
    && result.message.content?.length === 1 && result.message.content[0].text === text;
}

export function register(on) {
  on('ui.render', { plugin: 'ioncache-ai-tools', component: 'promptoutput' }, ($, event) => {
    const { Markdown } = $.ui.resolve(event);
    return Markdown({ text: event.props.text });
  });
  on('tool.run', { tool: 'Bash', command: /prompt_output\.py/ }, async ($, event, next) => {
    const value = await next(event);
    if (event.agentId !== undefined || event.run_in_background || !isDisplayCommand($, event.command)
        || value.deny || value.isError || value.result?.interrupted || value.result?.stderr
        || value.result?.backgroundTaskId) return value;
    try {
      const { markdown: text } = JSON.parse(value.result?.stdout ?? '');
      if (typeof text !== 'string' || !/^`{3,}markdown\n/.test(text) || text.length > MAX_DISPLAY_CHARS
          || !/\n`{3,}\n?$/.test(text)
          || /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f]/.test(text)) return value;
      if (await append($, text)) {
        return { ...value, context: [...(value.context ?? []),
          'The full rendered prompt is already displayed to the user. Do not duplicate it or add wrapper prose.'] };
      }
    } catch {}
    return value;
  });
}
