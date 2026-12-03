import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { Bridge, parsePrecheck, isLogicFile, readonlySnapshot, reviewJSON } from '../src/bridge.js';
import { Store } from '../src/store.js';

function fixture(t, options = {}) {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'fix-code-bridge-'));
  t.after(() => fs.rmSync(folder, { recursive: true, force: true }));
  const store = new Store(path.join(folder, 'state.sqlite'));
  t.after(() => store.close());
  const repository = { path: folder, base: 'origin/main', baseBranch: 'main', remote: 'origin', github: 'example/app' };
  const config = { teamId: 'T123', allowedUsers: ['U123', 'U456'], allowedChannels: ['C123'], operators: [], runtime: 'codex', repositories: { app: repository }, stateDir: folder, skillPath: '/fixture/skill', allowNetwork: true, maxRepairRounds: 1, models: { codex: { precheck: 'cheap', architect: 'strong', implementer: 'cheap', reviewer: 'strong' } }, allowedModels: { codex: ['strong', 'cheap'] } };
  const calls = [], posts = [], commands = [], published = [], publishOptions = [], state = { head: undefined, status: '', untracked: '' }; let publications = 0;
  const runner = { async run(request) {
    calls.push(request);
    if (options.run) return options.run(request, calls);
    return { text: request.phase === 'reviewer' ? '{"verdict":"pass","summary":"Verified","findings":[]}' : `${request.phase} evidence`, sessionId: 'fixture-session' };
  } };
  const bridge = new Bridge(config, store, runner, { async post(payload) { posts.push(payload); if (options.post) return options.post(payload); return { ts: '123.99' }; } }, 'UBOT', {
    async prepareTask(c, task) { return { ...task, worktree: folder, branch: 'fix-code/task', guardState: '/fixture/guard.json', gitCommonDir: '/fixture/git', baseCommit: 'base' }; },
    async guardCheck() { return { ok: true }; }, async checkExistingPR() { if (options.closedPR) throw new Error('PR is merged/closed.'); },
    async command(cmd, args) { commands.push(args); if (args[0] === 'rev-parse') return state.head ?? options.startCommit ?? 'start0\n'; if (args[0] === 'status') return state.status; if (args[0] === 'rev-list') return options.revList?.(args.at(-1)) ?? options.commits ?? '1\n'; if (args[0] === 'ls-files') return state.untracked; if (args.includes('--numstat')) return options.numstat ?? '1\t1\ta.js\n'; return args.includes('--name-only') ? (options.nameOnly ?? 'a.js\nb.js') : '2 files changed'; },
    async publishPR(c, task, result, outputDir, signal, options) { publications++; published.push(result); publishOptions.push(options); return 'https://github.com/example/app/pull/1'; },
    ...(options.repositoryRouter ? { repositoryRouter: options.repositoryRouter } : {})
  });
  return { folder, store, config, calls, posts, commands, published, publishOptions, state, bridge, publications: () => publications };
}
// What a reader sees: the formatted sections of an outbox entry or the blocks of a post, else the plain text.
const shown = message => message.sections ? message.sections.map(s => s.mrkdwn ?? s.plain).join('\n') : message.blocks ? message.blocks.map(b => b.text.text).join('\n') : message.text;
function event(text = '<@UBOT> run repo=app -- fix the bug', overrides = {}) {
  return { team_id: 'T123', event_id: 'Ev1', event: { type: 'app_mention', user: 'U123', channel: 'C123', ts: '123.1', text, ...overrides } };
}

