import { expect, test } from 'claude-code/testing'

const PANE = {
  plugin: 'groundwork-progress',
  component: 'Pane',
  requestId: 'groundwork-progress',
  props: {
    title: 'Groundwork progress',
    isFocused: false,
    bodyColumns: 48,
    placement: 'dock',
    scroll: { offset: 0, bodyRows: 40 },
    view: {},
  },
} as const

const step = (id: string, title: string, state: string, kind = 'work') =>
  ({ id, title, kind, state, group: id[0]!.toUpperCase(), agent: state === 'RUNNING' ? 'main' : null })

const SNAP = {
  repo: '/r', tasks: [{ key: 'GW-1', title: 'T', tasks_done: 1, tasks_total: 4, blockers: [],
                        findings: [{ text: 'old flaky test' }] }],
  runs: [{
    run_id: 'r1', state: 'RUNNING', task_key: 'GW-1', title: 'Project X', objective: 'Ship X', total: 4, done: 1, percent: 25,
    now: [step('a2', 'Build dispatch', 'RUNNING')], next: [step('b1', 'Harden gateway', 'READY')],
    waiting_for_you: [], decisions_ahead: [step('z1', 'Owner approves budget', 'PENDING', 'approval')], problems: [],
    groups: [{ key: 'A', name: 'Orchestration', total: 2, done: 1, steps: ['a1', 'a2'] },
             { key: 'B', name: 'Security', total: 1, done: 0, steps: ['b1'] }],
    steps: [step('a1', 'Ledger', 'COMPLETED'), step('a2', 'Build dispatch', 'RUNNING'),
            step('b1', 'Harden gateway', 'READY'),
            { ...step('z1', 'Owner approves budget', 'PENDING', 'approval'), blocked_by: [{ id: 'b1', state: 'READY' }] }],
    outline: [
      { key: 'A', name: 'Orchestration', total: 2, done: 1, items: [
        { num: 'A.1', title: 'Ledger', state: 'COMPLETED', checked: true, steps: ['a1'], in_plan: true, mismatch: false },
        { num: 'A.2', title: 'Build dispatch', state: 'RUNNING', checked: true, steps: ['a2'], in_plan: true, mismatch: true },
      ] },
      { key: 'Z', name: 'Acceptance', total: 1, done: 0, items: [
        { num: 'Z.1', title: 'Budget', state: 'PENDING', checked: false, note: 'waiting on owner', steps: ['z1'],
          in_plan: true, mismatch: false },
      ] },
    ],
  }],
}

