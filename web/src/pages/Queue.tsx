import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import type { Mill, RunRow } from '../api'
import { MILLS, isBusy } from '../api'
import { useRuns } from '../Layout'
import { Card, ErrorNote, RunStatus, SafetyBadge, SeverityBadge, Spinner, Stat, age, cx } from '../ui'

const FILTERS = {
  all: 'All reports',
  approvals: 'Waiting for approval',
  engineer: 'Waiting for engineer',
} as const
type Filter = keyof typeof FILTERS

// People's work first, then the agent's, then finished runs; newest first within each.
function rank(r: RunRow) {
  if (r.status === 'waiting') return 0
  if (isBusy(r.status)) return 1
  if (r.outcome === 'paged') return 2
  return 3
}

export default function Queue() {
  const runs = useRuns()
  const [params, setParams] = useSearchParams()
  const filter = (params.get('filter') as Filter) in FILTERS ? (params.get('filter') as Filter) : 'all'
  const [mill, setMill] = useState<Mill | ''>('')

  const all = runs.data ?? []
  const shown = all
    .filter((r) => !mill || r.mill === mill)
    .filter((r) => filter === 'all'
      || (filter === 'approvals' && r.waiting_for === 'supervisor_review')
      || (filter === 'engineer' && r.waiting_for === 'engineer_pick'))
    .sort((a, b) => rank(a) - rank(b) || b.created_at.localeCompare(a.created_at))

  const count = (f: (r: RunRow) => boolean) => all.filter(f).length

  return (
    <div className="flex flex-col gap-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-2xl font-semibold">{filter === 'all' ? 'Work queue' : FILTERS[filter]}</h1>
          <p className="mt-1 mb-0 text-sm text-muted">Every report the agent has handled. Items that need a person are on top.</p>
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

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Paged (P1)" value={count((r) => r.outcome === 'paged')} note="On-call supervisor notified" tone="text-danger" />
        <Stat label="Waiting for approval" value={count((r) => r.waiting_for === 'supervisor_review')} note="Drafts passed validation" tone="text-warn" />
        <Stat label="Waiting for engineer" value={count((r) => r.waiting_for === 'engineer_pick')} note="No past fix: 3 options each" tone="text-accent-strong" />
        <Stat label="Routed to a crew" value={count((r) => r.outcome === 'approved')} note={`Plus ${count((r) => r.outcome === 'duplicate')} duplicate(s) linked`} tone="text-success" />
      </div>

      {filter !== 'all' && (
        <div className="text-sm"><button type="button" className="text-accent hover:underline" onClick={() => setParams({})}>Show all reports</button></div>
      )}

      <ErrorNote error={runs.error} />

      <Card className="overflow-x-auto">
        <table className="w-full min-w-[900px] border-collapse text-sm">
          <thead>
            <tr className="bg-canvas text-left text-xs font-semibold text-muted">
              {['Report', 'Severity', 'Machine', 'What the reporter said', 'Status', 'Age'].map((h) => (
                <th key={h} className="border-b border-line-muted px-3.5 py-3">{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {runs.isPending && (
              <tr><td colSpan={6} className="px-3.5 py-10 text-center text-muted"><Spinner className="mr-2 inline" />Loading</td></tr>
            )}
            {!runs.isPending && shown.length === 0 && (
              <tr>
                <td colSpan={6} className="px-3.5 py-12 text-center">
                  <div className="font-semibold">{all.length ? 'Nothing here right now' : 'No reports yet'}</div>
                  <div className="mt-1 text-muted">
                    {all.length ? 'Try another filter.' : <>Start with a <Link to="/new" className="text-accent">new report</Link>, the way an operator would.</>}
                  </div>
                </td>
              </tr>
            )}
            {shown.map((r) => (
              <tr key={r.thread_id} className={cx('align-top', r.outcome === 'paged' && 'bg-paged-bg')}>
                <td className="border-b border-line-muted px-3.5 py-3">
                  <Link to={`/runs/${encodeURIComponent(r.thread_id)}`} className="font-mono text-accent hover:underline">{r.report_id}</Link>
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
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  )
}
