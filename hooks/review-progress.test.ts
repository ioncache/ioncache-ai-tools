import { expect, mock, test } from 'claude-code/testing';

const COMMAND = 'python3 -B "/plugin/scripts/review_entry.py" run "/private/setup.json"';
const MANIFEST = '/private/reports/launches.json';
const VIEW = {
  title: 'project (target)', started: '13:38', elapsed: 5, queued: 1, failed: [], incomplete: [], ended: null,
  groups: [{ label: 'reviewers', done: 0, total: 2, filled: 0, width: 10 }],
  running: [{ role: 'reviewer', name: 'security', seconds: 3 }],
};
const RUNNING = { enabled: true, done: false, view: VIEW };

function backend(on) {
  const clock = mock.clock(on);
  const state = {
    clock, notices: [], invalidations: 0, reports: [], rows: [], appendCalls: [], reads: [], calls: [], delay: 0,
    refuseReport: false, refuseLink: false, linkReadFailure: false,
    reportLimit: Infinity, namedReports: true,
    snapshot: { ...RUNNING }, snapshots: {}, failed: false, readDelay: 0, malformed: false, truncated: false,
    manifests: [MANIFEST], rejection: null, sessionId: 'session-1',
    result: { result: { stdout: '', stderr: '', interrupted: false, backgroundTaskId: 'task-1' } },
  };
  on('session.id', () => ({ value: state.sessionId }));
  on('session.cwd', () => ({ value: '/project with spaces' }));
  on('process.run', async ($, e) => {
    state.reads.push(e);
    if (state.readDelay) await clock.sleep(state.readDelay);
    return { value: {
      exitCode: state.failed ? 1 : 0,
      stdout: state.malformed ? '{}' : JSON.stringify(
        e.argv.includes('check') ? { reason: state.rejection }
          : e.argv.includes('discover') ? { manifests: state.manifests }
          : state.snapshots[e.argv.at(-1)] ?? state.snapshot),
      stderr: '', isStdoutTruncated: state.truncated, isStderrTruncated: false,
    } };
  });
  on('ui.invalidate', () => {
    state.invalidations++;
    return { value: undefined };
  });
  on('ui.log', ($, e) => {
    state.notices.push(e);
    return { value: undefined };
  });
  on('session.messages', ($, e) => {
    if (!state.namedReports) throw new Error('Named transcript rows are unsupported');
    if (state.linkReadFailure && e.name === 'ioncache-ai-tools.reviewlaunch') {
      throw new Error('Task association unavailable');
    }
    const rows = state.rows.filter(row => row.sessionId === state.sessionId && row.message.name === e.name)
      .map(({ message }) => ({ text: message.content.map(block => block.text).join(''), data: message.data }));
    return { value: e.last ? rows.slice(-e.last) : rows };
  });
  on('session.append', async ($, e, next) => {
    const report = e.message.name === 'ioncache-ai-tools.reviewreport';
    if (report) state.appendCalls.push(e);
    if (report ? state.refuseReport || state.reports.length >= state.reportLimit : state.refuseLink) {
      return { deny: 'Display unavailable' };
    }
    const result = await next(e);
    if (!result.deny) {
      state.rows.push({ sessionId: state.sessionId, message: result.message });
      if (report) state.reports.push(result.message);
    }
    return result;
  });
  on('tool.run', async ($, e) => {
    state.calls.push(e);
    if (state.delay) await clock.sleep(state.delay);
    return state.result;
  });
  on('session.end', ($, e) => ({ sessionId: e.sessionId }));
  on('prompt.submit', ($, e) => ({ text: e.text, context: e.context, origin: e.origin }));
  on('model.complete', () => { throw new Error('Progress must not call a model'); });
  return state;
}

async function band($) {
  const tree = await $.ui.render({
    surface: 'terminal', plugin: 'ioncache-ai-tools', component: 'AbovePrompt',
    requestId: 'band', props: { hasSurvey: false },
  });
  return JSON.stringify(tree ?? null);
}

const viewOf = (extra) => ({ ...RUNNING, view: { ...VIEW, ...extra } });

function run($, extra = {}) {
  return $.tool.run({ tool: 'Bash', tool_use_id: 'launch-1', command: COMMAND, ...extra });
}

