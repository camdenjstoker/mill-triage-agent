import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import type { Mill, RunRow } from '../api'
import { MILLS, isBusy, isRouted } from '../api'
import { useRuns } from '../Layout'
import { can, useUser } from '../session'
import { Card, ErrorNote, RunStatus, SafetyBadge, SeverityBadge, Spinner, Stat, age, button, cx } from '../ui'

const FILTERS = {
  all: 'All reports',
  mine: 'My reports',
  approvals: 'Waiting for approval',
  engineer: 'Waiting for engineer',
  paged: 'Paged (P1)',
  routed: 'Routed to a crew',
} as const
type Filter = keyof typeof FILTERS

const MATCH: Record<Filter, (r: RunRow, me: string) => boolean> = {
  all: () => true,
  mine: (r, me) => r.reporter === me,
  approvals: (r) => r.waiting_for === 'supervisor_review',
  engineer: (r) => r.waiting_for === 'engineer_pick',
  paged: (r) => r.outcome === 'paged',
  routed: isRouted,
}

const BLURB: Record<Filter, string> = {
  all: 'Every report the agent has handled. Items that need a person are on top.',
  mine: 'Problems you reported, newest first, and what happened to each one.',
  approvals: 'Drafts that passed validation, including redrafts after a reject. Open one to approve or reject it.',
  engineer: 'No past fix matched, or the supervisor rejected a draft twice. Open one to pick an option or write your own plan.',
  paged: 'Emergencies: the on-call supervisor was paged and the agent stopped. A supervisor opens one to send it to the crew.',
  routed: 'Open work orders sent to a crew, P1 to P4. Click one to see it and close it out.',
}

const runLink = (r: RunRow) => `/runs/${encodeURIComponent(r.thread_id)}`

// People's work first, then the agent's, then finished runs; newest first within each.
function rank(r: RunRow) {
  if (r.status === 'waiting') return 0
  if (isBusy(r.status)) return 1
  if (r.outcome === 'paged' && r.wo_status !== 'closed') return 2
  return 3
}

