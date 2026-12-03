import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register, Timer } from 'claude-code'

import type { Run, SessionWork, Snapshot, Step, View, WorkStep } from '../types'

const PANE = 'groundwork-progress'
const TITLE = 'Groundwork progress'
const EVERY_MS = 5000
const view = atom({ plugin: 'groundwork-progress', key: 'view' } as const, { snap: null, error: null, at: 0 } as View, {
  shape: 'view-1',
})
// This session's own work: one entry per prompt the person sent, with the steps Claude tracked for it.
const work = atom({ plugin: 'groundwork-progress', key: 'work' } as const,
                  { sessionId: '', mentioned: [], tasks: [] } as SessionWork, { shape: 'work-1' })
const TASK_KEY_RE = /\b[A-Z][A-Z0-9]+-\d+\b/g
const MAX_TASKS = 20

// The Groundwork tasks and runs that belong to this session: recorded by it, or named in one of its prompts.
function linked(snap: Snapshot | null, w: SessionWork): Snapshot | null {
  if (!snap || snap.error) return snap
  const keys = new Set(snap.tasks.filter(t => (w.sessionId && t.session_id === w.sessionId) || w.mentioned.includes(t.key))
    .map(t => t.key))
  return { ...snap, tasks: snap.tasks.filter(t => keys.has(t.key)), runs: snap.runs.filter(r => keys.has(r.task_key)) }
}

// The task Claude is working on: the newest prompt with an in-progress step, else the newest prompt with steps.
function currentTask(w: SessionWork): SessionWork['tasks'][number] | undefined {
  const withSteps = w.tasks.filter(t => t.steps.length)
  return [...withSteps].reverse().find(t => t.steps.some(s => s.status === 'in_progress')) ?? withSteps[withSteps.length - 1]
}

function workCounts(w: SessionWork): { done: number; total: number; current?: WorkStep } {
  const steps = currentTask(w)?.steps ?? []
  return { done: steps.filter(s => s.status === 'completed').length, total: steps.length,
           current: steps.find(s => s.status === 'in_progress') }
}

// Runs an explicitly configured progress script (GROUNDWORK_PROGRESS_SCRIPT), else the installed one. It never runs
// a script from the open repository, and `-I` keeps the repository off Python's import path.
const LAUNCHER = [
  'import os, runpy, sys',
  'if os.environ.get("GROUNDWORK_PROGRESS_CONFIG_DIR"): os.environ["CLAUDE_CONFIG_DIR"] = os.path.expanduser(os.environ["GROUNDWORK_PROGRESS_CONFIG_DIR"])',
  'cands = [os.path.expanduser(os.environ.get("GROUNDWORK_PROGRESS_SCRIPT") or ""),',
  '         os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "hooks", "groundwork_progress.py")]',
  'p = next((c for c in cands if os.path.isabs(c) and os.path.isfile(c)), None)',
  'if not p: print("{\\"error\\": \\"groundwork_progress.py not found: install Groundwork or set GROUNDWORK_PROGRESS_SCRIPT\\", \\"tasks\\": [], \\"runs\\": []}"); sys.exit(0)',
  'sys.argv = [p, "show", "--json", "--light"]',
  'runpy.run_path(p, run_name="__main__")',
].join('\n')

const STATE_ICON: Record<string, string> = {
  COMPLETED: '✓', RUNNING: '▶', VALIDATING: '▶', REVIEWING: '▶', READY: '○', PENDING: '·',
  AWAITING_APPROVAL: '?', FAILED: '!', BLOCKED: '!', INTERRUPTED: '!', CANCELLED: '-', TODO: '○',
}
const STATE_COLOR: Record<string, string> = {
  COMPLETED: 'success', RUNNING: 'warning', VALIDATING: 'warning', REVIEWING: 'warning', READY: 'suggestion',
  AWAITING_APPROVAL: 'permission', FAILED: 'error', BLOCKED: 'error', INTERRUPTED: 'error',
}