for (const background of [false, true]) {
  for (const missing of [false, true]) {
    test(`${background ? 'background' : 'foreground'} confirmation keeps fallback for a ${missing ? 'missing' : 'partial'} second report`, async ($, on) => {
      const state = backend(on);
      const other = '/other/reports/launches.json';
      state.manifests = [MANIFEST, other];
      const extra = { command: `${COMMAND} && python3 -B "/plugin/scripts/review_runner.py" run "${other}"` };
      if (background) await run($, extra);
      else state.result = { result: { stdout: 'Both canonical reports', stderr: '', interrupted: false } };
      state.snapshot = {
        ...RUNNING, done: true, report_enabled: true,
        report: { identity: 'first-report', path: '/private/report.md', text: '# Complete first report\n' },
      };
      state.snapshots[other] = {
        ...RUNNING, done: true, report_enabled: true,
        report: missing ? null : {
          identity: 'second-report', path: '/other/report.md', text: 'Second report evidence.\n\n'.repeat(4000),
        },
      };
      state.reportLimit = 2;
      let result;
      if (background) {
        await state.clock.advance(5000);
        state.result = { result: { task: { status: 'completed' } } };
        result = await $.tool.run({
          tool: 'TaskOutput', task_id: 'task-1', tool_use_id: 'wait-1', block: true, timeout: 1000,
        });
      } else result = await run($, extra);
      expect(result.result).toEqual(state.result.result);
      expect(state.reports.length).toBe(missing ? 1 : 2);
      const contexts = [result.context];
      if (background) contexts.push((await $.prompt.submit({
        text: '<task-notification>\n<task-id>task-1</task-id>\n<status>completed</status>\n</task-notification>',
        origin: { kind: 'task-notification' },
      })).context);
      for (const context of contexts) {
        const text = context.join('\n');
        expect(text).toMatch('/private/report.md');
        expect(text).not.toMatch('/other/report.md');
        expect(text).not.toMatch('A brief completion notice is sufficient');
        expect(text).toMatch('only to the named report');
        expect(text).toMatch('Other reports from the command');
        expect(text).toMatch('full-text fallback');
      }
    });
  }
}

test('an already completed background report stays associated with its task after collection and resume', async ($, on) => {
  const state = backend(on);
  state.snapshot = {
    ...RUNNING, done: true, report_enabled: true,
    report: { identity: 'early-report', path: '/private/report.md', text: '# Completed before registration\n' },
  };
  const launched = await run($);
  expect(launched.context.join('\n')).toMatch('already displayed in full');
  state.result = { result: { task: { status: 'completed' } }, context: ['Host context'] };
  const collect = extra => $.tool.run({
    tool: 'TaskOutput', task_id: 'task-1', tool_use_id: 'wait-1', block: true, timeout: 1000, ...extra,
  });
  for (const resume of [false, true]) {
    if (resume) await $.session.end({
      sessionId: state.sessionId, reason: 'other', resume: { id: state.sessionId },
    });
    const collected = await collect({});
    expect(collected.result).toEqual(state.result.result);
    expect(collected.context[0]).toBe('Host context');
    expect(collected.context.join('\n')).toMatch('already displayed in full');
  }
  expect(await collect({ agentId: 'child-1' })).toEqual(state.result);
  expect(await collect({ task_id: 'unrelated-task' })).toEqual(state.result);
  state.sessionId = 'another-session';
  expect(await collect({})).toEqual(state.result);
  expect(state.reports.length).toBe(1);
});

test('a refused task association preserves the displayed report and native output', async ($, on) => {
  const state = backend(on);
  state.refuseLink = true;
  state.snapshot = {
    ...RUNNING, done: true, report_enabled: true,
    report: { identity: 'early-report', path: '/private/report.md', text: '# Complete report\n' },
  };
  const launched = await run($);
  expect(launched.result).toEqual(state.result.result);
  expect(launched.context.join('\n')).toMatch('already displayed in full');
  expect(state.notices.at(-1).text).toMatch('confirmation is unavailable for later task collection');
  state.result = { result: { task: { status: 'completed' } } };
  expect(await $.tool.run({
    tool: 'TaskOutput', task_id: 'task-1', tool_use_id: 'wait-1', block: true, timeout: 1000,
  })).toEqual(state.result);
  expect(state.reports.map(row => row.content[0].text).join('')).toBe(state.snapshot.report.text);
});

