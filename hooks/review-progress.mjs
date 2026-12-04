const UNAVAILABLE = 'Review display is unavailable; native work and its command output are unchanged.';
const MAX_REPORT_REFUSALS = 3;

function notice($, text) {
  try {
    $.ui.log(text.replace(/[\u0000-\u001f\u007f-\u009f]/g, ' '), { to: 'transcript' });
  } catch {}
}

async function helper($, cwd, args, stdin) {
  const result = await $.process.run([
    'python3', '-B', `${$.plugin.root}/scripts/review_progress_ui.py`, ...args,
  ], { cwd, stdin, timeoutMs: 4000 });
  if (result.exitCode !== 0 || result.isStdoutTruncated
      || result.isStderrTruncated || result.stderr?.trim()) throw new Error(UNAVAILABLE);
  return JSON.parse(result.stdout);
}

function stop(watch) {
  watch.active = false;
  try { watch.timer?.cancel(); } catch {}
  if (watch.session.watches.get(watch.manifest) === watch) watch.session.watches.delete(watch.manifest);
}

function reportChunks(text) {
  const parts = [];
  for (let start = 0; start < text.length;) {
    let end = Math.min(start + 60000, text.length);
    if (end < text.length) {
      const paragraph = text.lastIndexOf('\n\n', end - 2);
      const line = text.lastIndexOf('\n', end - 1);
      if (paragraph >= start) end = paragraph + 2;
      else if (line >= start) end = line + 1;
      else if (/[\ud800-\udbff]/.test(text[end - 1])) end--;
    }
    parts.push(text.slice(start, end));
    start = end;
  }
  return parts;
}

async function showReport($, watch, report) {
  if (typeof report.identity !== 'string' || typeof report.path !== 'string'
      || typeof report.text !== 'string' || !report.text.trim()) throw new Error(UNAVAILABLE);
  if (watch.reportIdentity && watch.reportIdentity !== report.identity) throw new Error(UNAVAILABLE);
  if (!watch.session.namedReports) {
    const rows = await $.session.messages({ name: 'ioncache-ai-tools.reviewreport', last: 1 });
    if (!Array.isArray(rows)) throw new Error(UNAVAILABLE);
    watch.session.namedReports = true;
  }
  watch.reportIdentity = report.identity;
  const parts = reportChunks(report.text);
  for (let index = watch.reportPart ?? 0; index < parts.length; index++) {
    if (!watch.active) return;
    const result = await $.session.append({ message: {
      type: 'system', name: 'ioncache-ai-tools.reviewreport',
      content: [{ type: 'text', text: parts[index] }],
      data: { report: report.path, identity: report.identity, part: index + 1, parts: parts.length,
        ...(watch.toolUseId ? { toolUseId: watch.toolUseId } : {}),
        ...(watch.taskId ? { taskId: watch.taskId } : {}) },
    } });
    if (result.deny) watch.reportRefusals = (watch.reportRefusals ?? 0) + 1;
    if (result.deny || result.message?.name !== 'ioncache-ai-tools.reviewreport'
        || result.message.content?.length !== 1
        || result.message.content[0].text !== parts[index]) throw new Error(UNAVAILABLE);
    watch.reportRefusals = 0;
    watch.reportPart = index + 1;
  }
}

async function showProgress($, watch, snapshot) {
  if (!snapshot.enabled) return;
  const signature = snapshot.pending === true ? 'pending' : snapshot.signature;
  const message = snapshot.pending === true
    ? 'Preparing review; native worker records are not available yet.' : snapshot.message;
  if (typeof signature !== 'string' || typeof message !== 'string') throw new Error(UNAVAILABLE);
  if (!watch.active) return;
  if (watch.failed || signature !== watch.signature) {
    notice($, message);
    watch.signature = signature;
  }
}

async function refresh($, watch) {
  if (!watch.active) return;
  try {
    const snapshot = await helper($, watch.cwd, ['read', watch.manifest]);
    if (!watch.active) return;
    if (snapshot.enabled === false && snapshot.report_enabled !== true) {
      stop(watch);
      return;
    }
    if (typeof snapshot.enabled !== 'boolean'
        || (snapshot.pending !== true && typeof snapshot.done !== 'boolean')) throw new Error(UNAVAILABLE);
    await showProgress($, watch, snapshot);
    if (!watch.active) return;
    if (snapshot.report_enabled) {
      if (snapshot.done && !snapshot.report) throw new Error(UNAVAILABLE);
      if (snapshot.report) await showReport($, watch, snapshot.report);
    }
    watch.failed = false;
    if (snapshot.done) stop(watch);
  } catch {
    if (watch.active && watch.reportRefusals >= MAX_REPORT_REFUSALS) {
      notice($, `Review report display stopped after ${MAX_REPORT_REFUSALS} consecutive append refusals; use the command output or replay the saved report. Native work is unchanged.`);
      stop(watch);
    } else if (watch.active && !watch.failed) notice($, UNAVAILABLE);
    watch.failed = true;
  }
}

