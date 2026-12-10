// Types and calls for the FastAPI backend (src/triage/api.py).
import type { Role, User } from './session'
import { getToken, signOut } from './session'

export type Mill = 'pulp_paper' | 'sawmill'
export type Severity = 'P1' | 'P2' | 'P3' | 'P4'
export type RunStatus = 'queued' | 'running' | 'waiting' | 'done' | 'error'
export type Outcome =
  | 'not_found' | 'duplicate' | 'paged' | 'engineer' | 'draft'
  | 'approved' | 'rejected' | 'waiting_parts' | 'draft_failed'

export interface RunRow {
  thread_id: string
  report_id: string
  created_at: string
  updated_at: string
  status: RunStatus
  waiting_for: 'engineer_pick' | 'supervisor_review' | null
  error: string | null
  reporter: string | null
  mill: Mill | null
  area: string | null
  asset_id: string | null
  asset_name: string | null
  description: string | null
  submitted_at: string | null
  severity: Severity | null
  safety: boolean
  outcome: Outcome | null
  why: string | null
  match_wo_id: string | null
  own_plan?: boolean
  wo_id: string | null
  wo_status: 'approved' | 'in_progress' | 'closed' | null
  crew_id: string | null
  attempt: number
}

export interface PartLine { part_id: string; qty: number }

export interface Draft {
  title: string
  problem: string
  likely_cause: string
  steps: string[]
  parts: PartLine[]
  loto_required: boolean
  permits: string[]
  crew_id: string
  est_hours: number
  source: string
}

export interface Option { title: string; steps: string[]; why: string }

export interface EngineerPlan { title: string; likely_cause: string; steps: string[] }

export type Waiting =
  | { type: 'engineer_pick'; report_id: string; why: string; options: { options: Option[] } | null }
  | { type: 'supervisor_review'; report_id: string; attempt: number; draft: Draft; short_parts?: string[] }

export interface Step {
  key: string
  label: string
  who: string
  state: 'done' | 'waiting' | 'running' | 'pending'
}

export type TraceItem =
  | { kind: 'tool_call'; name: string; args: Record<string, unknown>; tokens: number }
  | { kind: 'tool_result'; name: string; text: string }
  | { kind: 'answer'; text: string; tokens: number }

export interface RunState {
  report?: { report_id: string; reporter: string; mill: Mill; area: string; asset_id: string; description: string; submitted_at: string; reporter_says_urgent: boolean }
  asset?: { asset_id: string; name: string; area: string; criticality: string; default_crew_id: string } | null
  intake_status?: string
  duplicate_of?: string | null
  intake_reason?: string
  triage?: { severity: Severity; safety_flag: boolean; category: string; reason: string; confidence: string } | null
  gate?: { safety_risk: boolean; why: string; rules: { rule_id: string; hazard: string; required_controls: string }[] } | null
  outcome?: Outcome
  why?: string
  page?: string | null
  match_wo_id?: string | null
  match_score?: number | null
  search_hits?: string[]
  safety_controls?: string[]
  options?: { options: Option[] } | null
  engineer_pick?: number | null
  engineer_plan?: EngineerPlan | null
  drafts?: Draft[]
  decisions?: { type: 'approve' | 'reject'; message?: string; round?: number; by?: string }[]
  engineer_by?: string | null
  round?: number
  wo_id?: string | null
  route?: { wo_id: string; crew_id: string; cmms_queue: string; channel: string; message: string } | null
}

export interface RunView extends RunRow {
  waiting: Waiting | null
  state: RunState
  steps: Step[]
  trace: Record<string, TraceItem[]>
  tokens: number
}

export interface Asset { asset_id: string; mill: Mill; area: string; name: string; criticality: string; crew_id: string }

export interface WorkOrder {
  wo_id: string; asset_id: string; asset_name: string; mill: Mill; status: string; priority: Severity
  safety_flag: boolean; symptom: string; crew_id: string; reported_at: string; closed_at: string | null
  root_cause: string | null; fix: string | null; hours: number | null; closed_by: string | null
}

export interface Part {
  part_id: string; description: string; mill: Mill; qty_on_hand: number; storeroom_location: string; unit_cost: number | null
}

export interface OtherCost { description: string; amount: number }