test('a completed background report gives the model a receipt without repeating the report', async ($, on) => {
  const state = backend(on);
  await run($);
  state.snapshot = {
    ...RUNNING, done: true, report_enabled: true,
    report: { identity: 'report-identity', path: '/private/report.md', text: '# Review report\n\nComplete findings.\n' },
  };
  await state.clock.advance(5000);
  const notification = {
    text: '<task-notification>\n<task-id>task-1</task-id>\n<tool-use-id>launch-1</tool-use-id>\n<status>completed</status>\n</task-notification>',
    origin: { kind: 'task-notification' }, context: ['Existing host context'],
  };
  const child = await $.prompt.submit({ ...notification, agentId: 'child-1' });
  expect(child.context).toEqual(notification.context);
  const unrelated = await $.prompt.submit({
    ...notification, text: notification.text.replace('task-1', 'other-task').replace('launch-1', 'other-launch'),
  });
  expect(unrelated.context).toEqual(notification.context);
  const delivered = await $.prompt.submit(notification);
  expect(delivered.text).toBe(notification.text);
  expect(delivered.origin).toEqual(notification.origin);
  expect(delivered.context[0]).toBe('Existing host context');
  expect(delivered.context.join('\n')).toMatch('already displayed in full');
  expect(delivered.context.join('\n')).toMatch('/private/report.md');
  expect(delivered.context.join('\n')).not.toMatch('Complete findings.');
  state.linkReadFailure = true;
  state.result = { result: { task: { status: 'completed' } }, context: ['Existing tool context'] };
  const collected = await $.tool.run({
    tool: 'TaskOutput', tool_use_id: 'wait-1', task_id: 'task-1', block: true, timeout: 1000,
  });
  expect(collected.result).toEqual(state.result.result);
  expect(collected.context[0]).toBe('Existing tool context');
  expect(collected.context.join('\n')).toMatch('already displayed in full');
  expect(state.reports.length).toBe(1);
  await $.session.end({ sessionId: state.sessionId, reason: 'other', resume: { id: state.sessionId } });
  const resumed = await $.prompt.submit(notification);
  expect(resumed.context.join('\n')).toMatch('already displayed in full');
  state.namedReports = false;
  const unavailable = await $.prompt.submit(notification);
  expect(unavailable.context).toEqual(notification.context);
});

test('foreground delivery retains tool output and gives the model the same delivery receipt', async ($, on) => {
  const state = backend(on);
  state.snapshot = {
    ...RUNNING, done: true, report_enabled: true,
    report: { identity: 'report-identity', path: '/private/report.md', text: '# Review report\n\nComplete findings.\n' },
  };
  state.result = { result: { stdout: state.snapshot.report.text, stderr: '', interrupted: false } };
  const result = await run($);
  expect(result.result).toEqual(state.result.result);
  expect(result.context.join('\n')).toMatch('already displayed in full');
  expect(state.reports.length).toBe(1);
});

test('partial delivery never claims the full report reached the transcript', async ($, on) => {
  const state = backend(on);
  state.reportLimit = 1;
  state.snapshot = {
    ...RUNNING, done: true, report_enabled: true,
    report: { identity: 'report-identity', path: '/private/report.md',
      text: '# Review report\n\n' + 'Full evidence.\n\n'.repeat(9000) },
  };
  await run($);
  const delivered = await $.prompt.submit({
    text: '<task-notification>\n<task-id>task-1</task-id>\n<tool-use-id>launch-1</tool-use-id>\n<status>completed</status>\n</task-notification>',
    origin: { kind: 'task-notification' },
  });
  expect(delivered.context ?? []).toEqual([]);
  expect(state.reports.length).toBe(1);
});