function poll($, watch) {
  if (!watch.polling) watch.polling = refresh($, watch).finally(() => { watch.polling = null; });
  return watch.polling;
}

async function discover($, event, session) {
  const watches = [];
  try {
    const cwd = await $.session.cwd();
    const value = await helper($, cwd, ['discover', '--cwd', cwd], event.command);
    if (!Array.isArray(value.manifests)
        || value.manifests.some(path => typeof path !== 'string' || !path.startsWith('/'))) {
      throw new Error(UNAVAILABLE);
    }
    if (!session.active) return watches;
    for (const manifest of value.manifests) {
      if (!session.active) break;
      if (session.watches.has(manifest)) continue;
      const watch = { cwd, manifest, session, active: true, toolUseId: event.tool_use_id };
      session.watches.set(manifest, watch);
      watches.push(watch);
      watch.timer = $.clock.every(5000, () => poll($, watch));
      await poll($, watch);
    }
  } catch {
    if (session.active) notice($, UNAVAILABLE);
  }
  return watches;
}

async function finish($, watches) {
  await Promise.all(watches.map(async watch => {
    if (watch.polling) await watch.polling;
    await poll($, watch);
    if (watch.active && !watch.failed) {
      notice($, 'Review command ended without a retained final report or closed review lifecycle; consult its output for recovery.');
    }
    stop(watch);
  }));
}

function terminalTasks(text) {
  const tasks = [];
  for (const [, body] of text.matchAll(/<task-notification>([\s\S]*?)<\/task-notification>/g)) {
    if (!/^\s*<status>(completed|failed|killed)<\/status>\s*$/m.test(body)) continue;
    tasks.push({
      id: body.match(/^\s*<task-id>([^<\r\n]+)<\/task-id>\s*$/m)?.[1],
      toolUseId: body.match(/^\s*<tool-use-id>([^<\r\n]+)<\/tool-use-id>\s*$/m)?.[1],
    });
  }
  return tasks;
}

async function rememberLaunch($, toolUseId, taskId) {
  try {
    const result = await $.session.append({ message: {
      type: 'system', name: 'ioncache-ai-tools.reviewlaunch', content: [],
      data: { toolUseId, taskId },
    } });
    if (result.deny || result.message?.name !== 'ioncache-ai-tools.reviewlaunch'
        || result.message.data?.toolUseId !== toolUseId || result.message.data?.taskId !== taskId) {
      throw new Error(UNAVAILABLE);
    }
  } catch {
    notice($, 'Review delivery confirmation is unavailable for later task collection; native work and command output are unchanged.');
  }
}

async function associatedTasks($, tasks) {
  const unresolved = tasks.filter(task => task.id && !task.toolUseId);
  if (!unresolved.length) return tasks;
  const linked = [...tasks];
  try {
    const launches = await $.session.messages({ name: 'ioncache-ai-tools.reviewlaunch' });
    for (const { data } of launches) {
      if (typeof data?.toolUseId === 'string' && data.toolUseId
          && unresolved.some(task => task.id === data.taskId)) {
        linked.push({ id: data.taskId, toolUseId: data.toolUseId });
      }
    }
  } catch {}
  return linked;
}

