// Groundwork Mod: a read-only task workflow pane (the projection printed by `groundwork task status --json`), the
// opt-in model routing profile at agent.spawn (decided by `groundwork task routing`), and per-turn usage handed to
// groundwork_telemetry.py. It never writes task records, evaluates completion or calls a model.
import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { PhaseNode, Projection, Snapshot, Step } from '../types'

const PANE = 'groundwork-task'
const REFRESH_MS = 15_000
const STALE_MS = 3 * REFRESH_MS

const snapshot = atom({ plugin: 'groundwork', key: 'status' } as const, {
  data: null,
  lastOk: 0,
  lastTry: 0,
  error: '',
  pinned: '',
} as Snapshot)
// Phases whose fold the person changed from the default (the current phase open, the others folded).
const toggled = atom({ plugin: 'groundwork', key: 'toggled' } as const, [] as string[])

const GLYPH: Record<string, string> = {
  PENDING: '○',
  RUNNING: '●',
  'REPORTED COMPLETE': '✓',
  VERIFIED: '✓',
  FAILED: '✗',
  STALE: '↺',
  BLOCKED: '■',
  WAITING: '◷',
  WAIVED: '−',
  UNKNOWN: '?',
}
const COLOR: Record<string, string> = {
  RUNNING: 'cyan',
  VERIFIED: 'green',
  'REPORTED COMPLETE': 'green',
  FAILED: 'red',
  BLOCKED: 'red',
  STALE: 'yellow',
  WAITING: 'yellow',
}
const DONE = new Set(['REPORTED COMPLETE', 'VERIFIED', 'WAIVED'])
// Steps Claude repairs itself: a failed or stale check, or a step blocked on something other than the owner.
const CLAUDE_FIX = new Set(['BLOCKED', 'FAILED', 'STALE'])
const OUTCOME: Record<string, string> = {
  VERIFIED: 'verified',
  EXCEPTIONS: 'with exceptions (waived by owner)',
  UNGATED: 'acceptance not checked',
  PARTIAL: 'partial',
}