test('the full canonical report reaches the transcript even with progress disabled', async ($, on) => {
  const state = backend(on);
  state.snapshot = { enabled: false, report_enabled: true, done: false };
  await run($);
  const text = '# Review report\n\n' + 'Finding evidence stays intact.\n\n'.repeat(4000)
    + '## Runtime\n\n### Agents\n\nAll agents\n\n### Timeline\n\nAll intervals\n\n### Recorded waits\n\nNone recorded.\n';
  state.snapshot = {
    enabled: false, report_enabled: true, done: true,
    report: { identity: 'report-identity', path: '/private/report.md', text },
  };
  await state.clock.advance(5000);
  expect(state.reports.length).toBeGreaterThan(1);
  expect(state.reports.every(row => row.type === 'system' && row.name === 'ioncache-ai-tools.reviewreport')).toBe(true);
  expect(state.reports.map(row => row.content[0].text).join('')).toBe(text);
  expect(state.reports.every(row => row.content[0].text.length < 100000)).toBe(true);
  for (const row of state.reports) {
    const tree = await $.ui.render({
      surface: 'terminal', plugin: 'ioncache-ai-tools', component: 'reviewreport',
      requestId: `row:report-${row.data.part}`, props: { text: row.content[0].text, data: row.data },
    });
    expect(tree.children[1].props.text).toBe(row.content[0].text);
  }
  expect(state.notices).toEqual([]);
  const reads = state.reads.length;
  await state.clock.advance(60000);
  expect(state.reads.length).toBe(reads);
  expect(state.reports.map(row => row.content[0].text).join('')).toBe(text);
  expect(state.calls.length).toBe(1);
  const completion = await $.prompt.submit({
    text: '<task-notification>\n<task-id>task-1</task-id>\n<status>completed</status>\n</task-notification>',
    origin: { kind: 'task-notification' },
  });
  expect(completion.context.join('\n')).toMatch('already displayed in full');
  expect(state.reports.map(row => row.content[0].text).join('')).toBe(text);
});

test('a refused report display preserves native output and can recover on the next observation', async ($, on) => {
  const state = backend(on);
  state.refuseReport = true;
  state.snapshot = {
    ...RUNNING, done: true, report_enabled: true,
    report: { identity: 'report-identity', path: '/private/report.md', text: '# Review report\n\n### Agents\n\nComplete.\n' },
  };
  expect(await run($)).toEqual(state.result);
  expect(state.reports).toEqual([]);
  expect(state.notices.at(-1).text).toMatch('unavailable');
  state.refuseReport = false;
  await state.clock.advance(5000);
  expect(state.reports[0].content[0].text).toBe(state.snapshot.report.text);
  expect(state.calls.length).toBe(1);
});

for (const deliveredParts of [0, 1]) {
  test(`persistent refusals stop only the affected watch after ${deliveredParts} delivered parts and allow replay`, async ($, on) => {
    const state = backend(on);
    const other = '/other/reports/launches.json';
    const text = '# Review report\n\n' + 'Full evidence.\n\n'.repeat(9000);
    state.manifests = [MANIFEST, other];
    state.snapshots[other] = { ...RUNNING };
    state.snapshot = {
      ...RUNNING, done: true, report_enabled: true,
      report: { identity: 'report-identity', path: '/private/report.md', text },
    };
    state.reportLimit = deliveredParts;
    state.result.result.stdout = 'Canonical report fallback';
    const command = `${COMMAND} && python3 -B "/plugin/scripts/review_runner.py" run "${other}"`;
    expect(await run($, { command })).toEqual(state.result);
    expect(state.reports.length).toBe(deliveredParts);
    await state.clock.advance(10000);
    expect(state.appendCalls.length).toBe(deliveredParts + 3);

    const readsFor = manifest => state.reads.filter(e => e.argv.at(-1) === manifest).length;
    const stoppedReads = readsFor(MANIFEST);
    const otherReads = readsFor(other);
    const attempts = state.appendCalls.length;
    state.reportLimit = Infinity;
    await state.clock.advance(60000);
    expect(readsFor(MANIFEST)).toBe(stoppedReads);
    expect(readsFor(other)).toBeGreaterThan(otherReads);
    expect(state.appendCalls.length).toBe(attempts);
    expect(state.reports.length).toBe(deliveredParts);
    expect(state.notices.filter(row => row.text.includes('stopped after 3 consecutive append refusals')).length).toBe(1);
    expect(state.calls.length).toBe(1);

    state.manifests = [MANIFEST];
    const replay = await run($, {
      command: `python3 -B "/plugin/scripts/review_report.py" report "${MANIFEST}"`,
      tool_use_id: 'replay-1',
    });
    expect(replay.result).toEqual(state.result.result);
    expect(state.reports.slice(deliveredParts).map(row => row.content[0].text).join('')).toBe(text);
    expect(state.calls.length).toBe(2);
  });
}

