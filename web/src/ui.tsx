// Small shared pieces in the direction A look.
import type { ReactNode } from 'react'
import { Link } from 'react-router'
import type { RunRow, Severity } from './api'
import { isBusy } from './api'
import { can, useUser } from './session'

export function cx(...parts: (string | false | null | undefined)[]) {
  return parts.filter(Boolean).join(' ')
}

const SEVERITY: Record<Severity, string> = {
  P1: 'bg-danger-solid text-on-danger',
  P2: 'bg-warn-bg text-warn',
  P3: 'bg-attention-bg text-attention',
  P4: 'bg-subtle text-muted',
}

export function SeverityBadge({ severity }: { severity: Severity | null | undefined }) {
  if (!severity) return <span className="rounded bg-subtle px-1.5 py-0.5 text-xs font-semibold text-muted">n/a</span>
  return <span className={cx('rounded px-1.5 py-0.5 text-xs font-bold', SEVERITY[severity])}>{severity}</span>
}

export function SafetyBadge() {
  return <span className="rounded border border-warn-line px-1.5 py-px text-xs text-warn">Safety</span>
}

export function Who({ who }: { who: string }) {
  const ai = who.includes('AI')
  const person = who === 'person'
  return (
    <span className={cx('ml-1.5 rounded-full border px-1.5 py-px text-[11px] font-medium',
      ai ? 'border-ai-line text-ai' : person ? 'border-attention-line text-attention' : 'border-line text-muted')}>
      {who}
    </span>
  )
}

export function Card({ children, className, id }: { children: ReactNode; className?: string; id?: string }) {
  return <div id={id} className={cx('rounded-lg border border-line bg-surface', className)}>{children}</div>
}

