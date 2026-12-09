// Groundwork Mod: a read-only task workflow pane. It shows the projection printed by
// `groundwork task status --json` and never writes task records, evaluates completion or calls a model.
import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Projection, Snapshot } from '../types'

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
const collapsed = atom({ plugin: 'groundwork', key: 'collapsed' } as const, [] as string[])

const GLYPH: Record<string, string> = {
  PENDING: '○',
  RUNNING: '●',
  'REPORTED COMPLETE': '◐',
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

let cli: string[] = []
let sessionCwd = ''
let refreshing = false

// The task CLI Groundwork installs: <config dir>/hooks/groundwork_tasks.py, run with the pinned interpreter.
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
  return [python, script]
}

// Runs the status command outside rendering; keeps the last good projection when it fails.
async function refresh($: EngineInterface): Promise<void> {
  if (refreshing || cli.length === 0) return
  refreshing = true
  const at = await $.clock.now()
  try {
    const prev = await read($, snapshot)
    const where = sessionCwd ? ['--cwd', sessionCwd] : []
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
    await $.ui.invalidate('ui.render')
  }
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
    await $.command.register({
      name: 'gw-status',
      description: 'Show the Groundwork task workflow pane (read-only)',
      argumentHint: '[TASK-KEY]',
      immediate: true,
    })
    $.clock.every(REFRESH_MS, () => {
      void (async () => {
        if (await isOpen($)) await refresh($)
      })()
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

  on('turn.complete', async ($, e, next) => {
    const out = await next(e)
    if (await isOpen($)) void refresh($)
    return out
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Button } = $.ui.resolve(e)
    const s = await read($, snapshot)
    const shut = await read($, collapsed)
    const nowMs = await $.clock.now()
    const isStale = !!s.error || (s.lastOk > 0 && nowMs - s.lastOk > STALE_MS)
    const d = s.data
    const header = (
      <Text dimColor key="refreshed">
        last refresh {hhmm(s.lastOk)}
        {isStale ? ` · stale${s.error ? `: ${s.error}` : ''}` : ''}
      </Text>
    )
    if (!d) {
      return (
        <Box flexDirection="column">
          <Text>No Groundwork task for this session.</Text>
          {header}
        </Box>
      )
    }
    return (
      <Box flexDirection="column" gap={1}>
        <Box flexDirection="column">
          <Text bold wrap="truncate-end">
            {d.key} · {d.title}
          </Text>
          <Text>
            {d.status} · {d.phase} · {d.counts.done}/{d.counts.total} steps · ETA unknown
          </Text>
          {header}
        </Box>
        {d.steps.map(p => {
          const isShut = shut.includes(p.id)
          return (
            <Box key={p.id} flexDirection="column">
              <Button
                plain
                label={`${isShut ? '▸' : '▾'} ${p.id}. ${p.title} · ${p.state}`}
                onPress={() =>
                  update($, collapsed, prev => (prev.includes(p.id) ? prev.filter(x => x !== p.id) : [...prev, p.id]))
                }
              />
              {!isShut &&
                p.steps.map(st => (
                  <Text key={st.id} wrap="truncate-end" color={COLOR[st.state]}>
                    {'  '}
                    {GLYPH[st.state] || '?'} {st.id} {st.title}
                    {st.repo ? ` [${st.repo}]` : ''}
                    {st.agent ? ` · ${st.agent}` : ''}
                    {st.why && st.state !== 'REPORTED COMPLETE' && st.state !== 'VERIFIED' ? ` — ${st.why}` : ''}
                  </Text>
                ))}
            </Box>
          )
        })}
        {d.blockers.length > 0 && (
          <Box flexDirection="column">
            <Text color="red">Blockers</Text>
            {d.blockers.map((b, i) => (
              <Text key={`b${i}`} wrap="truncate-end">
                {'  '}
                {b}
              </Text>
            ))}
          </Box>
        )}
        <Text wrap="truncate-end">owner action: {d.owner_action}</Text>
        <Text wrap="truncate-end" dimColor>
          evidence: {d.evidence}
        </Text>
        <Text wrap="truncate-end" dimColor>
          next: {d.next}
        </Text>
      </Box>
    )
  })
}