test('successful parts reset consecutive refusals without duplicating already delivered text', async ($, on) => {
  const state = backend(on);
  state.reportLimit = 1;
  const text = '# Review report\n\n' + 'Full evidence.\n\n'.repeat(9000) + '### Recorded waits\n\nFinal section.\n';
  state.snapshot = {
    ...RUNNING, done: true, report_enabled: true,
    report: { identity: 'report-identity', path: '/private/report.md', text },
  };
  await run($);
  expect(state.reports.length).toBe(1);
  await state.clock.advance(5000);
  state.reportLimit = 2;
  await state.clock.advance(5000);
  expect(state.reports.length).toBe(2);
  await state.clock.advance(5000);
  state.reportLimit = Infinity;
  await state.clock.advance(5000);
  expect(state.reports.map(row => row.content[0].text).join('')).toBe(text);
});

test('older native APIs leave execution intact without appending a silently collapsed report', async ($, on) => {
  const state = backend(on);
  state.namedReports = false;
  state.snapshot = {
    ...RUNNING, done: true, report_enabled: true,
    report: { identity: 'report-identity', path: '/private/report.md', text: '# Review report\n\nAll details.\n' },
  };
  expect(await run($)).toEqual(state.result);
  expect(state.reports).toEqual([]);
  expect(state.notices.at(-1).text).toMatch('unavailable');
});

test('the canonical-output opt-out leaves live progress running without displaying a report', async ($, on) => {
  const state = backend(on);
  state.snapshot = {
    ...RUNNING, report_enabled: false,
    report: { identity: 'ignored-report', path: '/private/report.md', text: '# Not enabled\n' },
  };
  await run($);
  await state.clock.advance(30000);
  expect(await band($)).toContain('security');
  expect(state.notices).toEqual([]);
  expect(state.reports).toEqual([]);
  expect(state.rows).toEqual([]);
});

test('background review updates reach the transcript without another model turn or tool call', async ($, on) => {
  const state = backend(on);
  expect(await run($)).toEqual(state.result);
  await state.clock.advance(5000);
  const drawn = await band($);
  expect(drawn).toContain('security');
  expect(drawn).toContain('0m 05s');
  expect(state.notices).toEqual([]);
  expect(state.calls.length).toBe(1);

  state.snapshot = { enabled: true, done: true, view: { ...VIEW, running: [], ended: 'complete' } };
  await state.clock.advance(5000);
  expect(await band($)).not.toContain('security');
  const reads = state.reads.length;
  await state.clock.advance(60000);
  expect(state.reads.length).toBe(reads);
});

test('foreground work shows changed progress without repeating unchanged heartbeats', async ($, on) => {
  const state = backend(on);
  state.delay = 40000;
  state.result = { result: { stdout: 'Canonical report', stderr: '', interrupted: false } };
  let returned = false;
  const running = run($).then(result => { returned = true; return result; });
  await state.clock.settle();
  expect(await band($)).toContain('0m 05s');
  await state.clock.advance(25000);
  expect(await band($)).toContain('0m 05s');
  state.snapshot = viewOf({ elapsed: 30 });
  await state.clock.advance(5000);
  expect(await band($)).toContain('0m 30s');
  expect(returned).toBe(false);
  state.snapshot = viewOf({ running: [{ role: 'adjudicator', name: 'assessment', seconds: 1 }] });
  await state.clock.advance(5000);
  expect(await band($)).toContain('assessment');
  expect(state.notices).toEqual([]);
  await state.clock.advance(5000);
  expect(await running).toEqual(state.result);
  const reads = state.reads.length;
  await state.clock.advance(30000);
  expect(state.reads.length).toBe(reads);
});

test('child calls and unrelated commands do not discover or display review progress', async ($, on) => {
  const state = backend(on);
  await run($, { agentId: 'child-1' });
  await run($, { command: 'git status' });
  expect(state.reads).toEqual([]);
  expect(state.notices).toEqual([]);
  expect(state.calls.length).toBe(2);
  state.manifests = [];
  await run($, { command: 'echo "review_entry.py"' });
  expect(state.reads.length).toBe(1);
  expect(state.notices).toEqual([]);
});