export default function Queue() {
  const runs = useRuns()
  const user = useUser()
  const me = user?.name ?? ''
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const filter = (params.get('filter') as Filter) in FILTERS ? (params.get('filter') as Filter) : 'all'
  const [mill, setMill] = useState<Mill | ''>('')

  const all = runs.data ?? []
  const shown = all
    .filter((r) => !mill || r.mill === mill)
    .filter((r) => MATCH[filter](r, me))
    .sort((a, b) => rank(a) - rank(b) || b.created_at.localeCompare(a.created_at))

  const count = (f: (r: RunRow, me: string) => boolean) => all.filter((r) => f(r, me)).length
  const showStats = user?.role !== 'operator'

  return (
    <div className="flex flex-col gap-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-2xl font-semibold">{filter === 'all' ? 'Work queue' : FILTERS[filter]}</h1>
          <p className="mt-1 mb-0 text-sm text-muted">{BLURB[filter]}</p>
        </div>
        <div role="group" aria-label="Mill" className="flex overflow-hidden rounded-md border border-line bg-surface text-[13px]">
          {([['', 'Both mills'], ['pulp_paper', MILLS.pulp_paper], ['sawmill', MILLS.sawmill]] as const).map(([value, label], i) => (
            <button
              key={value}
              type="button"
              aria-pressed={mill === value}
              onClick={() => setMill(value)}
              className={cx('px-3.5 py-2', i > 0 && 'border-l border-line', mill === value ? 'bg-subtle font-semibold' : 'bg-surface')}
            >
              {label}
            </button>
          ))}
        </div>
      </header>

      {showStats && <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Paged (P1)" value={count(MATCH.paged)} note="On-call supervisor notified" tone="text-danger"
          to={filter === 'paged' ? '/' : '/?filter=paged'} active={filter === 'paged'} />
        <Stat label="Waiting for approval" value={count(MATCH.approvals)} note="Drafts and redrafts to review" tone="text-warn"
          to={filter === 'approvals' ? '/' : '/?filter=approvals'} active={filter === 'approvals'} />
        <Stat label="Waiting for engineer" value={count(MATCH.engineer)} note="Pick an option or write a plan" tone="text-accent-strong"
          to={filter === 'engineer' ? '/' : '/?filter=engineer'} active={filter === 'engineer'} />
        <Stat label="Routed to a crew" value={count(MATCH.routed)} note={`Plus ${count((r) => r.outcome === 'duplicate')} duplicate(s) linked`} tone="text-success"
          to={filter === 'routed' ? '/' : '/?filter=routed'} active={filter === 'routed'} />
      </div>}

      {filter !== 'all' && (
        <div className="flex items-center gap-3 text-sm">
          <span className="text-muted">Showing {shown.length} of {all.length} reports</span>
          <button type="button" className="text-accent hover:underline" onClick={() => setParams({})}>Show all reports</button>
        </div>
      )}

      <ErrorNote error={runs.error} />

      <Card className="overflow-x-auto">
        <table className="w-full min-w-[760px] border-collapse text-sm">
          <thead>
            <tr className="bg-canvas text-left text-xs font-semibold text-muted">
              {['Report', 'Severity', 'Machine', 'What the reporter said', 'Status', 'Age', ''].map((h, i) => (
                <th key={i} className="border-b border-line-muted px-3.5 py-3">{h || <span className="sr-only">Open</span>}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {runs.isPending && (
              <tr><td colSpan={7} className="px-3.5 py-10 text-center text-muted"><Spinner className="mr-2 inline" />Loading</td></tr>
            )}
            {!runs.isPending && shown.length === 0 && (
              <tr>
                <td colSpan={7} className="px-3.5 py-12 text-center">
                  <div className="font-semibold">{filter === 'mine' ? 'No reports from you yet' : all.length ? 'Nothing here right now' : 'No reports yet'}</div>
                  <div className="mt-1 text-muted">
                    {filter === 'mine' ? <>You haven't reported anything yet. <Link to="/new" className="text-accent">Report a problem</Link>.</>
                      : all.length ? 'Try another filter.' : <>Start with a <Link to="/new" className="text-accent">new report</Link>, the way an operator would.</>}
                  </div>
                </td>
              </tr>
            )}
            {shown.map((r) => {
              // Once there is an order, open that: it has the plan and the close-out. The report ID still opens the report.
              const order = r.wo_id
              const closing = order && r.wo_status !== 'closed' && can(user, 'close_work_order')
              const to = order ? `/work-orders/${encodeURIComponent(order)}` : runLink(r)
              return (
              <tr
                key={r.thread_id}
                onClick={(e) => { if (!(e.target as HTMLElement).closest('a, button')) navigate(to) }}
                className={cx('cursor-pointer align-top hover:bg-subtle/60', r.outcome === 'paged' && 'bg-paged-bg')}
              >
                <td className="border-b border-line-muted px-3.5 py-3">
                  <Link to={runLink(r)} className="font-mono whitespace-nowrap text-accent hover:underline">{r.report_id}</Link>
                </td>
                <td className="border-b border-line-muted px-3.5 py-3">
                  <span className="inline-flex flex-wrap gap-1"><SeverityBadge severity={r.severity} />{r.safety && <SafetyBadge />}</span>
                </td>
                <td className="border-b border-line-muted px-3.5 py-3">
                  <div className="font-medium">{r.asset_name ?? r.asset_id}</div>
                  <div className="font-mono text-xs text-muted">{r.asset_id}</div>
                </td>
                <td className="w-[34%] border-b border-line-muted px-3.5 py-3">{r.description}</td>
                <td className="border-b border-line-muted px-3.5 py-3"><RunStatus run={r} /></td>
                <td className="border-b border-line-muted px-3.5 py-3 text-muted">{age(r.created_at)}</td>
                <td className="border-b border-line-muted px-3.5 py-3 text-right">
                  <Link to={to} aria-label={order ? `Open work order ${order}` : `Open report ${r.report_id}`}
                    className={cx(button.plain, 'h-8 px-3 text-[13px] no-underline whitespace-nowrap')}>{closing ? 'Open / close out' : order ? 'Open order' : 'Open'}</Link>
                </td>
              </tr>
              )
            })}
          </tbody>
        </table>
      </Card>
    </div>
  )
}