export function Stat({ label, value, note, tone, to, active }:
  { label: string; value: ReactNode; note: string; tone: string; to?: string; active?: boolean }) {
  const body = (
    <>
      <div className="flex items-center justify-between text-xs font-medium text-muted">
        {label}
        {to && <svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M9 6l6 6-6 6" /></svg>}
      </div>
      <div className={cx('mt-1 text-[28px] font-bold leading-tight', tone)}>{value}</div>
      <div className="text-xs text-muted">{note}</div>
    </>
  )
  if (!to) return <Card className="p-4">{body}</Card>
  return (
    <Link
      to={to}
      aria-current={active ? 'page' : undefined}
      className={cx('block rounded-lg border bg-surface p-4 text-fg no-underline transition-colors hover:border-accent hover:bg-accent-bg/30',
        active ? 'border-accent ring-2 ring-accent/30' : 'border-line')}
    >
      {body}
    </Link>
  )
}

export function Spinner({ className }: { className?: string }) {
  return (
    <svg aria-hidden="true" className={cx('size-4 animate-spin', className)} viewBox="0 0 24 24" fill="none">
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity=".25" strokeWidth="3" />
      <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
    </svg>
  )
}

export const button = {
  go: 'inline-flex h-11 items-center justify-center gap-2 rounded-md bg-go px-5 font-semibold text-on-go hover:brightness-95 disabled:opacity-50',
  primary: 'inline-flex h-11 items-center justify-center gap-2 rounded-md bg-accent px-5 font-semibold text-on-accent hover:bg-accent-strong disabled:opacity-50',
  plain: 'inline-flex h-11 items-center justify-center gap-2 rounded-md border border-line bg-surface px-5 font-semibold text-fg hover:bg-subtle disabled:opacity-50',
  danger: 'inline-flex h-11 items-center justify-center gap-2 rounded-md border border-line bg-surface px-5 font-semibold text-danger hover:bg-danger-bg disabled:opacity-50',
}

export const input = 'w-full rounded-md border border-line bg-surface px-3 py-2 text-sm outline-none focus:border-accent focus:ring-2 focus:ring-accent/30'

/** The "what happens next" cell for one run, used in the queue. */
export function RunStatus({ run }: { run: RunRow }) {
  const user = useUser()
  const to = `/runs/${encodeURIComponent(run.thread_id)}`
  if (isBusy(run.status))
    return <span className="inline-flex items-center gap-2 font-medium text-accent-strong"><Spinner />Agent working</span>
  if (run.status === 'error')
    return <span className="font-semibold text-danger">Error<div className="text-xs font-normal text-muted">{run.error?.slice(0, 60)}</div></span>
  if (run.waiting_for === 'supervisor_review' && !can(user, 'review'))
    return <span className="font-medium text-attention">{run.attempt > 1 ? 'Redraft waiting' : 'Waiting'} for a supervisor</span>
  if (run.waiting_for === 'engineer_pick' && !can(user, 'engineer_pick'))
    return <span className="font-medium text-attention">Waiting for an engineer</span>
  if (run.waiting_for === 'supervisor_review')
    return (
      <div>
        <Link to={to} className="inline-block rounded-md bg-accent px-2.5 py-1 text-[13px] font-semibold text-on-accent no-underline hover:bg-accent-strong">
          {run.attempt > 1 ? 'Review redraft' : 'Review draft'}
        </Link>
        <div className="mt-1 text-xs text-muted">
          {run.own_plan ? "Engineer's own plan" : run.match_wo_id ? `Follows ${run.match_wo_id}` : 'Engineer option'}{run.crew_id ? ` · ${run.crew_id}` : ''}
        </div>
      </div>
    )
  if (run.waiting_for === 'engineer_pick')
    return (
      <div>
        <Link to={to} className="inline-block rounded-md border border-accent px-2.5 py-1 text-[13px] font-semibold text-accent-strong no-underline hover:bg-accent-bg">Choose a plan</Link>
        <div className="mt-1 text-xs text-muted">Pick an option or write one</div>
      </div>
    )
  if (run.wo_id)
    return (
      <div>
        <Link to={`/work-orders/${encodeURIComponent(run.wo_id)}`} className={cx('font-semibold hover:underline', run.wo_status === 'closed' ? 'text-muted' : run.outcome === 'paged' ? 'text-danger' : 'text-success')}>
          {run.wo_status === 'closed' ? 'Closed' : run.outcome === 'paged' ? 'Emergency' : 'Approved'} · {run.wo_id}
        </Link>
        <div className="mt-1 text-xs text-muted">{run.wo_status === 'closed' ? 'Open it for the summary' : `Sent to ${run.crew_id}`}</div>
      </div>
    )
  const done: Record<string, [string, string, string]> = {
    paged: ['Paged on-call supervisor', 'text-danger', can(user, 'review') ? 'Open to send it to the crew' : 'Not sent to a crew yet'],
    duplicate: ['Duplicate', 'text-muted', 'Linked to the open order'],
    not_found: ['Unknown asset', 'text-muted', 'Stopped at intake'],
    engineer: ['With the engineer', 'text-accent-strong', 'Writing their own plan'],
    rejected: ['Closed by supervisor', 'text-muted', 'No order saved'],
    waiting_parts: ['Waiting on parts', 'text-warn', 'Sent to a planner'],
    draft_failed: ['Needs a person', 'text-warn', 'No valid draft after 3 tries'],
  }
  const [label, tone, note] = done[run.outcome ?? ''] ?? [run.outcome ?? 'Done', 'text-muted', '']
  return <div><span className={cx('font-semibold', tone)}>{label}</span><div className="mt-1 text-xs text-muted">{note}</div></div>
}

export function age(iso: string | null | undefined) {
  if (!iso) return ''
  const mins = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000))
  if (mins < 60) return `${mins} min`
  const h = Math.round(mins / 60)
  return h < 48 ? `${h} h` : `${Math.round(h / 24)} d`
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null
  return <div role="alert" className="rounded-md border border-danger/40 bg-danger-bg px-3 py-2 text-sm text-danger">{(error as Error).message}</div>
}