test('display opt-out stops polling without altering the native command or result', async ($, on) => {
  const state = backend(on);
  state.snapshot = { enabled: false };
  expect(await run($)).toEqual(state.result);
  expect(state.calls[0].command).toBe(COMMAND);
  expect(state.notices).toEqual([]);
  expect(state.rows).toEqual([]);
  const reads = state.reads.length;
  await state.clock.advance(60000);
  expect(state.reads.length).toBe(reads);
});

test('a running review can disable automatic messages without interrupting its work', async ($, on) => {
  const state = backend(on);
  await run($);
  const notices = state.notices.length;
  state.snapshot = { enabled: false };
  await state.clock.advance(5000);
  const reads = state.reads.length;
  await state.clock.advance(60000);
  expect(state.reads.length).toBe(reads);
  expect(state.notices.length).toBe(notices);
  expect(await band($)).not.toContain('security');
  expect(state.calls.length).toBe(1);
});

test('snapshot failures are visible once, do not block work, and recover on the next read', async ($, on) => {
  const state = backend(on);
  await run($);
  state.failed = true;
  await state.clock.advance(15000);
  expect(state.notices.length).toBe(1);
  expect(state.notices.at(-1).text).toMatch('unavailable');
  state.failed = false;
  await state.clock.advance(5000);
  expect(state.notices.length).toBe(1);
  expect(await band($)).toContain('security');
  expect(state.calls.length).toBe(1);
});

test('malformed or truncated discovery keeps the native result and tells the agent no progress is shown', async ($, on) => {
  const state = backend(on);
  state.malformed = true;
  expect(await run($)).toEqual({ ...state.result, context: [expect.stringContaining('progress display is unavailable')] });
  expect(state.notices.at(-1).text).toMatch('unavailable');
  state.malformed = false;
  state.truncated = true;
  expect((await run($, { tool_use_id: 'launch-2' })).result).toEqual(state.result.result);
  const reads = state.reads.length;
  await state.clock.advance(60000);
  expect(state.reads.length).toBe(reads);
});

test('concurrent calls for the same manifest do not duplicate or stop an existing display', async ($, on) => {
  const state = backend(on);
  await run($);
  state.result = { result: { stdout: '', stderr: 'Controller already running', interrupted: false }, isError: true };
  expect(await run($, { tool_use_id: 'launch-2' })).toEqual(state.result);
  expect(await band($)).toContain('security');
  state.snapshot = viewOf({ running: [{ role: 'adjudicator', name: 'assessment', seconds: 1 }] });
  await state.clock.advance(30000);
  expect(await band($)).toContain('assessment');
  expect(state.notices).toEqual([]);
});

test('terminal background task output stops observation even when the review log remains open', async ($, on) => {
  const state = backend(on);
  await run($);
  state.result = { result: { task: { status: 'failed' } } };
  await $.tool.run({ tool: 'TaskOutput', tool_use_id: 'wait-1', task_id: 'task-1', block: true, timeout: 1000 });
  const reads = state.reads.length;
  await state.clock.advance(60000);
  expect(state.reads.length).toBe(reads);
  expect(state.calls.length).toBe(2);
  expect(state.notices.at(-1).text).toMatch('without a retained final report or closed review lifecycle');
});

test('native task notifications stop only their own root review without rendering the notification', async ($, on) => {
  const state = backend(on);
  await run($);
  const notify = (id, extra = {}) => $.prompt.submit({
    text: `<task-notification>\n<task-id>${id}</task-id>\n<status>failed</status>\n</task-notification>`,
    origin: { kind: 'task-notification' }, ...extra,
  });
  for (const [id, extra] of [
    ['other-task', {}],
    ['task-1', { origin: { kind: 'human' } }],
    ['task-1', { agentId: 'child-1' }],
  ]) {
    const reads = state.reads.length;
    await notify(id, extra);
    await state.clock.advance(5000);
    expect(state.reads.length).toBeGreaterThan(reads);
  }
  await notify('task-1');
  const reads = state.reads.length;
  await state.clock.advance(60000);
  expect(state.reads.length).toBe(reads);
  expect(state.notices.at(-1).text).toMatch('without a retained final report or closed review lifecycle');
});

