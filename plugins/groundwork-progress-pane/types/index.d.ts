export type Step = {
  id: string
  title: string
  kind: string
  state: string
  role?: string | null
  mode?: string | null
  agent?: string | null
  group: string
  since?: number | null
  evidence?: number
  needs?: string[]
  blocked_by?: { id: string; state: string }[]
  files?: string[]
  summary?: string | null
}

export type Group = { key: string; name: string; total: number; done: number; steps: string[] }

export type Item = {
  num: string
  title: string
  state: string
  checked: boolean
  note?: string
  steps: string[]
  in_plan: boolean
  mismatch: boolean
}

export type Section = { key: string; name: string; total: number; done: number; items: Item[] }

export type Run = {
  run_id: string
  state: string
  outline?: Section[]
  task_key: string
  title?: string | null
  workflow?: string | null
  objective?: string | null
  total: number
  done: number
  percent: number
  now: Step[]
  next: Step[]
  waiting_for_you: Step[]
  decisions_ahead: Step[]
  problems: Step[]
  groups: Group[]
  steps: Step[]
  recent?: { ts: number; step: string; from: string; to: string; reason?: string | null; refused?: boolean }[]
  updated_at?: number | null
}

export type Task = {
  key: string
  session_id?: string | null
  title?: string | null
  tier?: string | null
  phase?: string | null
  tasks_done: number
  tasks_total: number
  blockers: string[]
  findings: { text: string }[]
}

export type Snapshot = {
  repo?: string | null
  config_dir?: string
  error?: string
  tasks: Task[]
  runs: Run[]
}

export type WorkStep = { id?: string; title: string; status: string }

export type WorkTask = { prompt: string; at: number; steps: WorkStep[] }

export type SessionWork = { sessionId: string; mentioned: string[]; tasks: WorkTask[] }

export type View = { snap: Snapshot | null; error: string | null; at: number }

declare module 'claude-code' {
  interface PluginState {
    'groundwork-progress': { view: Shaped<View>; work: Shaped<SessionWork> }
  }
}