test('the pane shows progress, now, next and workstreams on every surface', async ($, on) => {
  on('command.register', () => ({ value: { command: 'progress' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('session.cwd', () => ({ value: '/r' }))
  on('session.id', () => ({ value: 's1' }))
  on('process.run', () => ({ value: { exitCode: 0, stdout: JSON.stringify(SNAP), stderr: '',
                                       isStdoutTruncated: false, isStderrTruncated: false } }))
  on('clock.every', () => ({ value: { cancel: () => {} } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('prompt.submit', (_, e) => ({ text: e.text }))

  await $.session.start({ cwd: '/r', surface: 'terminal', isInteractive: true })
  await $.prompt.submit({ text: 'continue GW-1' })

  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...PANE, surface })
    expect((await ui.find({ type: 'Text', text: /25%/ }))).toBeDefined()
    expect((await ui.find({ type: 'Text', text: /by main/ }))).toBeDefined()
    expect((await ui.find({ type: 'Text', text: /Harden gateway/ }))).toBeDefined()
    expect((await ui.find({ type: 'Text', text: /Orchestration/ }))).toBeDefined()
    expect((await ui.find({ type: 'Text', text: /Owner approves budget/ }))).toBeDefined()
    expect((await ui.find({ type: 'Text', text: /old flaky test/ }))).toBeDefined()
    expect((await ui.find({ type: 'Text', text: /A\.2 Build dispatch/ }))).toBeDefined()
    expect((await ui.find({ type: 'Text', text: /checklist and engine disagree/ }))).toBeDefined()
    expect((await ui.find({ type: 'Text', text: /waits for b1 \(ready\)/ }))).toBeDefined()
    expect((await ui.find({ type: 'Text', text: /status: waiting on owner/ }))).toBeDefined()
    await ui.unmount()
  }
})

test('a script error is shown, not hidden', async ($, on) => {
  on('command.register', () => ({ value: { command: 'progress' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('session.cwd', () => ({ value: '/r' }))
  on('session.id', () => ({ value: 's1' }))
  on('process.run', () => ({ value: { exitCode: 0, stdout: '{"error": "not inside a git repository", "tasks": [], "runs": []}',
                                       stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }))
  on('clock.every', () => ({ value: { cancel: () => {} } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('prompt.submit', (_, e) => ({ text: e.text }))
  await $.session.start({ cwd: '/r', surface: 'terminal', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /not inside a git repository/ }))).toBeDefined()
  await ui.unmount()
})

test('every surface gets a status line, and /progress answers in text where no pane is placed', async ($, on) => {
  const statuses: (string | undefined)[] = []
  on('command.register', () => ({ value: { command: 'progress' } }))
  on('ui.open', () => ({ value: { isPlaced: false, reason: 'this surface places no panes' } }))
  on('ui.status', (_, e) => { statuses.push(e.text); return { value: undefined } })
  on('session.cwd', () => ({ value: '/r' }))
  on('session.id', () => ({ value: 's1' }))
  on('process.run', () => ({ value: { exitCode: 0, stdout: JSON.stringify(SNAP), stderr: '',
                                       isStdoutTruncated: false, isStderrTruncated: false } }))
  on('clock.every', () => ({ value: { cancel: () => {} } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('prompt.submit', (_, e) => ({ text: e.text }))
  await $.session.start({ cwd: '/r', surface: 'desktop', isInteractive: true })
  await $.prompt.submit({ text: 'continue GW-1' })
  expect(statuses.some(t => /GW-1 25% 1\/4 · now a2 · next b1/.test(t ?? ''))).toBe(true)
  const out = await $.command.run({ command: 'progress' })
  expect(out.text).toMatch(/Project X: 25% \(1\/4 steps\)/)
  expect(out.text).toMatch(/b1: Harden gateway \(ready\)/)
  expect(out.text).toMatch(/this surface places no panes/)
})

test('the pane pops up once a task appears, and once per new task', async ($, on) => {
  let opens = 0
  let snap: object = { repo: '/r', tasks: [], runs: [] }
  on('command.register', () => ({ value: { command: 'progress' } }))
  on('ui.open', () => { opens += 1; return { value: { isPlaced: true } } })
  on('ui.panes', () => ({ value: [] }))
  on('ui.status', () => ({ value: undefined }))
  on('session.cwd', () => ({ value: '/r' }))
  on('session.id', () => ({ value: 's1' }))
  on('process.run', () => ({ value: { exitCode: 0, stdout: JSON.stringify(snap), stderr: '',
                                       isStdoutTruncated: false, isStderrTruncated: false } }))
  on('clock.every', () => ({ value: { cancel: () => {} } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('prompt.submit', (_, e) => ({ text: e.text }))
  await $.session.start({ cwd: '/r', surface: 'desktop', isInteractive: true })
  expect(opens).toBe(0)
  snap = SNAP
  await $.prompt.submit({ text: 'GW-1: build the thing' })
  expect(opens).toBe(1)
  await $.prompt.submit({ text: 'and the next part' })
  expect(opens).toBe(1)
})

test('the pane tracks this session: one entry per prompt, with the steps Claude creates for it', async ($, on) => {
  let opens = 0
  let next = 1
  const other = { ...SNAP, tasks: [{ ...SNAP.tasks[0], key: 'OPS-9', session_id: 'someone-else' }], runs: [] }
  on('command.register', () => ({ value: { command: 'progress' } }))
  on('ui.open', () => { opens += 1; return { value: { isPlaced: true } } })
  on('ui.panes', () => ({ value: [] }))
  on('ui.status', () => ({ value: undefined }))
  on('session.cwd', () => ({ value: '/r' }))
  on('session.id', () => ({ value: 's1' }))
  on('process.run', () => ({ value: { exitCode: 0, stdout: JSON.stringify(other), stderr: '',
                                       isStdoutTruncated: false, isStderrTruncated: false } }))
  on('clock.every', () => ({ value: { cancel: () => {} } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('prompt.submit', (_, e) => ({ text: e.text }))
  on('tool.call', (_, e) => (e.tool === 'TaskCreate' ? { result: { task: { id: String(next++), subject: 'x' } } }
                                                     : { result: { success: true } }))
  await $.session.start({ cwd: '/r', surface: 'desktop', isInteractive: true })
  await $.prompt.submit({ text: 'Which Claude Code features should we use?' })
  expect(opens).toBe(0)
  await $.tool.call({ tool: 'TaskCreate', subject: 'Review what Groundwork already uses', description: 'd' })
  await $.tool.call({ tool: 'TaskCreate', subject: 'Check current features in docs', description: 'd' })
  expect(opens).toBe(1)
  await $.tool.call({ tool: 'TaskUpdate', taskId: '1', status: 'completed' })
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...PANE, surface })
    expect((await ui.find({ type: 'Text', text: /NOW · THIS SESSION/ }))).toBeDefined()
    expect((await ui.find({ type: 'Text', text: /Which Claude Code features should we use\?/ }))).toBeDefined()
    expect((await ui.find({ type: 'Text', text: /✓ Review what Groundwork already uses/ }))).toBeDefined()
    expect((await ui.find({ type: 'Text', text: /○ Check current features in docs/ }))).toBeDefined()
    await ui.unmount()
  }
  await $.prompt.submit({ text: 'Now draft the rollout plan' })
  await $.tool.call({ tool: 'TaskCreate', subject: 'Draft the plan', description: 'd' })
  expect(opens).toBe(2)
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...PANE, surface })
    expect((await ui.find({ type: 'Text', text: /NOW · THIS SESSION/ }))).toBeDefined()
    expect((await ui.find({ type: 'Text', text: /Now draft the rollout plan/ }))).toBeDefined()
    expect((await ui.find({ type: 'Text', text: /○ Draft the plan/ }))).toBeDefined()
    expect((await ui.find({ type: 'Text', text: /EARLIER IN THIS SESSION/ }))).toBeDefined()
    expect((await ui.find({ type: 'Text', text: /Which Claude Code features should we use\? 1\/2/ }))).toBeDefined()
    expect((await ui.find({ type: 'Text', text: /Review what Groundwork already uses/ }))).toBeUndefined()
    expect((await ui.find({ type: 'Text', text: /1 other open task\(s\): OPS-9/ }))).toBeDefined()
    await ui.unmount()
  }
})