test('ending a session cancels timers, discards a late snapshot and allows a new session', async ($, on) => {
  const state = backend(on);
  await run($);
  state.readDelay = 1000;
  state.snapshot = {
    ...RUNNING, signature: 'late', message: 'Must not reach the next session', report_enabled: true, done: true,
    report: { identity: 'late-report', path: '/private/report.md', text: '# Must not reach the next session\n' },
  };
  await state.clock.advance(5000);
  await $.session.end({ reason: 'clear', sessionId: 'session-1', resume: { id: 'session-1' } });
  const reads = state.reads.length;
  await state.clock.advance(60000);
  expect(state.notices).toEqual([]);
  expect(await band($)).not.toContain('security');
  expect(state.reads.length).toBe(reads);
  expect(state.reports).toEqual([]);
  state.sessionId = 'session-2';
  state.readDelay = 0;
  state.snapshot = { ...RUNNING };
  await run($);
  expect(await band($)).toContain('security');
});

test('the band lists each running worker with its time, the run totals and any failure', async ($, on) => {
  const state = backend(on);
  state.snapshot = viewOf({
    title: 'proj\u001b[31m (pr:1)', elapsed: 4392, queued: 2,
    groups: [
      { label: 'reviewers', done: 11, total: 12, filled: 9, width: 10 },
      { label: 'adjudicators', done: 0, total: 4, filled: 0, width: 10 },
    ],
    running: [{ role: 'adjudicator', name: 'unit-tests', seconds: 130 }, { role: 'reviewer', name: 'privacy', seconds: 45 }, { role: 'adjudicator', name: 'comments', seconds: null }],
    failed: [{ role: 'reviewer', name: 'security', seconds: 182 }, { role: 'merge adjudicator', name: 'design', seconds: null }], ended: null,
  });
  await run($);
  const drawn = await band($);
  for (const text of ['started 13:38', '1h 13m 12s', 'reviewers', '█████████', '░', ' 11/12', 'adjudicators',
    'queued', 'adjudicator:', 'reviewer:', 'unit-tests', '2m 10s', 'privacy', '0m 45s', 'comments', 'starting', 'failed', 'security', 'ran 3m 02s', 'design']) {
    expect(drawn).toContain(text);
  }
  expect(drawn).not.toContain('\\u001b');
  expect(drawn).not.toContain('ended');
  const failedRow = (role, name) => new RegExp(
    `"children":\\["${role}: +"\\]\\},\\{"type":"Text","props":\\{"color":"red"\\},"children":\\["${name}`);
  expect(drawn).toMatch(failedRow('reviewer', 'security'));
  expect(drawn).toMatch(failedRow('merge adjudicator', 'design'));
});

for (const rows of [
  { running: [{ name: 'assessment', seconds: 1 }] },
  { running: [], failed: [{ name: 'assessment', seconds: null }] },
]) {
  test('a view with a row that has no role is withheld and reported as unavailable', async ($, on) => {
    const state = backend(on);
    state.snapshot = viewOf(rows);
    await run($);
    expect(state.notices.at(-1).text).toMatch('unavailable');
    expect(await band($)).not.toContain('assessment');
  });
}

test('a finished review leaves one permanent summary row before its report', async ($, on) => {
  const state = backend(on);
  await run($);
  const text = '# Final report\n';
  state.snapshot = {
    enabled: true, report_enabled: true, done: true, message: 'review (started 13:38, elapsed 0m 09s)\n\n  ended         complete',
    view: { ...VIEW, elapsed: 9, running: [], queued: 0, ended: 'complete' },
    report: { identity: 'report-identity', path: '/private/report.md', text },
  };
  await state.clock.advance(5000);
  const names = state.rows.map(row => row.message.name);
  expect(names.filter(name => name === 'ioncache-ai-tools.reviewprogress').length).toBe(1);
  expect(names.indexOf('ioncache-ai-tools.reviewprogress')).toBeLessThan(names.indexOf('ioncache-ai-tools.reviewreport'));
  const row = state.rows.find(item => item.message.name === 'ioncache-ai-tools.reviewprogress').message;
  expect(row.content[0].text).toBe(state.snapshot.message);
  expect(row.data.view.ended).toBe('complete');
  const tree = await $.ui.render({
    surface: 'terminal', plugin: 'ioncache-ai-tools', component: 'reviewprogress',
    requestId: 'row:summary', props: { text: row.content[0].text, data: row.data },
  });
  expect(JSON.stringify(tree)).toContain('complete');
  expect(JSON.stringify(tree)).toContain('0m 09s');
  expect(await band($)).not.toContain('security');
  await state.clock.advance(60000);
  expect(state.rows.filter(item => item.message.name === 'ioncache-ai-tools.reviewprogress').length).toBe(1);
});