const STATE_LABEL: Record<string, string> = {
  COMPLETED: 'done', RUNNING: 'running', VALIDATING: 'validating', REVIEWING: 'in review', READY: 'ready',
  PENDING: 'waiting on prerequisites', AWAITING_APPROVAL: 'needs your approval', FAILED: 'failed', BLOCKED: 'blocked',
  INTERRUPTED: 'interrupted', CANCELLED: 'cancelled', TODO: 'not started',
}

function ago(ts?: number | null): string {
  if (!ts) return 'never'
  const s = Math.max(0, Date.now() / 1000 - ts)
  return s < 60 ? `${Math.round(s)}s ago` : s < 3600 ? `${Math.round(s / 60)}m ago` : s < 86400 ? `${Math.round(s / 3600)}h ago` : `${Math.round(s / 86400)}d ago`
}

function bar(done: number, total: number, width: number): string {
  const n = total ? Math.max(0, Math.min(width, Math.round((done / total) * width))) : 0
  return '█'.repeat(n) + '░'.repeat(width - n)
}

function clip(text: string, width: number): string {
  return text.length > width ? text.slice(0, Math.max(1, width - 1)) + '…' : text
}

function summary(snap: Snapshot | null, w?: SessionWork): string {
  const c = w ? workCounts(w) : { done: 0, total: 0 }
  if (c.total) {
    const head = `${c.done}/${c.total}${c.current ? ` · now ${c.current.title}` : ''}`
    return snap && !snap.error && (snap.runs.length || snap.tasks.length) ? `${head} · ${groundworkSummary(snap)}` : head
  }
  return groundworkSummary(snap)
}

function groundworkSummary(snap: Snapshot | null): string {
  if (!snap) return 'Groundwork: loading progress'
  if (snap.error) return `Groundwork: ${snap.error}`
  const run = snap.runs[0]
  if (!run) return snap.tasks.length ? `Groundwork: ${snap.tasks[0]!.key} tasks ${snap.tasks[0]!.tasks_done}/${snap.tasks[0]!.tasks_total}` : 'Groundwork: no open task'
  const parts = [`${run.task_key} ${run.percent}% ${run.done}/${run.total}`]
  if (run.now.length) parts.push(`now ${run.now.map(s => s.id).join(', ')}`)
  if (run.waiting_for_you.length) parts.push(`needs your approval: ${run.waiting_for_you.map(s => s.id).join(', ')}`)
  if (run.next.length) parts.push(`next ${run.next.slice(0, 3).map(s => s.id).join(', ')}${run.next.length > 3 ? ` +${run.next.length - 3}` : ''}`)
  return 'Groundwork: ' + parts.join(' · ')
}

function report(snap: Snapshot | null, w?: SessionWork): string {
  const mine = w ? sessionReport(w) : ''
  const run = snap?.runs[0]
  if (!snap || snap.error || !run) return [mine, summary(snap, w)].filter(Boolean).join('\n\n')
  const list = (label: string, steps: Step[]) =>
    steps.length ? [`${label}:`, ...steps.map(s => `  - ${s.id}: ${s.title} (${STATE_LABEL[s.state] ?? s.state})`)] : []
  return [
    `${run.title || run.workflow || run.run_id}: ${run.percent}% (${run.done}/${run.total} steps)`,
    ...list('Now', run.now), ...list('Needs your approval', run.waiting_for_you), ...list('Problems', run.problems),
    ...list('Next', run.next), ...list('Waiting on you after prerequisites', run.decisions_ahead),
    ...(run.outline ?? []).map(sec => `${sec.key === '·' ? '' : sec.key + ' '}${sec.name}: ${sec.done}/${sec.total}`),
  ].join('\n') + (mine ? '\n\n' + mine : '')
}