// A step's first clause as plain text: no Markdown marks, nothing from "Verify:", "Done:", a sentence break or a
// long bracket on.
export function shortTitle(title: string): string {
  const plain = title.replace(/\*\*|`/g, '').replace(/\s+/g, ' ').trim()
  const first = plain.split(/\s(?:Verify|Done|Note|Evidence|Expected):|\.\s|\s—\s/)[0] ?? plain
  const cut = first.replace(/\s*\([^)]{20,}(\)|$).*$/, '').trim()
  return cut || first
}

const doneCount = (p: PhaseNode): number => p.steps.filter(st => DONE.has(st.state)).length

let cli: string[] = []
let telemetry: string[] = []
let sessionCwd = ''
let sessionId = ''
let profile = 'baseline'
let timerStarted = false
let refreshing = false

// The task CLI Groundwork installs: <config dir>/hooks/groundwork_tasks.py, run with the pinned interpreter; the
// telemetry script sits beside it.
async function locateCli($: EngineInterface): Promise<string[]> {
  const home = (await $.env.get('HOME')) || ''
  const config = (await $.env.get('CLAUDE_CONFIG_DIR')) || `${home}/.claude`
  const script = `${config}/hooks/groundwork_tasks.py`
  if (!(await $.fs.exists(script))) return []
  let python = 'python3'
  try {
    const pin = (await $.fs.read(`${config}/groundwork/PYTHON`)).split('\n')[0].trim()
    if (pin.startsWith('/')) python = pin
  } catch {
    // No pin: the interpreter on PATH.
  }
  const tele = `${config}/hooks/groundwork_telemetry.py`
  telemetry = (await $.fs.exists(tele)) ? [python, tele] : []
  return [python, script]
}

async function runJson($: EngineInterface, args: string[]): Promise<Record<string, unknown> | null> {
  try {
    const r = await $.process.run(args, { timeoutMs: 10_000 })
    return r.exitCode === 0 ? (JSON.parse(r.stdout) as Record<string, unknown>) : null
  } catch {
    return null
  }
}

// Runs the status command outside rendering; keeps the last good projection when it fails. Never rejects: it is
// also started without being awaited.
async function refresh($: EngineInterface): Promise<void> {
  try {
    await refreshOnce($)
  } catch {
    // The engine went away (session end); nothing to show.
  }
}

// The session's project folder now: a desktop session starts in a temporary folder and is moved into its project.
async function currentCwd($: EngineInterface): Promise<string> {
  try {
    return String((await $.session.root()) || sessionCwd)
  } catch {
    return sessionCwd
  }
}

async function refreshOnce($: EngineInterface): Promise<void> {
  if (refreshing || cli.length === 0) return
  refreshing = true
  let at = 0
  try {
    at = await $.clock.now()
    const prev = await read($, snapshot)
    const cwd = await currentCwd($)
    const where = [...(cwd ? ['--cwd', cwd] : []), ...(!prev.pinned && sessionId ? ['--session', sessionId] : [])]
    const args = [...cli, 'status', ...(prev.pinned ? [prev.pinned] : []), '--json', ...where]
    const r = await $.process.run(args, { timeoutMs: 20_000 })
    if (r.exitCode !== 0) throw new Error((r.stderr || r.stdout || `exit ${r.exitCode}`).trim().slice(0, 200))
    const data = JSON.parse(r.stdout) as Projection
    if (data.version !== 1) throw new Error(`unsupported status version ${data.version}`)
    await update($, snapshot, s => ({ ...s, data, lastOk: at, lastTry: at, error: '' }))
  } catch (err) {
    const error = err instanceof Error ? err.message : String(err)
    await update($, snapshot, s => ({ ...s, lastTry: at, error }))
  } finally {
    refreshing = false
  }
  await $.ui.invalidate('ui.render')
}

async function isOpen($: EngineInterface): Promise<boolean> {
  return (await $.ui.panes()).some(p => p.id === PANE)
}

async function openPane($: EngineInterface): Promise<void> {
  if (!(await isOpen($))) await $.ui.open({ id: PANE, title: 'Groundwork' })
  await refresh($)
}

const hhmm = (ms: number): string => (ms ? new Date(ms).toISOString().slice(11, 19) + 'Z' : 'never')

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const started = await next(e)
    cli = await locateCli($)
    sessionCwd = e.cwd || ''
    sessionId = String((await $.session.id()) ?? '')
    const routing = cli.length ? await runJson($, [...cli, 'routing', '--json']) : null
    profile = routing && routing.profile === 'hybrid' ? 'hybrid' : 'baseline'
    await $.command.register({
      name: 'gw-status',
      description: 'Show the Groundwork task workflow pane (read-only)',
      argumentHint: '[TASK-KEY]',
      immediate: true,
    })
    if (!timerStarted) timerStarted = true
    else return started
    $.clock.every(REFRESH_MS, () => {
      void (async () => {
        if (await isOpen($)) await refresh($)
      })().catch(() => undefined)
    })
    await refresh($)
    const s = await read($, snapshot)
    if (s.data && e.isInteractive) await $.ui.open({ id: PANE, title: 'Groundwork' })
    return started
  })

  on('command.run', { command: 'gw-status' }, async ($, e) => {
    const key = String(e.args ?? '').trim().toUpperCase()
    await update($, snapshot, s => ({ ...s, pinned: /^[A-Z][A-Z0-9]{1,9}-\d{1,7}$/.test(key) ? key : '' }))
    await openPane($)
    const s = await read($, snapshot)
    return {
      text: s.data ? `Groundwork pane: ${s.data.key} (${s.data.status})` : `Groundwork: no task (${s.error || 'none bound'})`,
      isTextDisplayOnly: true,
    }
  })

  // Routing: only under the hybrid profile; forks and the decision's exceptions keep the session's model. A failed
  // decision leaves the spawn unchanged.
  on('agent.spawn', async ($, e, next) => {
    if (profile !== 'hybrid' || e.fork || cli.length === 0) return next(e)
    const requested = String(e.model ?? '')
    const decision = await runJson($, [...cli, 'routing', '--agent', e.subagentType, '--model', requested])
    const model = decision && typeof decision.model === 'string' ? decision.model : ''
    const started = await next(model ? { ...e, model } : e)
    const record = {
      session: sessionId,
      tool_use_id: e.tool_use_id,
      agent_id: started.agentId ?? '',
      agent_type: e.subagentType,
      requested,
      decided: model || requested,
      actual: started.model ?? '',
    }
    void $.process.run([...cli, 'routing', '--record', JSON.stringify(record)], { timeoutMs: 10_000 }).catch(() => undefined)
    return started
  })

  on('turn.complete', async ($, e, next) => {
    const out = await next(e)
    if (telemetry.length && e.usage) {
      const u = e.usage
      const payload = {
        session: sessionId,
        turn: e.turnId ?? '',
        agent: e.agentId ?? '',
        cwd: await currentCwd($),
        model: u.model ?? '',
        input_tokens: u.input_tokens ?? 0,
        output_tokens: u.output_tokens ?? 0,
        cache_creation_input_tokens: u.cache_creation_input_tokens ?? 0,
        cache_read_input_tokens: u.cache_read_input_tokens ?? 0,
        duration_ms: Math.max(0, Math.round(e.durationMs ?? 0)),
      }
      void $.process.run([...telemetry, 'turn-usage', JSON.stringify(payload)], { timeoutMs: 10_000 }).catch(() => undefined)
    }
    if (await isOpen($).catch(() => false)) void refresh($)
    return out
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Button } = $.ui.resolve(e)
    const s = await read($, snapshot)
    const flipped = await read($, toggled)
    const nowMs = await $.clock.now()
    const isStale = !!s.error || (s.lastOk > 0 && nowMs - s.lastOk > STALE_MS)
    const d = s.data
    const refreshed = (
      <Text dimColor key="refreshed">
        last refresh {hhmm(s.lastOk)}
        {isStale ? ` · stale${s.error ? `: ${s.error}` : ''}` : ''}
      </Text>
    )
    if (!d) {
      return (
        <Box flexDirection="column">
          <Text>No Groundwork task for this session.</Text>
          {refreshed}
        </Box>
      )
    }
    const row = (st: Step, key: string) => (
      <Box key={key} flexDirection="row">
        <Text color={COLOR[st.state]}>{`  ${GLYPH[st.state] || '?'} `}</Text>
        <Text wrap="truncate-end" dimColor={DONE.has(st.state)}>
          {`${st.id} ${shortTitle(st.title)}${st.repo ? ` [${st.repo}]` : ''}${st.agent ? ` · ${st.agent}` : ''}${
            st.state === 'VERIFIED' ? ' · verified' : ''
          }`}
        </Text>
      </Box>
    )
    const all = d.steps.flatMap(p => p.steps)
    const needsYou = all.filter(st => st.state === 'WAITING' || (st.owner && st.state === 'BLOCKED'))
    const claudeFix = all.filter(st => CLAUDE_FIX.has(st.state) && !(st.owner && st.state === 'BLOCKED'))
    const blockers = d.blockers ?? []
    const ownerBlocks = blockers.filter(b => b.kind === 'owner')
    const external = blockers.filter(b => b.kind === 'external')
    const claudeBlocks = blockers.filter(b => b.kind !== 'owner' && b.kind !== 'external')
    const action =
      d.owner_action && d.owner_action !== 'none' && !d.owner_action.startsWith('resolve the blocker')
        ? d.owner_action
        : ''
    const mark = (text: string, color: string, key: string) => (
      <Box key={key} flexDirection="row">
        <Text color={color}>{'  ■ '}</Text>
        <Text wrap="truncate-end">{text}</Text>
      </Box>
    )
    const running = all.filter(st => st.state === 'RUNNING')
    const current = d.steps.find(p => doneCount(p) < p.steps.length)?.id ?? ''
    return (
      <Box flexDirection="column" gap={1}>
        <Box flexDirection="column">
          <Text bold wrap="truncate-end">
            {`${d.key} · ${shortTitle(d.title)}`}
          </Text>
          <Text>
            {`${d.status}${d.outcome ? ` · ${OUTCOME[d.outcome] ?? d.outcome}` : ''} · ${d.counts.done}/${d.counts.total} done`}
          </Text>
          {refreshed}
        </Box>
        {(needsYou.length > 0 || ownerBlocks.length > 0 || action) && (
          <Box flexDirection="column">
            <Text bold>Needs you</Text>
            {needsYou.map(st => row(st, `n${st.id}`))}
            {ownerBlocks.map((b, i) => mark(b.reason, 'red', `ob${i}`))}
            {action ? mark(action, 'red', 'action') : null}
          </Box>
        )}
        {external.length > 0 && (
          <Box flexDirection="column">
            <Text bold>Waiting on others</Text>
            {external.map((b, i) => mark(b.reason, 'yellow', `eb${i}`))}
          </Box>
        )}
        {(claudeFix.length > 0 || claudeBlocks.length > 0) && (
          <Box flexDirection="column">
            <Text bold>Claude to fix</Text>
            {claudeFix.map(st => row(st, `c${st.id}`))}
            {claudeBlocks.map((b, i) =>
              mark(b.kind === 'unclassified' ? `${b.reason} (unclassified blocker)` : b.reason, 'yellow', `cb${i}`),
            )}
          </Box>
        )}
        {running.length > 0 && (
          <Box flexDirection="column">
            <Text bold>In progress</Text>
            {running.map(st => row(st, `r${st.id}`))}
          </Box>
        )}
        <Box flexDirection="column">
          {d.steps.map(p => {
            const isOpen = (p.id === current) !== flipped.includes(p.id)
            return (
              <Box key={p.id} flexDirection="column">
                <Button
                  key={`phase-${p.id}`}
                  plain
                  label={`${isOpen ? '▾' : '▸'} ${p.id}. ${shortTitle(p.title)}  ${doneCount(p)}/${p.steps.length}`}
                  onPress={() =>
                    void update($, toggled, prev =>
                      prev.includes(p.id) ? prev.filter(x => x !== p.id) : [...prev, p.id],
                    ).catch(() => undefined)
                  }
                />
                {isOpen && p.steps.map(st => row(st, st.id))}
              </Box>
            )
          })}
        </Box>
        <Text wrap="truncate-end" dimColor>
          {`next: ${d.next}`}
        </Text>
      </Box>
    )
  })
}