test('a refused summary row never blocks the report or adds a notice', async ($, on) => {
  const state = backend(on);
  state.refuseLink = true;
  await run($);
  state.snapshot = {
    enabled: true, report_enabled: true, done: true, message: 'review ended',
    view: { ...VIEW, running: [], queued: 0, ended: 'complete' },
    report: { identity: 'report-identity', path: '/private/report.md', text: '# Final report\n' },
  };
  await state.clock.advance(5000);
  expect(state.reports.length).toBe(1);
  expect(state.notices).toEqual([]);
});

test('rediscovering a finished review for report replay adds no second summary', async ($, on) => {
  const state = backend(on);
  await run($);
  state.snapshot = {
    enabled: true, report_enabled: true, done: true, message: 'review ended',
    view: { ...VIEW, running: [], queued: 0, ended: 'complete' },
    report: { identity: 'report-identity', path: '/private/report.md', text: '# Final report\n' },
  };
  await state.clock.advance(5000);
  await run($, { tool_use_id: 'replay-1' });
  await state.clock.advance(5000);
  const summaries = state.rows.filter(row => row.message.name === 'ioncache-ai-tools.reviewprogress');
  expect(summaries.length).toBe(1);
  expect(state.reports.length).toBeGreaterThan(1);
});

test('disabling live progress mid-review removes the band while report display keeps observing', async ($, on) => {
  const state = backend(on);
  await run($);
  expect(await band($)).toContain('security');
  state.snapshot = { enabled: false, report_enabled: true, done: false };
  await state.clock.advance(5000);
  expect(await band($)).not.toContain('security');
  const reads = state.reads.length;
  await state.clock.advance(10000);
  expect(state.reads.length).toBeGreaterThan(reads);
});

test('a closed lifecycle replaces the band with the summary while the report is still pending', async ($, on) => {
  const state = backend(on);
  await run($);
  state.snapshot = {
    enabled: true, report_enabled: true, done: false, message: 'review ended',
    view: { ...VIEW, running: [], queued: 0, ended: 'complete' }, report: null,
  };
  await state.clock.advance(5000);
  expect(await band($)).not.toContain('security');
  expect(state.rows.filter(row => row.message.name === 'ioncache-ai-tools.reviewprogress').length).toBe(1);
  const reads = state.reads.length;
  await state.clock.advance(10000);
  expect(state.reads.length).toBeGreaterThan(reads);
  expect(state.rows.filter(row => row.message.name === 'ioncache-ai-tools.reviewprogress').length).toBe(1);
});

test('a native refusal is preserved and does not leave a background display running', async ($, on) => {
  const state = backend(on);
  state.result = { deny: 'Native refusal' };
  expect(await run($, { run_in_background: true })).toEqual(state.result);
  const reads = state.reads.length;
  await state.clock.advance(60000);
  expect(state.reads.length).toBe(reads);
});

test('session end during discovery prevents late timers for every command in the batch', async ($, on) => {
  const state = backend(on);
  state.manifests = [MANIFEST, '/other/reports/launches.json'];
  state.readDelay = 1000;
  const running = run($);
  await state.clock.advance(1000);
  await $.session.end({ reason: 'clear', sessionId: 'session-1', resume: { id: 'session-1' } });
  await state.clock.advance(2000);
  expect(await running).toEqual(state.result);
  const reads = state.reads.length;
  await state.clock.advance(60000);
  expect(state.reads.length).toBe(reads);
  expect(state.notices).toEqual([]);
});

test('an altered review run is refused with its reason before it launches', async ($, on) => {
  const state = backend(on);
  state.rejection = 'Run next_command_line exactly as given.';
  const altered = 'python3 -B "/plugin/scripts/review_entry.py" run "$D/setup.json"';
  expect(await run($, { command: altered })).toEqual({ deny: state.rejection });
  expect(state.calls.length).toBe(0);
  expect(await run($, { run_in_background: true })).toEqual(state.result);
});