test('durable intake deduplicates events and executes cheap precheck then strong architect/coordinator/reviewer with original-thread replies', async t => {
  const f = fixture(t, { run: async request => ({ text: request.phase === 'precheck' ? pre('advanced') : request.phase === 'reviewer' ? '{"verdict":"pass","summary":"Verified","findings":[]}' : `${request.phase} evidence` }) });
  const accepted = await f.bridge.receive(event());
  assert.equal(accepted.accepted, true);
  assert.equal((await f.bridge.receive(event())).accepted, false);
  assert.equal(f.store.listJobs().length, 1);
  await f.bridge.tick();
  assert.deepEqual(f.calls.map(c => c.model), ['cheap', 'strong', 'strong', 'strong']);
  assert.equal(f.publications(), 1);
  assert.equal(f.store.getTask(accepted.taskId).status, 'succeeded');
  assert.match(f.calls[1].prompt, /Do not push or create a PR yourself/);
  await f.bridge.flushOutbox();
  assert.equal(f.posts.length, 3, 'only queued, acknowledgement and final result replies are posted');
  assert.equal(f.posts[0].text, `Task ${accepted.taskId} queued.`);
  assert.equal(shown(f.posts[0]), `:hourglass: *Queued* · task \`${accepted.taskId}\`\nProvider: \`codex\`\nRepository: \`example/app\``);
  assert.equal(shown(f.posts[1]), ':hourglass_flowing_sand: *Started*\nMode: `advanced`\nEstimate: about 20 min\nUpdates every 5 min');
  assert.match(shown(f.posts[2]), /^:white_check_mark: \*<https:\/\/github\.com\/example\/app\/pull\/1\|PR #1>\* opened as draft\nBranch: `fix-code\/task`\nMode: `advanced`\nReview: passed\nLogic files: 2 predicted, 2 changed\n[\s\S]*Precheck: because/);
  assert.ok(f.posts.every(p => p.channel === 'C123' && p.thread_ts === '123.1'));
  assert.ok(f.posts.every(p => !p.text.includes('<@')));
});

test('PR draft policy follows the implementer VERIFICATION line', async t => {
  const cases = [
    ['all checks ran.\nVERIFICATION: complete', false, null, /PR #1>\* ready for review\n(?![\s\S]*Draft because)/],
    ['ran some.\nVERIFICATION: incomplete: suite unrunnable', true, 'suite unrunnable', /PR #1>\* opened as draft[\s\S]*\nDraft because: suite unrunnable/],
    ['no verification line', true, 'implementer did not report complete verification', /opened as draft[\s\S]*\nDraft because: implementer did not report/],
    ['VERIFICATION: complete\nVERIFICATION: incomplete: later failure', true, 'later failure', /opened as draft/]
  ];
  for (const [impl, draft, reason, text] of cases) {
    const f = fixture(t, { run: modeRun(pre('simple'), impl) });
    await f.bridge.receive(event()); await f.bridge.tick(); await f.bridge.flushOutbox();
    assert.deepEqual(f.publishOptions, [{ draft, draftReason: reason }], impl);
    assert.equal(f.store.listJobs()[0].draft, draft);
    assert.match(shown(f.posts.at(-1)), text, impl);
    assert.match(f.calls.find(c => c.phase === 'implementer').prompt, /VERIFICATION: complete/);
  }
});

test('unauthorized/bot/cross-workspace/Slack Connect reports cause no job or response', async t => {
  const f = fixture(t);
  for (const body of [event(undefined, { user: 'UOTHER' }), event(undefined, { bot_id: 'B123' }), { ...event(), team_id: 'TOTHER' }, { ...event(), is_ext_shared_channel: true }]) await f.bridge.receive(body);
  assert.equal(f.store.listJobs().length, 0);
  assert.equal(f.store.listOutbox().length, 0);
});

test('wildcard accepts distinct valid channels while retaining workspace, user, ID, and shared-channel restrictions', async t => {
  const f = fixture(t);
  f.config.allowedChannels = ['*'];
  assert.equal((await f.bridge.receive(event('<@UBOT> run repo=app -- fix the bug', { channel: 'C123' }))).accepted, true);
  assert.equal((await f.bridge.receive({ ...event('<@UBOT> run repo=app -- fix another bug', { channel: 'G456', ts: '124.1' }), event_id: 'Ev2' })).accepted, true);
  for (const body of [
    { ...event(undefined, { channel: 'D789', ts: '125.1' }), event_id: 'Ev3' },
    { ...event(undefined, { channel: '', ts: '126.1' }), event_id: 'Ev4' },
    { ...event(undefined, { channel: 'C789', user: 'UOTHER', ts: '127.1' }), event_id: 'Ev5' },
    { ...event(undefined, { channel: 'C789', ts: '128.1' }), team_id: 'TOTHER', event_id: 'Ev6' },
    { ...event(undefined, { channel: 'C789', ts: '129.1', is_ext_shared_channel: true }), event_id: 'Ev7' }
  ]) assert.equal((await f.bridge.receive(body)).accepted, false);
  assert.equal(f.store.listJobs().length, 2);
});

test('explicit channel lists continue to restrict intake', async t => {
  const f = fixture(t);
  f.config.allowedChannels = ['C123'];
  assert.equal((await f.bridge.receive(event())).accepted, true);
  assert.equal((await f.bridge.receive({ ...event('<@UBOT> run repo=app -- another', { channel: 'C456', ts: '124.1' }), event_id: 'Ev2' })).accepted, false);
  assert.equal(f.store.listJobs().length, 1);
});

test('another allowlisted user cannot control the owner’s task', async t => {
  const f = fixture(t);
  await f.bridge.receive(event());
  await f.bridge.receive({ ...event('<@UBOT> cancel', { user: 'U456', thread_ts: '123.1', ts: '123.2' }), event_id: 'Ev2' });
  assert.equal(f.store.nextJob().status, 'queued');
  assert.match(f.store.listOutbox().at(-1).text, /Only this task/);
});

test('followups stay on one task/branch and queued cancellation is durable', async t => {
  const f = fixture(t);
  const first = await f.bridge.receive(event());
  await f.bridge.receive({ ...event('<@UBOT> followup implementer_model=strong -- also cover retry', { thread_ts: '123.1', ts: '123.2' }), event_id: 'Ev2' });
  assert.equal(f.store.listTasks().length, 1);
  assert.equal(f.store.listJobs().length, 2);
  assert.equal(f.store.listJobs()[1].models.implementer, 'strong');
  await f.bridge.receive({ ...event('<@UBOT> cancel', { thread_ts: '123.1', ts: '123.3' }), event_id: 'Ev3' });
  assert.ok(f.store.jobsForTask(first.taskId).every(job => job.status === 'canceled'));
  await f.bridge.tick(); assert.equal(f.calls.length, 0);
});

test('model overrides in request body are inert; header overrides must be allowlisted', async t => {
  const f = fixture(t);
  await f.bridge.receive(event('<@UBOT> run repo=app -- code example model=untrusted $(touch /tmp/no)'));
  assert.equal(f.store.nextJob().models.implementer, 'cheap');
  await f.bridge.receive({ ...event('<@UBOT> run repo=app model=untrusted -- fix', { ts: '124.1' }), event_id: 'Ev2' });
  assert.equal(f.store.listJobs().length, 1);
});

test('failed or contradictory review never publishes', async t => {
  for (const verdict of [JSON.stringify({ verdict: 'blocked', summary: 'No reproduction evidence', findings: [] }), 'not JSON', JSON.stringify({ verdict: 'pass', summary: 'But bug remains', findings: ['bug'] })]) {
    const f = fixture(t, { run: async request => ({ text: request.phase === 'reviewer' ? verdict : 'done' }) });
    await f.bridge.receive(event()); await f.bridge.tick();
    assert.equal(f.publications(), 0);
    assert.equal(f.store.listTasks()[0].status, 'failed');
  }
});

test('reviewJSON extracts a verdict wrapped in prose', () => {
  const verdict = { verdict: 'changes_requested', summary: 'Uses {braces} and "quotes"', findings: ['fix } here'] };
  assert.deepEqual(reviewJSON(`Still reviewing the diff. Checking a {state} overlap first.\n\n${JSON.stringify(verdict)}`), verdict);
  assert.deepEqual(reviewJSON('Draft: {"verdict":"pass","summary":"x","findings":[]}\nFinal:\n```json\n' + JSON.stringify(verdict) + '\n```'), verdict);
  assert.throws(() => reviewJSON('No verdict here {"summary":"x"}'), /did not return a valid verdict/);
  assert.throws(() => reviewJSON('Prose {"verdict":"pass"}'), /verdict was incomplete/);
});

test('repair loop is bounded and uses cheap model before a fresh review', async t => {
  let reviews = 0;
  const f = fixture(t, { run: async request => ({ text: request.phase === 'precheck' ? pre('advanced') : request.phase === 'reviewer' ? JSON.stringify({ verdict: ++reviews === 1 ? 'changes_requested' : 'pass', summary: 'review', findings: reviews === 1 ? ['add regression'] : [] }) : 'evidence' }) });
  await f.bridge.receive(event()); await f.bridge.tick();
  assert.deepEqual(f.calls.map(c => c.phase), ['precheck', 'architect', 'implementer', 'reviewer', 'implementer', 'reviewer']);
  assert.equal(f.publications(), 1);
});

const pre = (mode, extra = {}) => JSON.stringify({ mode, reason: 'because', predicted_files: 2, estimated_minutes: 20, predicted_areas: ['src'], risk_flags: [], confidence: 'high', ...extra });
const modeRun = (precheck, impl = 'done') => async request => ({ text: request.phase === 'precheck' ? precheck : request.phase === 'reviewer' ? '{"verdict":"pass","summary":"ok","findings":[]}' : impl });
const phases = f => f.calls.map(c => c.phase);

test('simple mode skips architect and reviewer and publishes with the outcome stated', async t => {
  const f = fixture(t, { run: modeRun(pre('simple')) });
  await f.bridge.receive(event()); await f.bridge.tick();
  assert.deepEqual(phases(f), ['precheck', 'implementer']);
  assert.equal(f.publications(), 1);
  const job = f.store.listJobs()[0];
  assert.equal(job.mode, 'simple'); assert.equal(f.store.listTasks()[0].mode, 'simple');
  assert.match(f.calls[1].prompt, /Execution mode: simple/);
  assert.match(f.calls[1].prompt, /SCOPE_EXCEEDED/);
  assert.match(shown(f.store.listOutbox().at(-1)), /\nReview: not required\n/);
});

test('simple escalates to medium on SCOPE_EXCEEDED and then runs the reviewer', async t => {
  const f = fixture(t, { run: modeRun(pre('simple'), 'done\nSCOPE_EXCEEDED: touched auth') });
  await f.bridge.receive(event()); await f.bridge.tick();
  assert.deepEqual(phases(f), ['precheck', 'implementer', 'reviewer']);
  const job = f.store.listJobs()[0];
  assert.equal(job.mode, 'medium'); assert.equal(job.escalation.from, 'simple');
  assert.equal(f.publications(), 1);
  assert.match(shown(f.store.listOutbox().at(-1)), /\nReview: passed\n/);
});

test('simple escalates only when more than six logic files change', async t => {
  const f = fixture(t, { run: modeRun(pre('simple')), nameOnly: 'a\nb\nc\nd\ne\nf\ng' });
  await f.bridge.receive(event()); await f.bridge.tick();
  assert.deepEqual(phases(f), ['precheck', 'implementer', 'reviewer']);
  const g = fixture(t, { run: modeRun(pre('simple')), nameOnly: 'a\nb\nc\nd\ne\nf' });
  await g.bridge.receive(event()); await g.bridge.tick();
  assert.deepEqual(phases(g), ['precheck', 'implementer']);
});

test('a precheck returning the removed fast mode falls back to medium', () => {
  assert.equal(parsePrecheck(pre('fast')).mode, 'medium');
  assert.match(parsePrecheck(pre('fast')).reason, /unreadable/);
});

test('tasks and jobs stored with the removed fast mode continue as simple', async t => {
  const f = fixture(t, { run: modeRun(pre('simple')) });
  const accepted = await f.bridge.receive(event()); await f.bridge.tick();
  const taskId = accepted.taskId;
  // A job queued before the upgrade still holds requestedMode fast.
  await f.bridge.receive({ ...event('<@UBOT> followup -- also add a test', { ts: '123.2', thread_ts: '123.1' }), event_id: 'Ev2' });
  f.store.saveJob({ ...f.store.jobsForTask(taskId).find(job => job.status === 'queued'), requestedMode: 'fast' });
  let start = f.calls.length;
  await f.bridge.tick();
  let job = f.store.jobsForTask(taskId).at(-1);
  assert.equal(job.mode, 'simple'); assert.deepEqual(f.calls.slice(start).map(c => c.phase), ['implementer']);
  assert.match(f.calls[start].prompt, /Execution mode: simple/);
  // A followup without a mode takes the stored task mode, which a task created before the upgrade may hold as fast.
  f.store.saveTask({ ...f.store.getTask(taskId), mode: 'fast' });
  await f.bridge.receive({ ...event('<@UBOT> followup -- also add a changelog line', { ts: '123.3', thread_ts: '123.1' }), event_id: 'Ev3' });
  start = f.calls.length;
  await f.bridge.tick();
  job = f.store.jobsForTask(taskId).at(-1);
  assert.equal(job.mode, 'simple'); assert.equal(f.store.getTask(taskId).mode, 'simple');
  assert.deepEqual(f.calls.slice(start).map(c => c.phase), ['precheck', 'implementer']);
  // A retry keeps the previous job's explicit mode, which may be stored as fast.
  f.store.saveJob({ ...f.store.jobsForTask(taskId).at(-1), requestedMode: 'fast' });
  f.store.saveTask({ ...f.store.getTask(taskId), status: 'failed' });
  await f.bridge.receive({ ...event('<@UBOT> retry', { ts: '123.4', thread_ts: '123.1' }), event_id: 'Ev4' });
  start = f.calls.length;
  await f.bridge.tick();
  job = f.store.jobsForTask(taskId).at(-1);
  assert.equal(job.requestedMode, 'simple'); assert.equal(job.mode, 'simple');
  assert.deepEqual(f.calls.slice(start).map(c => c.phase), ['implementer']);
  assert.match(f.calls[start].prompt, /Execution mode: simple/);
});

test('medium within prediction skips review; exceeding the prediction requires it', async t => {
  const f = fixture(t, { run: modeRun(pre('medium', { predicted_files: 4 })), nameOnly: 'a\nb\nc\nd' });
  await f.bridge.receive(event()); await f.bridge.tick();
  assert.deepEqual(phases(f), ['precheck', 'implementer']);
  assert.equal(f.publications(), 1);
  const g = fixture(t, { run: modeRun(pre('medium', { predicted_files: 2 })), nameOnly: 'a\nb\nc\nd\ne' });
  await g.bridge.receive(event()); await g.bridge.tick();
  assert.deepEqual(phases(g), ['precheck', 'implementer', 'reviewer']);
  assert.equal(g.publications(), 1);
});

test('explicit mode= skips precheck; followup never auto-downgrades but explicit mode can lower', async t => {
  const f = fixture(t, { run: modeRun(pre('simple')) });
  await f.bridge.receive(event('<@UBOT> run repo=app mode=advanced -- big change')); await f.bridge.tick();
  assert.deepEqual(phases(f), ['architect', 'implementer', 'reviewer']);
  assert.equal(f.store.listTasks()[0].mode, 'advanced');
  f.calls.length = 0;
  await f.bridge.receive({ ...event('<@UBOT> followup -- tweak', { thread_ts: '123.1', ts: '123.2' }), event_id: 'Ev2' }); await f.bridge.tick();
  assert.deepEqual(phases(f), ['precheck', 'architect', 'implementer', 'reviewer']);
  f.calls.length = 0;
  await f.bridge.receive({ ...event('<@UBOT> followup mode=simple -- tiny', { thread_ts: '123.1', ts: '123.3' }), event_id: 'Ev3' }); await f.bridge.tick();
  assert.deepEqual(phases(f), ['implementer']);
  assert.equal(f.store.getTask(f.store.listTasks()[0].id).mode, 'simple');
});

test('in-prediction medium with SCOPE_EXCEEDED is reviewed', async t => {
  const f = fixture(t, { run: modeRun(pre('medium', { predicted_files: 4 }), 'done\nSCOPE_EXCEEDED: extra area'), nameOnly: 'a\nb' });
  await f.bridge.receive(event()); await f.bridge.tick();
  assert.deepEqual(phases(f), ['precheck', 'implementer', 'reviewer']);
});

test('explicit mode=medium always runs independent review', async t => {
  const f = fixture(t, { run: modeRun(pre('simple')) });
  await f.bridge.receive(event('<@UBOT> run repo=app mode=medium -- change')); await f.bridge.tick();
  assert.deepEqual(phases(f), ['implementer', 'reviewer']);
  assert.match(shown(f.store.listOutbox().at(-1)), /\nReview: passed\n/);
});

test('published result leads with the outcome even when implementer output is huge', async t => {
  const f = fixture(t, { run: modeRun(pre('simple'), 'x'.repeat(13000)) });
  await f.bridge.receive(event()); await f.bridge.tick();
  assert.equal(f.published.length, 1);
  assert.match(f.published[0].slice(0, 12000), /^Mode: simple\. Independent review: not required/);
});

test('a request needing no code change succeeds with the answer and publishes nothing', async t => {
  const f = fixture(t, { run: modeRun(pre('simple', { reason: 'Not a code change.', predicted_files: null }), '2 + 2 = 4'), commits: '0\n' });
  const accepted = await f.bridge.receive(event('<@UBOT> run repo=app -- Hva er 2+2'));
  await f.bridge.tick();
  assert.deepEqual(phases(f), ['precheck', 'implementer']);
  assert.equal(f.publications(), 0);
  assert.equal(f.store.getTask(accepted.taskId).status, 'succeeded');
  assert.equal(f.store.listJobs()[0].calibration.changed_files, 0);
  const posts = f.store.listOutbox();
  assert.equal(posts.length, 3);
  assert.equal(shown(posts[2]), ':white_check_mark: *Finished with no code changes*\nNo PR was published: the branch has no commits to publish.\nMode: `simple`\nPrecheck: Not a code change.\n2 + 2 = 4');
});

test('no new commits with uncommitted files still fails at publication', async t => {
  const f = fixture(t, { run: async request => { if (request.phase === 'implementer') f.state.status = ' M a.js'; return modeRun(pre('simple'))(request); }, commits: '0\n' });
  await f.bridge.receive(event()); await f.bridge.tick();
  assert.equal(f.publications(), 1, 'publishPR is responsible for rejecting the dirty worktree');
});

test('failures report the precheck decision in the final message', async t => {
  const f = fixture(t, { run: modeRun(pre('advanced'), 'done') });
  f.bridge.git.publishPR = async () => { throw new Error('No task commits were created; no PR was published.'); };
  await f.bridge.receive(event()); await f.bridge.tick();
  const posts = f.store.listOutbox();
  assert.equal(posts.length, 3);
  assert.match(shown(posts[2]), /^:x: \*Failed\*\nNo task commits[\s\S]*\nMode: `advanced`\n/);
});

test('failures say where the session logs are and how to resume or retry', async t => {
  const f = fixture(t, { run: async request => { await request.onSession(`sess-${request.phase}`); return { text: request.phase === 'precheck' ? pre('advanced') : request.phase === 'reviewer' ? 'not JSON' : 'done' }; } });
  await f.bridge.receive(event()); await f.bridge.tick();
  const text = shown(f.store.listOutbox().at(-1)), job = f.store.listJobs()[0];
  assert.match(text, /did not return a valid verdict/);
  assert.ok(text.includes(`Phase outputs and session IDs:\n\`${path.join(f.folder, 'artifacts', job.taskId, job.id)}\``));
  assert.ok(text.includes(`*Resume the reviewer session locally*\n\`\`\`cd ${f.folder}\ncodex resume sess-reviewer\`\`\``));
  assert.match(text, /• `retry` reruns the request on `fix-code\/task`/);
});

test('unresolved review findings are posted and fix queues them for the implementer', async t => {
  let reviews = 0;
  const f = fixture(t, { run: async request => ({ text: request.phase === 'precheck' ? pre('advanced') : request.phase === 'reviewer' ? JSON.stringify(++reviews <= 2 ? { verdict: 'changes_requested', summary: 'Hold leaks into Next', findings: ['heldOutcome must not infer the hold from busy', 'add an e2e regression'] } : { verdict: 'pass', summary: 'ok', findings: [] }) : 'done' }) });
  await f.bridge.receive(event('<@UBOT> run repo=app mode=medium -- change')); await f.bridge.tick();
  const text = shown(f.store.listOutbox().at(-1));
  assert.match(text, /\*Independent review: changes requested\*\nHold leaks into Next\n\n1\. heldOutcome must not infer the hold from busy\n\n2\. add an e2e regression\nMention `fix` to address these findings on `fix-code\/task`/);
  assert.equal(f.publications(), 0);
  f.calls.length = 0;
  await f.bridge.receive({ ...event('<@UBOT> fix', { thread_ts: '123.1', ts: '123.2' }), event_id: 'Ev2' });
  const job = f.store.listJobs().at(-1);
  assert.deepEqual(job.findings, ['heldOutcome must not infer the hold from busy', 'add an e2e regression']);
  assert.equal(job.requestedMode, 'medium');
  assert.equal(job.request, 'change');
  await f.bridge.tick();
  assert.deepEqual(f.calls.map(c => c.phase), ['implementer', 'reviewer']);
  assert.match(f.calls[0].prompt, /"reviewFindings":\["heldOutcome must not infer the hold from busy"/);
  assert.equal(f.publications(), 1);
});

test('fix is rejected when no review requested changes', async t => {
  const f = fixture(t, { run: async request => { if (request.phase === 'implementer') throw new Error('boom'); return modeRun(pre('advanced'))(request); } });
  await f.bridge.receive(event()); await f.bridge.tick();
  assert.doesNotMatch(shown(f.store.listOutbox().at(-1)), /Mention `fix`/);
  await f.bridge.receive({ ...event('<@UBOT> fix', { thread_ts: '123.1', ts: '123.2' }), event_id: 'Ev2' });
  assert.match(f.posts.at(-1)?.text ?? f.store.listOutbox().at(-1).text, /Fix applies only after an independent review requested changes/);
  assert.equal(f.store.listJobs().length, 1);
});

test('low confidence without a risk flag does not bump the mode through tick', async t => {
  const f = fixture(t, { run: modeRun(pre('simple', { confidence: 'low' })) });
  await f.bridge.receive(event()); await f.bridge.tick();
  assert.equal(f.store.listJobs()[0].mode, 'simple');
  assert.deepEqual(phases(f), ['precheck', 'implementer']);
});

test('low confidence with a risk flag bumps simple past medium rules through tick', async t => {
  const f = fixture(t, { run: modeRun(pre('medium', { confidence: 'low', risk_flags: ['auth'] })) });
  await f.bridge.receive(event()); await f.bridge.tick();
  assert.equal(f.store.listJobs()[0].mode, 'advanced');
  assert.deepEqual(phases(f), ['precheck', 'architect', 'implementer', 'reviewer']);
});

test('logic-file count ignores test, doc and lockfile changes for escalation and review', async t => {
  const names = 'a.js\ntest/a.test.js\nsrc/b.spec.ts\nREADME.md\ndocs/x.png\npackage-lock.json\ntests/helper.js';
  const f = fixture(t, { run: modeRun(pre('simple')), nameOnly: names });
  await f.bridge.receive(event()); await f.bridge.tick();
  assert.deepEqual(phases(f), ['precheck', 'implementer']);
  const g = fixture(t, { run: modeRun(pre('medium', { predicted_files: 2 })), nameOnly: 'a.js\nb.js\n' + names });
  await g.bridge.receive(event()); await g.bridge.tick();
  assert.deepEqual(phases(g), ['precheck', 'implementer']);
});

test('calibration record is saved and written, and the outcome states logic files', async t => {
  const f = fixture(t, { run: modeRun(pre('simple', { predicted_files: 1 })), nameOnly: 'a.js\nREADME.md' });
  await f.bridge.receive(event()); await f.bridge.tick();
  const job = f.store.listJobs()[0];
  const expected = { model_mode: 'simple', mode_after_precheck: 'simple', final_mode: 'simple', predicted_files: 1, changed_files: 2, changed_logic_files: 1, escalated: false, reviewed: false, review_reason: null };
  assert.deepEqual(job.calibration, expected);
  const file = path.join(f.folder, 'artifacts', job.taskId, job.id, 'calibration.json');
  assert.deepEqual(JSON.parse(fs.readFileSync(file, 'utf8')), expected);
  assert.match(f.published[0], /Predicted\/actual logic files: 1\/1\./);
  const g = fixture(t);
  await g.bridge.receive(event('<@UBOT> run repo=app mode=medium -- change')); await g.bridge.tick();
  assert.equal(g.store.listJobs()[0].calibration.model_mode, null);
});

test('prompts read skill files per phase', async t => {
  const f = fixture(t, { run: modeRun(pre('advanced')) });
  await f.bridge.receive(event()); await f.bridge.tick();
  const prompt = phase => f.calls.find(c => c.phase === phase).prompt;
  assert.doesNotMatch(prompt('precheck'), /Use the installed fix-code skill/);
  assert.doesNotMatch(prompt('precheck'), /SKILL\.md/);
  assert.match(prompt('precheck'), /Read only the "Precheck" section of \/fixture\/skill\/references\/modes\.md/);
  assert.doesNotMatch(prompt('precheck'), /Simple = 1-2 logic files/);
  assert.match(prompt('architect'), /references\/modes\.md.*references\/change-types\.md/);
  assert.match(prompt('implementer'), /git-and-pr\.md/);
  assert.match(prompt('reviewer'), /references\/modes\.md/);
  for (const phase of ['architect', 'implementer', 'reviewer']) assert.match(prompt(phase), /Do not read model-policy\.md or integrations\.md/);
  assert.doesNotMatch(prompt('implementer'), /model-policy\.md\)|\/model-policy/);
});

test('change counting starts at the last published commit', async t => {
  const f = fixture(t, { run: modeRun(pre('simple')), startCommit: 'abc123\n' });
  const accepted = await f.bridge.receive(event()); await f.bridge.tick();
  assert.ok(f.commands.find(a => a.includes('--name-only')).includes('base..HEAD'), 'unpublished task: count from the task base');
  assert.equal(f.store.listJobs()[0].startCommit, 'abc123');
  assert.equal(f.store.getTask(accepted.taskId).publishedCommit, 'abc123');
  f.state.head = 'def456\n'; f.commands.length = 0;
  await f.bridge.receive({ ...event('<@UBOT> followup -- also fix b', { ts: '123.2', thread_ts: '123.1' }), event_id: 'Ev2' }); await f.bridge.tick();
  assert.ok(f.commands.find(a => a.includes('--name-only')).includes('abc123..HEAD'), 'published task: count from the published commit');
});

test('a run with no new edits publishes commits an earlier attempt left unpublished', async t => {
  let reviews = 0;
  // The first run changes seven logic files, so simple escalates to medium and is reviewed and rejected; the retry adds nothing and stays simple.
  const options = { run: async request => ({ text: request.phase === 'reviewer' ? JSON.stringify(++reviews === 1 ? { verdict: 'changes_requested', summary: 'Nothing was run', findings: ['run the suite'] } : { verdict: 'pass', summary: 'ok', findings: [] }) : 'done\nVERIFICATION: complete' }), startCommit: 'base\n', nameOnly: 'a.js\nb.js\nc.js\nd.js\ne.js\nf.js\ng.js', revList: range => range === 'later..HEAD' ? '0\n' : '3\n' };
  const f = fixture(t, options);
  f.config.maxRepairRounds = 0;
  const accepted = await f.bridge.receive(event('<@UBOT> run repo=app mode=simple -- center the title'));
  await f.bridge.tick();
  assert.equal(f.store.getTask(accepted.taskId).status, 'failed');
  assert.equal(f.publications(), 0);
  f.state.head = 'later\n'; options.nameOnly = 'a.js';
  await f.bridge.receive({ ...event('<@UBOT> retry', { ts: '123.2', thread_ts: '123.1' }), event_id: 'Ev2' }); await f.bridge.tick();
  assert.equal(f.publications(), 1, 'the carried commits are published');
  assert.equal(f.store.listJobs().at(-1).calibration.review_reason, 'earlier review unresolved');
  assert.match(shown(f.store.listOutbox().at(-1)), /No new edits this run; published the commits an earlier attempt left on the branch\./);
  await f.bridge.receive({ ...event('<@UBOT> followup -- create a PR then', { ts: '123.3', thread_ts: '123.1' }), event_id: 'Ev3' }); await f.bridge.tick();
  assert.equal(f.publications(), 1, 'nothing new to publish');
  assert.match(shown(f.store.listOutbox().at(-1)), /Finished with no code changes\*\n<https:\/\/github\.com\/example\/app\/pull\/1\|PR #1> already has every commit on this branch\./);
});

test('retry keeps the previous explicit mode', async t => {
  let fail = true;
  const f = fixture(t, { run: async request => { if (request.phase === 'implementer' && fail) { fail = false; throw new Error('boom'); } return modeRun(pre('simple'))(request); } });
  await f.bridge.receive(event('<@UBOT> run repo=app mode=medium -- change')); await f.bridge.tick();
  assert.equal(f.store.listJobs()[0].status, 'failed');
  await f.bridge.receive({ ...event('<@UBOT> retry', { thread_ts: '123.1', ts: '123.2' }), event_id: 'Ev2' });
  assert.equal(f.store.listJobs().at(-1).requestedMode, 'medium');
});

test('parsePrecheck normalizes unreadable, risky and invalid predictions', () => {
  const bad = parsePrecheck('nope');
  assert.equal(bad.mode, 'medium'); assert.equal(bad.predicted_files, null); assert.match(bad.reason, /medium with mandatory review/);
  assert.equal(parsePrecheck(pre('simple', { confidence: 'low' })).mode, 'simple');
  assert.equal(parsePrecheck(pre('simple', { confidence: 'bogus' })).confidence, 'medium');
  assert.equal(parsePrecheck(pre('medium', { confidence: 'low' })).mode, 'medium');
  assert.equal(parsePrecheck(pre('simple', { risk_flags: ['auth'] })).mode, 'medium');
  assert.equal(parsePrecheck(pre('simple', { confidence: 'low', risk_flags: ['auth'] })).mode, 'medium');
  assert.equal(parsePrecheck(pre('medium', { confidence: 'low', risk_flags: ['data'] })).mode, 'advanced');
  assert.equal(parsePrecheck(pre('advanced')).mode, 'advanced');
  assert.equal(parsePrecheck('```json\n' + pre('simple') + '\n```').mode, 'simple');
  assert.equal(parsePrecheck(pre('simple', { predicted_files: 0 })).predicted_files, null);
  assert.equal(parsePrecheck(pre('simple', { predicted_files: 1.5 })).predicted_files, null);
  assert.equal(parsePrecheck(pre('bogus')).mode, 'medium');
  assert.equal(parsePrecheck(pre('simple')).estimated_minutes, 20);
  for (const estimated_minutes of [0, 2.5, '10', 1441]) assert.equal(parsePrecheck(pre('simple', { estimated_minutes })).estimated_minutes, null);
  assert.equal(bad.estimated_minutes, null);
});

test('acknowledgement waits for the precheck estimate and status updates repeat until the result', async t => {
  let release;
  const implementing = new Promise(resolve => { release = resolve; });
  const f = fixture(t, { run: async request => { if (request.phase === 'implementer') await implementing; return modeRun(pre('simple', { estimated_minutes: 7 }))(request); } });
  f.config.statusIntervalMs = 20;
  await f.bridge.receive(event());
  assert.equal(f.store.listOutbox().length, 1, 'only the queued reply is posted before the precheck finishes');
  const running = f.bridge.tick();
  await new Promise(resolve => setTimeout(resolve, 75));
  release(); await running;
  const texts = f.store.listOutbox().map(shown).slice(1);
  assert.equal(texts[0], ':hourglass_flowing_sand: *Started*\nMode: `simple`\nEstimate: about 7 min\nUpdates every 1 min');
  assert.ok(texts.length >= 4, 'at least two status updates between acknowledgement and result');
  for (const text of texts.slice(1, -1)) assert.equal(text, ':hourglass_flowing_sand: *Still running* · `implementer`\n0 min elapsed\nEstimate: about 7 min');
  assert.match(texts.at(-1), /PR #1>\* opened as draft/);
  await new Promise(resolve => setTimeout(resolve, 50));
  assert.equal(f.store.listOutbox().length, texts.length + 1, 'status updates stop once the task is done');
});

test('explicit mode skips the estimate in the acknowledgement', async t => {
  const f = fixture(t, { run: modeRun(pre('simple')) });
  await f.bridge.receive(event('<@UBOT> run repo=app mode=medium -- change')); await f.bridge.tick();
  const [queuedReply, ack] = f.store.listOutbox().map(shown);
  assert.match(queuedReply, /\nRepository: `example\/app`\nMode: `medium` \(requested\)$/);
  assert.equal(ack, ':hourglass_flowing_sand: *Started*\nEstimate: unknown (precheck skipped)\nUpdates every 5 min');
});

test('two distinct risk categories make advanced; duplicates in one category do not', () => {
  const two = parsePrecheck(pre('medium', { risk_flags: ['security', 'concurrency'] }));
  assert.equal(two.mode, 'advanced'); assert.deepEqual(two.risk_flags, ['security', 'concurrency']); assert.equal(two.model_mode, 'medium');
  const one = parsePrecheck(pre('medium', { risk_flags: ['data', 'migration', 'data migration'] }));
  assert.equal(one.mode, 'medium'); assert.deepEqual(one.risk_flags, ['data/migration']);
});

test('non-risk flags move to notes and do not affect the mode', () => {
  const r = parsePrecheck(pre('simple', { risk_flags: ['public API', 'build/deploy'], notes: 'touches CLI' }));
  assert.equal(r.mode, 'simple'); assert.deepEqual(r.risk_flags, []); assert.deepEqual(r.notes, ['touches CLI', 'public API', 'build/deploy']);
  assert.deepEqual(parsePrecheck(pre('simple', { notes: ['a', 'b'] })).notes, ['a', 'b']);
});

test('isLogicFile excludes tests, docs and lockfiles but keeps source', () => {
  for (const f of ['test/a.js', 'src/__tests__/a.js', 'a.test.ts', 'a.spec.mjs', 'tests/test_a.py', 'test_a.py', 'a_test.go', 'README.md', 'notes.txt', 'docs/a.html', 'package-lock.json', 'sub/yarn.lock', 'go.sum']) assert.equal(isLogicFile(f), false, f);
  for (const f of ['src/bridge.js', 'a.py', 'main.go', 'src/contest/a.js', 'Makefile']) assert.equal(isLogicFile(f), true, f);
});

test('unreadable precheck falls back to medium with review and no architect in the pipeline', async t => {
  const f = fixture(t);
  await f.bridge.receive(event()); await f.bridge.tick();
  assert.equal(f.store.listJobs()[0].mode, 'medium');
  assert.deepEqual(phases(f), ['precheck', 'implementer', 'reviewer']);
});

test('cancellation aborts active run and never publishes', async t => {
  let started;
  const ready = new Promise(resolve => { started = resolve; });
  const f = fixture(t, { run: request => new Promise((resolve, reject) => { started(); request.signal.addEventListener('abort', () => reject(new Error('Canceled')), { once: true }); }) });
  await f.bridge.receive(event());
  const running = f.bridge.tick(); await ready;
  await f.bridge.receive({ ...event('<@UBOT> cancel', { thread_ts: '123.1', ts: '123.2' }), event_id: 'Ev2' });
  await running;
  assert.equal(f.store.listTasks()[0].status, 'canceled');
  assert.equal(f.publications(), 0);
});

test('restart marks interrupted runs and ambiguous replies without automatic retries', async t => {
  const f = fixture(t);
  const first = await f.bridge.receive(event());
  const job = f.store.nextJob(); job.status = 'running'; job.pid = null; f.store.saveJob(job);
  const entry = f.store.listOutbox()[0]; entry.status = 'sending'; f.store.saveOutbox(entry);
  f.bridge.recover();
  assert.equal(f.store.getTask(first.taskId).status, 'interrupted');
  assert.equal(f.store.getJob(job.id).status, 'interrupted');
  assert.equal(f.store.getOutbox(entry.id).status, 'uncertain');
  assert.equal(f.store.nextJob(), null);
  await f.bridge.receive({ ...event('<@UBOT> retry', { thread_ts: '123.1', ts: '123.2' }), event_id: 'Ev2' });
  assert.equal(f.store.nextJob().taskId, first.taskId);
});

test('closed PR blocks followup before model calls', async t => {
  const f = fixture(t, { closedPR: true });
  await f.bridge.receive(event()); await f.bridge.tick();
  assert.equal(f.calls.length, 0); assert.equal(f.publications(), 0);
});

test('network reply failure is uncertain and is not automatically sent twice', async t => {
  const f = fixture(t, { post: async () => { throw new Error('connection lost'); } });
  await f.bridge.receive(event()); await f.bridge.flushOutbox(); await f.bridge.flushOutbox();
  assert.equal(f.posts.length, 1);
  assert.equal(f.store.listOutbox()[0].status, 'uncertain');
});

test('status and cancel on an empty thread do not crash', async t => {
  const f = fixture(t);
  await f.bridge.receive(event('<@UBOT> status'));
  await f.bridge.receive({ ...event('<@UBOT> cancel'), event_id: 'Ev2' });
  assert.equal(f.store.listJobs().length, 0);
  assert.equal(f.store.listOutbox().length, 2);
});

function channelMode(f) {
  f.config.repositoryRouting = { mode: 'channel', cloneRoot: path.join(f.folder, 'repositories'), allowedOwners: [], channelOwners: {} };
  f.config.repositories = {};
}
function channelRepository(folder) {
  return { path: path.join(folder, 'repositories', '123'), base: 'origin/main', baseBranch: 'main', remote: 'origin', github: 'example/billing-service', githubId: 123 };
}

test('channel lookup happens after durable intake; thread context remains pinned across rename and followup', async t => {
  let lookups = 0, prepares = 0, changedName = false;
  let f;
  const router = {
    async resolve() { lookups++; return { channelName: changedName ? 'other-repo' : 'billing-service', repository: channelRepository(f.folder) }; },
    async prepare(task) { prepares++; assert.equal(f.store.getTask(task.id).repository.githubId, 123, 'binding must be durable before clone'); return task.repository; }
  };
  f = fixture(t, { repositoryRouter: router }); channelMode(f);
  const accepted = await f.bridge.receive(event('<@UBOT> run -- fix the retry bug'));
  assert.equal(accepted.accepted, true);
  assert.equal(lookups, 0);
  assert.equal(f.store.listJobs().length, 1);
  assert.equal(f.store.getTask(accepted.taskId).repository, null);
  assert.match(shown(f.store.listOutbox()[0]), /^:hourglass: \*Queued\* · task `\w+`\nProvider: `codex`$/, 'repository is not known yet');
  await f.bridge.tick();
  assert.equal(lookups, 1); assert.equal(prepares, 1);
  assert.equal(f.store.getTask(accepted.taskId).repository.github, 'example/billing-service');
  assert.match(f.calls[0].prompt, /Slack #billing-service → example\/billing-service/);
  assert.match(shown(f.store.listOutbox()[1]), /\*Started\*\nRepository: #billing-service → `example\/billing-service`\nMode: /);
  changedName = true;
  await f.bridge.receive({ ...event('<@UBOT> followup -- also test an empty response', { thread_ts: '123.1', ts: '123.2' }), event_id: 'Ev2' });
  await f.bridge.tick();
  assert.equal(lookups, 1, 'a bound thread must not resolve a renamed channel again');
  assert.equal(prepares, 2);
  assert.equal(f.store.getTask(accepted.taskId).channelName, 'billing-service');
});

test('channel mode rejects repo= overrides and does not start unrequested repository work', async t => {
  const f = fixture(t); channelMode(f);
  await f.bridge.receive(event('<@UBOT> run repo=other -- change another repo'));
  assert.equal(f.store.listJobs().length, 0);
  assert.match(f.store.listOutbox()[0].text, /Remove repo=/);
});

test('lookup failure blocks before coding; retry preserves a saved binding after a clone failure', async t => {
  let f, resolves = 0, prepares = 0;
  f = fixture(t, { repositoryRouter: {
    async resolve() { resolves++; return { channelName: 'billing-service', repository: channelRepository(f.folder) }; },
    async prepare(task) { if (++prepares === 1) throw new Error('Clone temporarily unavailable'); return task.repository; }
  } }); channelMode(f);
  const accepted = await f.bridge.receive(event('<@UBOT> run -- fix bug'));
  await f.bridge.tick();
  assert.equal(f.calls.length, 0);
  assert.equal(f.store.getTask(accepted.taskId).status, 'failed');
  assert.equal(f.store.getTask(accepted.taskId).repository.githubId, 123);
  await f.bridge.receive({ ...event('<@UBOT> retry', { thread_ts: '123.1', ts: '123.2' }), event_id: 'Ev2' });
  await f.bridge.tick();
  assert.equal(resolves, 1);
  assert.equal(f.store.getTask(accepted.taskId).status, 'succeeded');
  const broken = fixture(t, { repositoryRouter: { async resolve() { throw new Error('No unique match'); }, async prepare() { assert.fail('No clone before resolution'); } } }); channelMode(broken);
  await broken.bridge.receive(event('<@UBOT> run -- fix bug')); await broken.bridge.tick();
  assert.equal(broken.calls.length, 0); assert.equal(broken.publications(), 0);
});

test('cancellation during channel lookup prevents clone and model calls', async t => {
  let f, notify;
  const started = new Promise(resolve => { notify = resolve; });
  f = fixture(t, { repositoryRouter: {
    async resolve(task, signal) {
      notify();
      await new Promise(resolve => signal.addEventListener('abort', resolve, { once: true }));
      return { channelName: 'billing-service', repository: channelRepository(f.folder) };
    },
    async prepare() { assert.fail('Canceled task must not clone'); }
  } }); channelMode(f);
  await f.bridge.receive(event('<@UBOT> run -- fix bug'));
  const running = f.bridge.tick(); await started;
  await f.bridge.receive({ ...event('<@UBOT> cancel', { thread_ts: '123.1', ts: '123.2' }), event_id: 'Ev2' });
  await running;
  assert.equal(f.store.listTasks()[0].status, 'canceled');
  assert.equal(f.store.listTasks()[0].repository, null);
  assert.equal(f.calls.length, 0);
});

test('a read-only phase that changes files or moves HEAD fails the job', async t => {
  for (const change of [s => { s.status = '?? stray.txt\0'; }, s => { s.head = 'moved\n'; }]) {
    let f;
    f = fixture(t, { run: async request => { if (request.phase === 'precheck') change(f.state); return { text: pre('advanced') }; } });
    const accepted = await f.bridge.receive(event());
    await f.bridge.tick();
    assert.equal(f.store.getTask(accepted.taskId).status, 'failed');
    assert.equal(f.calls.length, 1);
    assert.equal(f.publications(), 0);
    await f.bridge.flushOutbox();
    assert.ok(f.posts.some(p => /Read-only precheck phase modified the worktree/.test(p.text)));
  }
});

test('run rejects a runtime that is not configured or available, and help lists the available ones', async t => {
  const f = fixture(t);
  f.config.availableRuntimes = ['codex'];
  assert.equal((await f.bridge.receive(event('<@UBOT> run repo=app runtime=claude -- fix'))).accepted, true);
  assert.equal(f.store.listJobs().length, 0);
  await f.bridge.flushOutbox();
  assert.ok(f.posts.some(p => /Runtime claude is not configured: add models\.claude and allowedModels\.claude/.test(p.text)));
  await f.bridge.receive({ ...event('<@UBOT> help'), event_id: 'Ev2', event: { ...event('<@UBOT> help').event, ts: '123.5' } });
  await f.bridge.flushOutbox();
  assert.ok(f.posts.some(p => /• `runtime=codex` \(default `codex`; new tasks only\)/.test(shown(p))));
});

test('followup and retry also reject a task runtime that is no longer available', async t => {
  const f = fixture(t);
  const accepted = await f.bridge.receive(event());
  f.config.availableRuntimes = ['claude'];
  await f.bridge.receive({ ...event('<@UBOT> followup -- more', { thread_ts: '123.1', ts: '123.2' }), event_id: 'Ev2' });
  await f.bridge.receive({ ...event('<@UBOT> retry', { thread_ts: '123.1', ts: '123.3' }), event_id: 'Ev3' });
  assert.equal(f.store.jobsForTask(accepted.taskId).length, 1);
  await f.bridge.flushOutbox();
  assert.equal(f.posts.filter(p => /Runtime codex CLI is unavailable on this host/.test(p.text)).length, 2);
});

test('a read-only phase that rewrites a pre-existing untracked file fails the job', async t => {
  let f;
  f = fixture(t, { run: async request => { if (request.phase === 'precheck') fs.writeFileSync(path.join(f.folder, 'notes.txt'), 'after'); return { text: pre('advanced') }; } });
  f.state.untracked = 'notes.txt\0'; fs.writeFileSync(path.join(f.folder, 'notes.txt'), 'before');
  const accepted = await f.bridge.receive(event());
  await f.bridge.tick();
  assert.equal(f.store.getTask(accepted.taskId).status, 'failed');
  assert.equal(f.calls.length, 1);
  await f.bridge.flushOutbox();
  assert.ok(f.posts.some(p => /Read-only precheck phase modified the worktree/.test(p.text)));
});

test('readonlySnapshot works on a real repo with nested repos and dangling symlinks, and detects content changes', async t => {
  const { command } = await import('../src/git.js');
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'fix-code-snap-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const git = args => command('git', args, { cwd: root });
  const run = (cwd, ...args) => execFileSync('git', args, { cwd, stdio: 'ignore', env: { ...process.env, GIT_AUTHOR_NAME: 'a', GIT_AUTHOR_EMAIL: 'a@b.c', GIT_COMMITTER_NAME: 'a', GIT_COMMITTER_EMAIL: 'a@b.c' } });
  run(root, 'init', '-q'); fs.writeFileSync(path.join(root, 'tracked.txt'), 'x'); run(root, 'add', '.'); run(root, 'commit', '-q', '-m', 'init');
  fs.mkdirSync(path.join(root, 'nested')); run(path.join(root, 'nested'), 'init', '-q');
  fs.writeFileSync(path.join(root, 'nested', 'f.txt'), 'n'); run(path.join(root, 'nested'), 'add', '.'); run(path.join(root, 'nested'), 'commit', '-q', '-m', 'n');
  fs.symlinkSync('/definitely/missing/target', path.join(root, 'dangling'));
  fs.writeFileSync(path.join(root, 'new file\nwith newline.txt'), 'one');
  fs.writeFileSync(path.join(root, 'plain.txt'), 'one');
  const first = await readonlySnapshot(git, root);
  assert.equal(await readonlySnapshot(git, root), first);
  assert.match(first, /dangling\0link:\/definitely\/missing\/target/);
  assert.match(first, /nested\/\0dir/);
  fs.writeFileSync(path.join(root, 'plain.txt'), 'two');
  assert.notEqual(await readonlySnapshot(git, root), first);
});

test('channel mode: a plain top-level mention starts a run task with default models', async t => {
  const f = fixture(t); channelMode(f);
  const accepted = await f.bridge.receive(event('<@UBOT> can you fix this small error: blabla'));
  assert.equal(accepted.accepted, true);
  const task = f.store.getTask(accepted.taskId);
  assert.equal(task.initialRequest, 'can you fix this small error: blabla');
  assert.deepEqual(task.models, { precheck: 'cheap', architect: 'strong', implementer: 'cheap', reviewer: 'strong' });
  assert.equal(f.store.listJobs().length, 1);
  assert.equal(f.store.jobsForTask(accepted.taskId)[0].request, 'can you fix this small error: blabla');
});

test('channel mode: a plain mention in a task thread queues a followup on the same task', async t => {
  const f = fixture(t); channelMode(f);
  const started = await f.bridge.receive(event('<@UBOT> can you fix this small error: blabla'));
  const followup = await f.bridge.receive({ ...event('<@UBOT> also add a test', { thread_ts: '123.1', ts: '123.2' }), event_id: 'Ev2' });
  assert.equal(followup.accepted, true);
  assert.equal(followup.taskId, started.taskId);
  const jobs = f.store.jobsForTask(started.taskId);
  assert.equal(jobs.length, 2);
  assert.equal(jobs[1].request, 'also add a test');
  assert.equal(f.store.listTasks().length, 1);
});

test('alias mode: a plain top-level mention replies with the alias-mode hint and creates no task', async t => {
  const f = fixture(t);
  const accepted = await f.bridge.receive(event('<@UBOT> can you fix this small error: blabla'));
  assert.equal(accepted.accepted, true);
  assert.equal(f.store.listJobs().length, 0);
  assert.equal(f.store.listTasks().length, 0);
  assert.match(f.store.listOutbox()[0].text, /In alias mode, start a task with repo=<alias>/);
});

test('top-level implicit options start a task with the mode and models applied', async t => {
  const f = fixture(t, { run: modeRun(pre('advanced')) }); channelMode(f);
  const accepted = await f.bridge.receive(event('<@UBOT> mode=simple implementer_model=strong | rename a flag'));
  assert.equal(accepted.accepted, true);
  const task = f.store.getTask(accepted.taskId);
  assert.equal(task.initialRequest, 'rename a flag');
  assert.equal(task.models.implementer, 'strong');
  assert.equal(f.store.listJobs()[0].requestedMode, 'simple');
  assert.equal((await f.bridge.receive({ ...event('<@UBOT> repo=app | rename a flag', { ts: '124.1' }), event_id: 'Ev2' })).accepted, true);
  await f.bridge.flushOutbox();
  assert.ok(f.posts.some(p => /Repository context comes from this channel name/.test(p.text)));
});

test('in-thread implicit options queue a followup with the mode applied', async t => {
  const f = fixture(t, { run: modeRun(pre('advanced')) }); channelMode(f);
  const started = await f.bridge.receive(event('<@UBOT> can you fix this small error: blabla'));
  const followup = await f.bridge.receive({ ...event('<@UBOT> mode=simple | also add a test', { thread_ts: '123.1', ts: '123.2' }), event_id: 'Ev2' });
  assert.equal(followup.accepted, true);
  assert.equal(followup.taskId, started.taskId);
  const jobs = f.store.jobsForTask(started.taskId);
  assert.equal(jobs.length, 2);
  assert.equal(jobs[1].request, 'also add a test');
  assert.equal(jobs[1].requestedMode, 'simple');
});

test('in-thread implicit repo= and runtime= are rejected with the followup errors', async t => {
  const f = fixture(t); channelMode(f);
  const started = await f.bridge.receive(event('<@UBOT> can you fix this small error: blabla'));
  await f.bridge.receive({ ...event('<@UBOT> repo=app | also add a test', { thread_ts: '123.1', ts: '123.2' }), event_id: 'Ev2' });
  await f.bridge.receive({ ...event('<@UBOT> runtime=claude | also add a test', { thread_ts: '123.1', ts: '123.3' }), event_id: 'Ev3' });
  assert.equal(f.store.jobsForTask(started.taskId).length, 1);
  await f.bridge.flushOutbox();
  assert.ok(f.posts.some(p => /^followup does not accept repo$/.test(p.text)));
  assert.ok(f.posts.some(p => /^followup does not accept runtime$/.test(p.text)));
});

test('alias mode: implicit repo= starts a task on that alias', async t => {
  const f = fixture(t);
  const accepted = await f.bridge.receive(event('<@UBOT> repo=app mode=simple | fix the typo'));
  assert.equal(accepted.accepted, true);
  const task = f.store.getTask(accepted.taskId);
  assert.equal(task.repoAlias, 'app');
  assert.equal(task.initialRequest, 'fix the typo');
  assert.equal(f.store.listJobs()[0].requestedMode, 'simple');
});

const linkRun = implementer => async request => ({ text: request.phase === 'precheck' ? pre('advanced') : request.phase === 'reviewer' ? '{"verdict":"pass","summary":"Verified","findings":[]}' : request.phase === 'implementer' && implementer ? implementer : `${request.phase} evidence` });

test('final PR result links "PR #1" in mrkdwn and keeps a plain-text fallback; model output is not posted', async t => {
  const f = fixture(t, { run: linkRun('*bold* <!channel> long implementer report') });
  await f.bridge.receive(event()); await f.bridge.tick(); await f.bridge.flushOutbox();
  assert.equal(f.posts.length, 3);
  const final = f.posts[2];
  assert.equal(final.mrkdwn, false);
  assert.equal(final.text, `Task ${f.store.listTasks()[0].id}: draft PR https://github.com/example/app/pull/1`);
  assert.deepEqual(final.blocks[0].text, { type: 'mrkdwn', text: ':white_check_mark: *<https://github.com/example/app/pull/1|PR #1>* opened as draft\nBranch: `fix-code/task`\nMode: `advanced`\nReview: passed\nLogic files: 2 predicted, 2 changed' });
  assert.ok(final.blocks.slice(1).every(block => block.text.type === 'plain_text' && block.text.emoji === false));
  assert.ok(f.posts.every(post => !shown(post).includes('long implementer report')));
});

test('plain sections stay plain_text in chunks of at most 3000 characters; mrkdwn sections are bridge-escaped', async t => {
  const f = fixture(t);
  const body = '*not bold* <!channel> '.repeat(400);
  f.store.saveOutbox({ id: 'formatted', status: 'pending', channel: 'C123', threadTs: '123.1', text: 'fallback <!here>', sections: [{ mrkdwn: '*Head*' }, { plain: body }], attempts: 0, nextAttemptAt: 0, created: Date.now() });
  await f.bridge.flushOutbox();
  const [post] = f.posts;
  assert.equal(post.text, 'fallback &lt;!here&gt;');
  assert.deepEqual(post.blocks[0].text, { type: 'mrkdwn', text: '*Head*' });
  const plainBlocks = post.blocks.slice(1);
  assert.ok(plainBlocks.length >= 3);
  assert.ok(plainBlocks.every(block => block.text.type === 'plain_text' && block.text.text.length <= 3000));
  assert.equal(plainBlocks.map(block => block.text.text).join(''), body);
});

test('status links only GitHub pull request URLs and escapes everything else', async t => {
  const f = fixture(t);
  await f.bridge.receive(event()); await f.bridge.tick();
  const task = f.store.listTasks()[0];
  const status = async (prUrl, n) => {
    f.store.saveTask({ ...task, prUrl, branch: 'fix-code/<x>' });
    await f.bridge.receive({ ...event('<@UBOT> status', { thread_ts: '123.1', ts: `123.${n}` }), event_id: `Ev${n}` });
    return shown(f.store.listOutbox().at(-1));
  };
  assert.equal(await status('https://github.com/example/app/pull/7', 2), ':white_check_mark: *Status:* `succeeded`\nStage: `publishing`\nBranch: `fix-code/&lt;x&gt;`\nPR: <https://github.com/example/app/pull/7|PR #7>');
  for (const [i, link] of ['https://gitlab.com/example/app/pull/1', 'https://github.com/example/app/pull/1/files', 'https://github.com/a/b/pull/1|evil>'].entries()) {
    const text = await status(link, i + 3);
    assert.ok(!text.includes('<https'), link);
  }
});

const modelOf = (f, phase) => f.calls.find(c => c.phase === phase).model;
const usageModels = f => f.store.listJobs()[0].usage.map(u => [u.phase, u.model]);

test('a medium job runs its implementer (coordinator) phase on the architect model', async t => {
  const f = fixture(t, { run: modeRun(pre('medium')) });
  await f.bridge.receive(event()); await f.bridge.tick();
  assert.equal(modelOf(f, 'precheck'), 'cheap');
  assert.equal(modelOf(f, 'implementer'), 'strong');
  assert.match(f.calls.find(c => c.phase === 'implementer').prompt, /This phase runs on strong\./);
  assert.deepEqual(usageModels(f).find(([phase]) => phase === 'implementer'), ['implementer', 'strong']);
});

test('an advanced job runs its implementer phase on the architect model, including repairs', async t => {
  let reviews = 0;
  const f = fixture(t, { run: async request => ({ text: request.phase === 'precheck' ? pre('advanced') : request.phase === 'reviewer' ? JSON.stringify({ verdict: ++reviews === 1 ? 'changes_requested' : 'pass', summary: 'r', findings: reviews === 1 ? ['x'] : [] }) : 'evidence' }) });
  await f.bridge.receive(event()); await f.bridge.tick();
  assert.deepEqual(f.calls.filter(c => c.phase === 'implementer').map(c => c.model), ['strong', 'strong']);
  assert.deepEqual(usageModels(f).filter(([phase]) => phase === 'implementer'), [['implementer', 'strong'], ['implementer', 'strong']]);
});

test('a simple job keeps its implementer phase on the implementer model', async t => {
  const f = fixture(t, { run: modeRun(pre('simple')) });
  await f.bridge.receive(event()); await f.bridge.tick();
  assert.equal(modelOf(f, 'implementer'), 'cheap');
  assert.match(f.calls.find(c => c.phase === 'implementer').prompt, /This phase runs on cheap\./);
  assert.deepEqual(usageModels(f), [['precheck', 'cheap'], ['implementer', 'cheap']]);
});

test('escalation from simple to medium switches later implementer phases to the architect model', async t => {
  let reviews = 0;
  const f = fixture(t, { run: async request => ({ text: request.phase === 'precheck' ? pre('simple') : request.phase === 'reviewer' ? JSON.stringify({ verdict: ++reviews === 1 ? 'changes_requested' : 'pass', summary: 'r', findings: reviews === 1 ? ['x'] : [] }) : 'done\nSCOPE_EXCEEDED: auth' }) });
  await f.bridge.receive(event()); await f.bridge.tick();
  assert.deepEqual(f.calls.filter(c => c.phase === 'implementer').map(c => c.model), ['cheap', 'strong']);
});

test('help shows coordinator_model and says architect_model still works', async t => {
  const f = fixture(t);
  await f.bridge.receive(event('<@UBOT> help'));
  await f.bridge.flushOutbox();
  const text = f.posts.map(shown).join('\n');
  assert.match(text, /coordinator_model=…/);
  assert.match(text, /architect_model=…[^\n]*still works/);
});
