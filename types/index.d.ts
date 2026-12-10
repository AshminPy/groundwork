// State contract of the Groundwork Mod (hooks/groundwork_mod.tsx) and the status projection it displays, as printed
// by `groundwork task status --json` (version 1).

export type StepState =
  | 'PENDING'
  | 'RUNNING'
  | 'REPORTED COMPLETE'
  | 'VERIFIED'
  | 'FAILED'
  | 'STALE'
  | 'BLOCKED'
  | 'WAITING'
  | 'WAIVED'
  | 'UNKNOWN'

export type Blocker = { reason: string; kind: 'owner' | 'external' | 'claude' | 'unclassified' }

export type Step = {
  id: string
  title: string
  state: StepState
  why: string
  repo: string
  agent: string
  owner: boolean
}

export type PhaseNode = { id: string; title: string; state: StepState; steps: Step[] }

export type Projection = {
  version: number
  key: string
  title: string
  status: string
  phase: string
  steps: PhaseNode[]
  active: string[]
  ready: string[]
  counts: { total: number; done: number; remaining: number }
  blockers: Blocker[]
  owner_action: string
  outcome: string | null
  next: string
  evidence: string
  updated: string
}

export type Snapshot = {
  data: Projection | null
  lastOk: number
  lastTry: number
  error: string
  pinned: string
}

declare module 'claude-code' {
  interface PluginState {
    groundwork: {
      status: Snapshot
      toggled: string[]
    }
  }
}
