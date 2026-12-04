const UNAVAILABLE = 'Review progress display is unavailable; native work and its command output are unchanged.';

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

async function refresh($, watch) {
  if (!watch.active) return;
  try {
    const snapshot = await helper($, watch.cwd, ['read', watch.manifest]);
    if (!watch.active) return;
    if (snapshot.enabled === false) {
      stop(watch);
      return;
    }
    if (snapshot.enabled !== true) throw new Error(UNAVAILABLE);
    const signature = snapshot.pending === true ? 'pending' : snapshot.signature;
    const message = snapshot.pending === true
      ? 'Preparing review; native worker records are not available yet.' : snapshot.message;
    if (typeof signature !== 'string' || typeof message !== 'string'
        || (snapshot.pending !== true && typeof snapshot.done !== 'boolean')) throw new Error(UNAVAILABLE);
    const now = await $.clock.now();
    if (!watch.active) return;
    if (watch.failed || signature !== watch.signature || now - watch.shownAt >= 30000) {
      notice($, message);
      watch.signature = signature;
      watch.shownAt = now;
    }
    watch.failed = false;
    if (snapshot.done) stop(watch);
  } catch {
    if (watch.active && !watch.failed) notice($, UNAVAILABLE);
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
      notice($, 'Review command ended without a closed review lifecycle; consult its output for recovery.');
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

export function register(on) {
  const sessions = new Map();
  on('tool.run', { tool: 'Bash', command: /review_(?:entry|runner)\.py/ }, async ($, event, next) => {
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
      } else {
        await finish($, watches);
      }
      return result;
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