function sessionReport(w: SessionWork): string {
  const mark: Record<string, string> = { completed: '[x]', in_progress: '[>]', pending: '[ ]' }
  return w.tasks.filter(t => t.steps.length).map(t =>
    [`${t.prompt} (${t.steps.filter(s => s.status === 'completed').length}/${t.steps.length})`,
     ...t.steps.map(s => `  ${mark[s.status] ?? '[ ]'} ${s.title}`)].join('\n')).join('\n')
}

async function refresh($: EngineInterface): Promise<void> {
  try {
    const cwd = await $.session.cwd()
    const out = await $.process.run(['python3', '-I', '-c', LAUNCHER], { cwd, timeoutMs: 20000 })
    const snap = JSON.parse(out.stdout || '{}') as Snapshot
    await update($, view, () => ({ snap, error: out.exitCode && !snap.error ? out.stderr.slice(0, 200) : null,
                                    at: Date.now() }))
    $.ui.status(summary(linked(snap, await read($, work)), await read($, work)))
  } catch (err) {
    await update($, view, v => ({ ...v, error: String(err).slice(0, 200), at: Date.now() }))
    $.ui.status(`Groundwork: ${String(err).slice(0, 120)}`)
  }
}

// What the pane has already opened for (a session task, a Groundwork task or run), so it pops up once per new piece
// of work and stays closed when the person closes it.
const shown = new Set<string>()

async function openForNewWork($: EngineInterface): Promise<void> {
  const w = await read($, work)
  const snap = linked((await read($, view)).snap, w)
  const keys = [...w.tasks.filter(t => t.steps.length).map(t => `session:${t.at}`),
                ...(snap && !snap.error ? [...snap.runs.map(r => r.run_id), ...snap.tasks.map(t => t.key)] : [])]
  const fresh = keys.filter(k => !shown.has(k))
  if (!fresh.length) return
  fresh.forEach(k => shown.add(k))
  if (!(await $.ui.panes()).some(p => p.id === PANE)) await $.ui.open({ id: PANE, title: TITLE })
}

function current(w: SessionWork): SessionWork {
  return w.tasks.length ? w : { ...w, tasks: [{ prompt: 'This session', at: Date.now(), steps: [] }] }
}

function withSteps(w: SessionWork, f: (steps: WorkStep[]) => WorkStep[], all = false): SessionWork {
  const c = current(w)
  const last = c.tasks.length - 1
  return { ...c, tasks: c.tasks.map((t, i) => (all || i === last ? { ...t, steps: f(t.steps) } : t)) }
}

