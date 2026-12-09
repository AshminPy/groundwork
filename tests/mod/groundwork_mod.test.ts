// Tests for hooks/groundwork_mod.tsx, run by `claude plugin test tests/mod`: the pane reads `status --json` and keeps
// the last good projection, routing changes a spawn only under the hybrid profile and never a fork, and each turn's
// usage goes to groundwork_telemetry.py once.
import { describe, expect, mock, test, tier } from 'claude-code/testing'
import type { AgentSpawnInput, CommandRunInput, On, SessionStartInput, TurnCompleteInput } from 'claude-code'

tier('user')

const session: SessionStartInput = { surface: 'terminal', isInteractive: true, cwd: '/work/repo' }
const spawn = (over: Partial<AgentSpawnInput>): AgentSpawnInput => ({
  tool_use_id: 't1',
  prompt: 'worker task',
  description: 'worker',
  subagentType: 'Explore',
  provider: { plugin: 'engine', tier: 'core' },
  parentModel: 'opus',
  background: false,
  fork: false,
  model: 'opus',
  ...over,
})
const run = (args: string): CommandRunInput => ({
  command: 'gw-status',
  args,
  origin: { kind: 'composer' },
  presentation: { isFullscreen: false, columns: 80 },
})
const turn = (turnId: string): TurnCompleteInput =>
  ({
    answer: 'ok',
    durationMs: 1500,
    isAborted: false,
    turnId,
    reason: 'answer',
    usage: { input_tokens: 10, output_tokens: 5, cache_read_input_tokens: 100, cache_creation_input_tokens: 1, model: 'claude-opus-5-5' },
  }) as TurnCompleteInput

const PROJECTION = {
  version: 1,
  key: 'COR-1',
  title: 'Deploy',
  status: 'EXECUTING',
  phase: 'implementing',
  steps: [],
  active: [],
  ready: [],
  counts: { total: 0, done: 0, remaining: 0 },
  blockers: [],
  owner_action: 'none',
  next: 'implement',
  evidence: 'verify 0/1',
  updated: '',
}

type World = { calls: string[][]; opened: string[]; failStatus: boolean; root: string; projection: object }

function world(on: On, opts: { profile?: string; decision?: string | null } = {}): World {
  mock.store(on, {})
  const w: World = { calls: [], opened: [], failStatus: false, root: '/work/repo', projection: PROJECTION }
  on('env.get', ($, e) => ({ value: e.name === 'CLAUDE_CONFIG_DIR' ? '/cfg' : e.name === 'HOME' ? '/home/u' : undefined }))
  on('fs.exists', () => ({ value: true }))
  on('fs.read', () => ({ value: '/usr/bin/python3\n' }))
  on('session.start', ($, e) => ({ cwd: e.cwd }))
  on('session.id', () => ({ value: 'S1' }))
  on('session.root', () => ({ value: w.root }))
  on('command.register', ($, e) => ({ value: { command: e.name } }))
  on('ui.panes', () => ({ value: w.opened.map(id => ({ id })) }))
  on('ui.open', ($, e) => {
    w.opened.push(e.id)
    return { value: undefined }
  })
  on('ui.invalidate', () => ({ value: undefined }))
  on('clock.now', () => ({ value: 1_000_000 }))
  on('clock.every', () => ({ value: undefined }))
  on('turn.complete', ($, e) => ({ text: e.answer }))
  on('process.run', ($, e) => {
    const args = e.argv as string[]
    w.calls.push(args)
    const tail = args.slice(2)
    if (tail[0] === 'status') {
      if (w.failStatus) return { value: { exitCode: 1, stdout: '', stderr: 'ledger unreadable' } }
      return { value: { exitCode: 0, stdout: JSON.stringify(w.projection), stderr: '' } }
    }
    if (tail[0] === 'routing' && tail[1] === '--json')
      return { value: { exitCode: 0, stdout: JSON.stringify({ version: 1, profile: opts.profile ?? 'baseline' }), stderr: '' } }
    if (tail[0] === 'routing' && tail[1] === '--agent')
      return { value: { exitCode: 0, stdout: JSON.stringify({ model: opts.decision ?? null }), stderr: '' } }
    return { value: { exitCode: 0, stdout: '{}', stderr: '' } }
  })
  return w
}