async function withDeliveryContext($, value, tasks) {
  if (!tasks.length) return value;
  try {
    tasks = await associatedTasks($, tasks);
    const rows = await $.session.messages({ name: 'ioncache-ai-tools.reviewreport' });
    const reports = new Map();
    for (const { data, text } of rows) {
      if (!data || typeof text !== 'string' || !text
          || typeof data.identity !== 'string' || typeof data.report !== 'string'
          || typeof data.toolUseId !== 'string' || !data.toolUseId
          || !Number.isSafeInteger(data.parts) || data.parts < 1
          || !Number.isSafeInteger(data.part) || data.part < 1 || data.part > data.parts) continue;
      const key = JSON.stringify([data.identity, data.report, data.toolUseId, data.parts]);
      const report = reports.get(key) ?? { data, parts: new Set(), matches: false };
      report.parts.add(data.part);
      report.matches ||= tasks.some(task =>
        (task.id && task.id === data.taskId) || (task.toolUseId && task.toolUseId === data.toolUseId));
      reports.set(key, report);
    }
    const context = [...reports.values()]
      .filter(report => report.matches && report.parts.size === report.data.parts)
      .map(({ data }) => `The canonical review report is already displayed in full to the user, `
        + `including any requested run details: ${JSON.stringify({ report: data.report, identity: data.identity })}. `
        + `This confirmation applies only to the named report. `
        + `Do not reproduce or summarize it again, or read task output solely to redisplay it. `
        + `Other reports from the command still require their normal full-text fallback unless separately confirmed as delivered. `
        + `This confirms delivery, not review success; `
        + `preserve any errors and continue other authorized work. Explicit user requests to revisit the report still apply.`);
    return context.length ? { ...value, context: [...(value.context ?? []), ...context] } : value;
  } catch {
    return value;
  }
}

export function register(on) {
  const sessions = new Map();
  on('ui.render', { plugin: 'ioncache-ai-tools', component: 'reviewreport' }, ($, event) => {
    const { Box, Markdown, Text } = $.ui.resolve(event);
    const text = event.props.text.replace(/\r\n?/g, '\n').replace(/[\u0000-\u0008\u000b-\u001f\u007f-\u009f]/g, '');
    const body = Markdown({ text });
    return event.props.data?.parts > 1 ? Box({ flexDirection: 'column', children: [
      Text({ children: [`Review report (${event.props.data.part}/${event.props.data.parts})`] }), body,
    ] }) : body;
  });
  on('tool.run', { tool: 'Bash', command: /review_(?:entry|runner|report)\.py/ }, async ($, event, next) => {
    if (event.agentId !== undefined) return next(event);
    let session;
    try {
      const id = await $.session.id();
      session = sessions.get(id) ?? { active: true, watches: new Map() };
      sessions.set(id, session);
    } catch {
      notice($, UNAVAILABLE);
      return next(event);
    }
    const discovering = discover($, event, session);
    try {
      const result = await next(event);
      const watches = await discovering;
      const taskId = result.result?.backgroundTaskId;
      if (!result.deny && !result.isError && (taskId || event.run_in_background)) {
        for (const watch of watches) watch.taskId = taskId;
        if (session.active && taskId && event.tool_use_id && watches.some(watch => watch.reportPart)) {
          await rememberLaunch($, event.tool_use_id, taskId);
        }
      } else {
        await finish($, watches);
      }
      return !result.deny && session.active && watches.some(watch => watch.reportPart)
        ? withDeliveryContext($, result, [{ toolUseId: event.tool_use_id }]) : result;
    } catch (error) {
      await finish($, await discovering);
      throw error;
    }
  });
  on('tool.run', { tool: 'TaskOutput' }, async ($, event, next) => {
    const result = await next(event);
    if (event.agentId === undefined && ['completed', 'failed', 'killed'].includes(result.result?.task?.status)) {
      try {
        const session = sessions.get(await $.session.id());
        await finish($, [...(session?.watches.values() ?? [])].filter(watch => watch.taskId === event.task_id));
        return withDeliveryContext($, result, [{ id: event.task_id }]);
      } catch {
        notice($, UNAVAILABLE);
      }
    }
    return result;
  });
  on('prompt.submit', { origin: { kind: 'task-notification' } }, async ($, event, next) => {
    if (event.agentId !== undefined) return next(event);
    try {
      const tasks = terminalTasks(event.text);
      const session = sessions.get(await $.session.id());
      await finish($, [...(session?.watches.values() ?? [])].filter(watch => tasks.some(task =>
        (task.id && watch.taskId === task.id) || (task.toolUseId && watch.toolUseId === task.toolUseId))));
      event = await withDeliveryContext($, event, tasks);
    } catch {
      notice($, UNAVAILABLE);
    }
    return next(event);
  });
  on('session.end', ($, event, next) => {
    const session = sessions.get(event.sessionId);
    if (session) {
      session.active = false;
      for (const watch of session.watches.values()) stop(watch);
      sessions.delete(event.sessionId);
    }
    return next(event);
  });
}