export const register: Register = on => {
  let timer: Timer | undefined

  on('session.start', async ($, e, next) => {
    await $.command.register({ name: 'progress', description: 'Show the progress of this session and its Groundwork tasks' })
    const id = await $.session.id()
    await update($, work, w => (w.sessionId === id ? w : { sessionId: id, mentioned: [], tasks: [] }))
    await refresh($)
    await openForNewWork($)
    timer?.cancel()
    timer = $.clock.every(EVERY_MS, () => void refresh($).then(() => openForNewWork($)))
    return next(e)
  })

  on('prompt.submit', async ($, e, next) => {
    const origin = (e as { origin?: { kind?: string } }).origin?.kind
    if (!e.command && !e.isMeta && origin !== 'plugin' && !e.text.trimStart().startsWith('/')) {
      const text = e.text.trim().replace(/\s+/g, ' ')
      await update($, work, w => ({
        ...w,
        mentioned: [...new Set([...w.mentioned, ...(text.match(TASK_KEY_RE) ?? [])])],
        tasks: [...w.tasks, { prompt: text.length > 90 ? text.slice(0, 89) + '…' : text, at: Date.now(), steps: [] }]
          .slice(-MAX_TASKS),
      }))
    }
    const result = await next(e)
    await refresh($)
    await openForNewWork($)
    return result
  })

  on('tool.call', async ($, e, next) => {
    const r = await next(e)
    try {
      if ((e as { agentId?: string }).agentId || 'deny' in r && r.deny || r.isError) return r
      const input = e as unknown as Record<string, any>
      const out = (r.result ?? {}) as Record<string, any>
      if (e.tool === 'TaskCreate' && out.task?.id) {
        await update($, work, w => withSteps(w, s => [...s, { id: String(out.task.id), title: String(input.subject), status: 'pending' }]))
      } else if (e.tool === 'TaskUpdate' && input.taskId) {
        await update($, work, w => withSteps(w, s => s.flatMap(st => st.id !== String(input.taskId) ? [st]
          : input.status === 'deleted' ? [] : [{ ...st, title: input.subject ?? st.title, status: input.status ?? st.status }]), true))
      } else if (e.tool === 'TodoWrite' && Array.isArray(input.todos)) {
        await update($, work, w => withSteps(w, () => input.todos.map((t: any) => ({ title: String(t.content), status: String(t.status) }))))
      } else {
        return r
      }
      await openForNewWork($)
    } catch {
      // the pane never changes what a tool returns
    }
    return r
  })

  on('command.run', { command: 'progress' }, async $ => {
    await refresh($)
    const opened = await $.ui.open({ id: PANE, title: TITLE })
    if (opened.isPlaced) return { text: 'Groundwork progress pane opened.' }
    const v = await read($, view)
    const w = await read($, work)
    return { text: `${report(linked(v.snap, w), w)}\n\n(The pane is not shown here: ${opened.reason})` }
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text } = $.ui.resolve(e)
    const v = await read($, view)
    const cols = Math.max(24, (e.viewport?.columns ?? 48) - 2)
    const w = await read($, work)
    const all = v.snap
    if (!all && !w.tasks.length) return <Text dimColor>Loading progress…</Text>
    const snap: Snapshot = linked(all, w) ?? { tasks: [], runs: [] }

    const lines: any[] = []
    const step = (s: Step, extra = '') =>
      lines.push(
        <Text color={STATE_COLOR[s.state]} dimColor={s.state === 'PENDING'}>
          {clip(`${STATE_ICON[s.state] ?? '·'} ${s.title}${extra}`, cols)}
        </Text>,
      )
    const heading = (text: string, color?: string) =>
      lines.push(<Text bold color={color} dimColor={!color}>{text}</Text>)

    const STEP_ICON: Record<string, string> = { completed: '✓', in_progress: '▶', pending: '○' }
    const STEP_COLOR: Record<string, string> = { completed: 'success', in_progress: 'warning' }
    const cur = currentTask(w)
    heading('NOW · THIS SESSION')
    if (cur) {
      const c = workCounts(w)
      lines.push(<Text bold>{clip(cur.prompt, cols)}</Text>)
      lines.push(
        <Text>
          <Text color="success" bold>{`${c.total ? Math.round((c.done / c.total) * 100) : 0}% `}</Text>
          <Text color="success">{bar(c.done, c.total, Math.max(8, cols - 16))}</Text>
          <Text dimColor>{` ${c.done}/${c.total}`}</Text>
        </Text>,
      )
      cur.steps.forEach(st => lines.push(
        <Text color={STEP_COLOR[st.status]} bold={st.status === 'in_progress'} dimColor={st.status === 'pending'}>
          {clip(`${st.status === 'in_progress' ? '▶' : ' '} ${STEP_ICON[st.status] ?? '○'} ${st.title}`, cols)}
        </Text>,
      ))
      const earlier = w.tasks.filter(t => t.steps.length && t !== cur).reverse()
      if (earlier.length) {
        lines.push(<Text> </Text>)
        heading('EARLIER IN THIS SESSION')
        for (const t of earlier) {
          const d = t.steps.filter(s => s.status === 'completed').length
          const tail = ` ${d}/${t.steps.length}`
          lines.push(<Text color={d === t.steps.length ? 'success' : undefined}>{clip(t.prompt, cols - tail.length) + tail}</Text>)
        }
      }
    } else {
      lines.push(<Text dimColor>Nothing tracked in this session yet. Give a task and its steps appear here.</Text>)
    }
    lines.push(<Text> </Text>)
    if (all?.error) lines.push(<Text color="error">{clip(all.error, cols)}</Text>)
    const run: Run | undefined = snap.runs[0]
    const task = run ? snap.tasks.find(t => t.key === run.task_key) : undefined
    if (run || snap.tasks.length) heading(`GROUNDWORK · ${run?.task_key ?? snap.tasks[0]!.key}`)
    const detail = (s: Step) =>
      [s.role, s.mode, s.agent ? `by ${s.agent}` : '', s.since && s.state !== 'PENDING' ? ago(s.since) : '']
        .filter(Boolean).join(' · ')
    const stepFull = (s: Step) => {
      step(s, `  (${STATE_LABEL[s.state] ?? s.state.toLowerCase()})`)
      const d = detail(s)
      lines.push(<Text dimColor>{clip(`    ${s.id}${d ? ' · ' + d : ''}${s.evidence ? ` · ${s.evidence} evidence` : ''}`, cols)}</Text>)
    }
    if (run) {
      lines.push(<Text bold>{clip(run.title || run.workflow || run.run_id, cols)}</Text>)
      lines.push(
        <Text>
          <Text color="success" bold>{`${run.percent}% `}</Text>
          <Text color="success">{bar(run.done, run.total, Math.max(8, cols - 16))}</Text>
          <Text dimColor>{` ${run.done}/${run.total}`}</Text>
        </Text>,
      )
      const counts = run.steps.reduce((m: Record<string, number>, s) => ((m[s.state] = (m[s.state] ?? 0) + 1), m), {})
      lines.push(<Text dimColor>{clip(Object.entries(counts).map(([k, n]) => `${n} ${STATE_LABEL[k] ?? k.toLowerCase()}`).join(' · '), cols)}</Text>)
      if (task) {
        lines.push(<Text dimColor>{clip(`${task.key} · ${task.phase ?? ''} · tasks.md ${task.tasks_done}/${task.tasks_total} checked`, cols)}</Text>)
      }
      lines.push(<Text dimColor>{clip(`run ${run.run_id} · ${run.state} · updated ${ago(run.updated_at)}`, cols)}</Text>)
      if (run.objective) lines.push(<Text>{clip(`Objective: ${run.objective}`, cols)}</Text>)
      lines.push(<Text> </Text>)
      heading('NOW')
      if (run.now.length) run.now.forEach(stepFull)
      else lines.push(<Text dimColor>No plan step is claimed right now</Text>)
      if (run.waiting_for_you.length) {
        heading('NEEDS YOUR APPROVAL', 'permission')
        run.waiting_for_you.forEach(stepFull)
      }
      if (run.problems.length) {
        heading('PROBLEMS', 'error')
        run.problems.forEach(stepFull)
      }
      heading(`NEXT · ${run.next.length} ready`)
      run.next.forEach(stepFull)
      if (run.decisions_ahead.length) {
        heading('WAITING ON YOU · after prerequisites', 'permission')
        run.decisions_ahead.forEach(s => {
          lines.push(<Text color="permission">{clip(`? ${s.title}`, cols)}</Text>)
          lines.push(<Text dimColor>{clip(`    ${s.id}${s.needs?.length ? ' · after ' + s.needs.join(', ') : ''}`, cols)}</Text>)
        })
      }
      lines.push(<Text> </Text>)
      heading('WORKSTREAMS · items → plan steps → what they wait for')
      const byId = Object.fromEntries(run.steps.map(s => [s.id, s]))
      for (const sec of run.outline ?? []) {
        const label = `${sec.key === '·' ? '' : sec.key + '  '}${sec.name}`
        const tail = ` ${sec.done}/${sec.total} ${bar(sec.done, sec.total, 8)}`
        lines.push(<Text> </Text>)
        lines.push(
          <Text bold color={sec.done === sec.total ? 'success' : undefined}>
            {clip(label, cols - tail.length).padEnd(cols - tail.length)}
            <Text dimColor>{tail}</Text>
          </Text>,
        )
        for (const it of sec.items) {
          const lbl = STATE_LABEL[it.state] ?? it.state.toLowerCase()
          lines.push(
            <Text color={STATE_COLOR[it.state]} dimColor={it.state === 'PENDING' || it.state === 'TODO'}>
              {clip(`${STATE_ICON[it.state] ?? '·'} ${it.num ? it.num + ' ' : ''}${it.title}  (${lbl}${it.in_plan ? '' : ', not a plan step'})`, cols)}
            </Text>,
          )
          if (it.mismatch) lines.push(<Text color="error">{clip('    ! checklist and engine disagree', cols)}</Text>)
          if (it.note) lines.push(<Text color="permission">{clip(`    status: ${it.note}`, cols)}</Text>)
          if (it.state === 'COMPLETED') continue
          for (const id of it.steps) {
            const st = byId[id]
            if (!st) continue
            const d = detail(st)
            lines.push(
              <Text color={STATE_COLOR[st.state]} dimColor={st.state === 'PENDING'}>
                {clip(`    ${STATE_ICON[st.state] ?? '·'} ${st.id}  ${STATE_LABEL[st.state] ?? st.state}${d ? ' · ' + d : ''}`, cols)}
              </Text>,
            )
            for (const b of st.blocked_by ?? []) {
              lines.push(<Text color="warning">{clip(`        ⛓ waits for ${b.id} (${STATE_LABEL[b.state] ?? b.state.toLowerCase()})`, cols)}</Text>)
            }
          }
        }
      }
      if (run.recent?.length) {
        lines.push(<Text> </Text>)
        heading('RECENT STEP CHANGES · this run')
        run.recent.slice(0, 8).forEach(e =>
          lines.push(
            <Text dimColor>{clip(`${ago(e.ts)} · ${e.step} ${e.from} → ${e.to}${e.refused ? ' (refused)' : ''} · ${e.reason ?? ''}`, cols)}</Text>,
          ),
        )
      }
    }
    for (const t of snap.tasks) {
      if (run && t.key === run.task_key && t.findings.length) {
        lines.push(<Text> </Text>)
        heading('RECORDED FOR LATER')
        t.findings.slice(0, 8).forEach(f => lines.push(<Text dimColor>{clip(`· ${f.text}`, cols)}</Text>))
      }
      if (!run) {
        lines.push(<Text> </Text>)
        lines.push(<Text bold>{clip(`${t.key} ${t.title ?? ''}`, cols)}</Text>)
        lines.push(
          <Text dimColor>{`${t.phase ?? ''} · tasks ${t.tasks_done}/${t.tasks_total} ${bar(t.tasks_done, t.tasks_total, 10)}`}</Text>,
        )
        t.blockers.forEach(b => lines.push(<Text color="error">{clip(`! ${b}`, cols)}</Text>))
        break
      }
    }
    const others = (all?.tasks ?? []).filter(t => !snap.tasks.some(x => x.key === t.key))
    if (others.length) {
      lines.push(<Text> </Text>)
      lines.push(<Text dimColor>{clip(`${others.length} other open task(s): ${others.map(t => t.key).join(", ")}`, cols)}</Text>)
    }
    if (v.error) lines.push(<Text color="error">{clip(v.error, cols)}</Text>)

    lines.push(<Text dimColor>{`refreshed ${ago(v.at / 1000)} · every ${EVERY_MS / 1000}s`}</Text>)
    return <Box flexDirection="column">{lines}</Box>
  })
}