export interface WorkOrderDetail {
  wo_id: string; status: 'approved' | 'in_progress' | 'closed'; priority: Severity; safety_flag: boolean
  title: string | null; symptom: string; reported_at: string
  asset: { asset_id: string; name: string; mill: Mill; area: string; criticality: string }
  crew: { crew_id: string; trade: string; cmms_queue: string; channel: string; on_call_supervisor: string }
  plan: { likely_cause: string; steps: string[]; loto_required: boolean; permits: string[]; est_hours: number | null; sent_by?: string } | null
  report: { thread_id: string; report_id: string; reporter: string | null; description: string | null; submitted_at: string | null } | null
  parts: { part_id: string; qty: number; description: string; storeroom_location: string; qty_on_hand: number; unit_cost: number | null; line_total: number | null }[]
  other_costs: OtherCost[]
  costs: { parts: number; other: number; total: number; missing_prices: number }
  closeout: { root_cause: string | null; fix: string | null; hours: number | null; notes: string | null; closed_by: string | null; closed_at: string | null } | null
}

export interface CloseoutIn {
  notes: string
  plan_finished?: boolean
  hours?: number | null
  parts?: { part_id: string; qty: number; unit_cost?: number | null }[] | null
  other_costs?: OtherCost[]
}

export interface PastFix {
  wo_id: string; asset_id: string; asset_name?: string; mill?: Mill; symptom: string
  root_cause?: string; cause?: string; fix: string; parts: PartLine[]; hours?: number; crew_id?: string
  closed_at?: string; score?: number
}

export interface ScoreCard {
  model: string; file: string; runs: number; reports: number
  checks: Record<string, { passed: number; total: number }>
  false_pages: number; errors: number; input_tokens: number; output_tokens: number; seconds: number
  misses: { report_id: string; check: string; count: number }[]
}

export interface ReportIn {
  reporter?: string; mill: Mill; asset_id: string; description: string; reporter_says_urgent: boolean
}

// --- Calls -------------------------------------------------------------------------

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`/api${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getToken()}`, ...init.headers },
  })
  if (res.status === 401 && path !== '/login') signOut()  // expired or signed out: back to the sign-in page
  if (!res.ok) {
    let detail = res.statusText
    try {
      const body = await res.json()
      detail = typeof body.detail === 'string' ? body.detail
        : Array.isArray(body.detail) ? body.detail.map((d: { msg: string }) => d.msg).join('; ') : detail
    } catch { /* not JSON */ }
    throw new ApiError(res.status, detail)
  }
  return res.json() as Promise<T>
}

const post = <T>(path: string, body?: unknown) =>
  call<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })

export const api = {
  health: () => call<{ ok: boolean; model: string | null; passcode_required: boolean }>('/health'),
  login: (name: string, role: Role, passcode: string) =>
    post<{ token: string; user: User }>('/login', { name, role, passcode: passcode || null }),
  runs: () => call<RunRow[]>('/runs'),
  run: (id: string) => call<RunView>(`/runs/${encodeURIComponent(id)}`),
  submit: (body: ReportIn) => post<RunRow>('/reports', body),
  engineer: (id: string, answer: { pick: number } | { plan: EngineerPlan }) =>
    post<RunRow>(`/runs/${encodeURIComponent(id)}/engineer`, answer),
  review: (id: string, type: 'approve' | 'reject', message?: string) =>
    post<RunRow>(`/runs/${encodeURIComponent(id)}/review`, { type, message }),
  sendEmergency: (id: string, instructions: string) =>
    post<RunRow>(`/runs/${encodeURIComponent(id)}/emergency-order`, { instructions }),
  assets: () => call<Asset[]>('/assets'),
  workOrders: (status: 'open' | 'closed' | 'all' = 'open') => call<WorkOrder[]>(`/work-orders?status=${status}`),
  workOrder: (wo_id: string) => call<WorkOrderDetail>(`/work-orders/${encodeURIComponent(wo_id)}`),
  parts: (mill: Mill) => call<Part[]>(`/parts?mill=${mill}`),
  closeOut: (wo_id: string, body: CloseoutIn) => post<PastFix>(`/work-orders/${encodeURIComponent(wo_id)}/close`, body),
  pastFixes: (q: string, mill: Mill | '') => {
    const p = new URLSearchParams()
    if (q) p.set('q', q)
    if (mill) p.set('mill', mill)
    return call<PastFix[]>(`/past-fixes?${p}`)
  },
  scorecard: () => call<ScoreCard[]>('/scorecard'),
  reset: () => post<{ ok: boolean }>('/demo/reset'),
}

export const MILLS: Record<Mill, string> = { pulp_paper: 'Pulp & paper', sawmill: 'Sawmill' }

/** Sent to a crew and not closed yet, whatever the priority. */
export const isRouted = (r: RunRow) => !!r.wo_id && r.wo_status !== 'closed'

export const isBusy = (s: RunStatus) => s === 'queued' || s === 'running'