describe('groundwork mod', () => {
  test('the pane lists what needs you first, short step titles, and only the current phase open', async ($, on) => {
    const w = world(on)
    const step = (id: string, state: string, title: string) => ({ id, title, state, why: '', repo: '', agent: '' })
    w.projection = {
      ...PROJECTION,
      title: '**Demo** build. Verify: later',
      steps: [
        { id: '1', title: 'Day 1 checks', state: 'REPORTED COMPLETE', steps: [
          step('1.1', 'REPORTED COMPLETE', '`gcloud auth login` (token expired on 2026-12-09). Verify: `gcloud auth list`.'),
        ] },
        { id: '2', title: 'PagerDuty (owner)', state: 'RUNNING', steps: [
          step('2.1', 'VERIFIED', 'Role checked. Done: yes'),
          step('2.2', 'WAITING', '**PagerDuty admin** creates a **read-only** REST API key'),
          step('2.3', 'PENDING', 'Create service `demo` with a policy — then test it'),
        ] },
        { id: '3', title: 'Teams', state: 'PENDING', steps: [step('3.1', 'PENDING', 'Create the channel')] },
      ],
    }
    await $.session.start(session)
    const ui = await $.ui.mount({
      plugin: 'groundwork',
      component: 'Pane',
      requestId: 'groundwork-task',
      surface: 'desktop',
      props: { title: 'Groundwork', isFocused: false, bodyColumns: 80, placement: 'dock', scroll: { offset: 0, bodyRows: 60 }, view: {} },
    })
    const texts = (await ui.findAll({ type: 'Text' })).map(t => t.text)
    expect(texts).toContain('COR-1 · Demo build')
    expect(texts.indexOf('Needs you')).toBeLessThan(texts.indexOf('2.2 PagerDuty admin creates a read-only REST API key'))
    expect(texts).toContain('2.1 Role checked · verified')
    expect(texts).toContain('2.3 Create service demo with a policy')
    expect(texts.filter(t => t.startsWith('1.1'))).toEqual([])
    expect(texts.filter(t => t.startsWith('3.1'))).toEqual([])
    expect((await ui.find({ type: 'Button', key: 'phase-1' }))?.text).toBe('▸ 1. Day 1 checks  1/1')
    expect((await ui.find({ type: 'Button', key: 'phase-2' }))?.text).toBe('▾ 2. PagerDuty (owner)  1/3')
    await ui.press({ key: 'phase-1' })
    const opened = (await ui.findAll({ type: 'Text' })).map(t => t.text)
    expect(opened).toContain('1.1 gcloud auth login')
    await ui.unmount()
  })

  test('asks for the task in the folder the session is in now, not the one it started in', async ($, on) => {
    const w = world(on)
    w.root = '/work/repo'
    await $.session.start({ ...session, cwd: '/home/u/.claude/spares/spare-X' })
    const cwdOf = (c: string[]) => c[c.indexOf('--cwd') + 1]
    const first = w.calls.filter(c => c[2] === 'status').at(-1) ?? []
    expect(cwdOf(first)).toBe('/work/repo')
    w.root = '/work/other'
    await $.command.run(run(''))
    const later = w.calls.filter(c => c[2] === 'status').at(-1) ?? []
    expect(cwdOf(later)).toBe('/work/other')
  })

  test('opens the pane on a bound task and keeps the last good projection', async ($, on) => {
    const w = world(on)
    await $.session.start(session)
    expect(w.opened).toEqual(['groundwork-task'])
    const status = w.calls.find(c => c[2] === 'status') ?? []
    expect(status).toContain('--json')
    expect(status).toContain('--session')
    w.failStatus = true
    const { text } = await $.command.run(run(''))
    expect(text).toContain('COR-1')
  })

  test('baseline profile leaves every spawn alone', async ($, on) => {
    const w = world(on, { profile: 'baseline', decision: 'sonnet' })
    const models: string[] = []
    on('agent.spawn', ($, e) => {
      models.push(String(e.model))
      return { model: String(e.model), agentId: 'a1' }
    })
    await $.session.start(session)
    await $.agent.spawn(spawn({}))
    expect(models).toEqual(['opus'])
    expect(w.calls.some(c => c.includes('--agent'))).toBe(false)
  })

  test('hybrid profile applies the decision, records it, and leaves forks alone', async ($, on) => {
    const w = world(on, { profile: 'hybrid', decision: 'sonnet' })
    const models: string[] = []
    on('agent.spawn', ($, e) => {
      models.push(String(e.model))
      return { model: String(e.model), agentId: 'a1' }
    })
    await $.session.start(session)
    await $.agent.spawn(spawn({}))
    await $.agent.spawn(spawn({ fork: true, subagentType: 'fork' }))
    expect(models).toEqual(['sonnet', 'opus'])
    const record = w.calls.find(c => c.includes('--record')) ?? []
    expect(JSON.parse(record[record.length - 1] ?? '{}')).toMatchObject({ requested: 'opus', decided: 'sonnet', actual: 'sonnet' })
  })

  test('hybrid with no decision keeps the requested model', async ($, on) => {
    world(on, { profile: 'hybrid', decision: null })
    const models: string[] = []
    on('agent.spawn', ($, e) => {
      models.push(String(e.model))
      return { model: String(e.model), agentId: 'a1' }
    })
    await $.session.start(session)
    await $.agent.spawn(spawn({ subagentType: 'groundwork:reviewer' }))
    expect(models).toEqual(['opus'])
  })

  test('each turn hands its usage to the telemetry script', async ($, on) => {
    const w = world(on)
    await $.session.start(session)
    await $.turn.complete(turn('t7'))
    const call = w.calls.find(c => c.includes('turn-usage')) ?? []
    expect(call[1]).toContain('groundwork_telemetry.py')
    expect(JSON.parse(call[call.length - 1] ?? '{}')).toMatchObject({ session: 'S1', turn: 't7', output_tokens: 5 })
  })
})
