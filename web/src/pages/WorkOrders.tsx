import { useQuery } from '@tanstack/react-query'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { MILLS, api } from '../api'
import { can, useUser } from '../session'
import { Card, ErrorNote, SafetyBadge, SeverityBadge, Spinner, cx } from '../ui'

export default function WorkOrders() {
  const [params] = useSearchParams()
  const status = params.get('status') === 'closed' ? 'closed' : 'open'
  const closed = status === 'closed'
  const orders = useQuery({ queryKey: ['work-orders', status], queryFn: () => api.workOrders(status) })
  const navigate = useNavigate()
  const canClose = can(useUser(), 'close_work_order')
  const cell = 'border-b border-line-muted px-3.5 py-3'
  return (
    <div className="flex flex-col gap-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-2xl font-semibold">{closed ? 'Closed work orders' : 'Open work orders'}</h1>
          <p className="mt-1 mb-0 text-sm text-muted">
            {closed
              ? 'Finished jobs, newest first. Open one for the full summary, parts and cost.'
              : <>Approved and in-progress orders. Open one for the plan, parts and storeroom locations
                {canClose ? ', and close it out when the work is done.' : '. The crew or a supervisor closes them out.'}</>}
          </p>
        </div>
        <nav aria-label="Order status" className="flex overflow-hidden rounded-md border border-line bg-surface text-[13px]">
          {([['open', 'Open', '/work-orders'], ['closed', 'Closed', '/work-orders?status=closed']] as const).map(([key, label, to]) => (
            <Link key={key} to={to} aria-current={status === key ? 'page' : undefined}
              className={cx('px-3.5 py-2 text-fg no-underline', key === 'closed' && 'border-l border-line', status === key && 'bg-subtle font-semibold')}>{label}</Link>
          ))}
        </nav>
      </header>
      <ErrorNote error={orders.error} />
      <Card className="min-w-0 overflow-x-auto">
        <table className="w-full min-w-[760px] border-collapse text-sm">
          <thead>
            <tr className="bg-canvas text-left text-xs font-semibold text-muted">
              {['Order', 'Priority', 'Machine', closed ? 'Problem and what was done' : 'Symptom', closed ? 'Closed' : 'Crew', ''].map((h) => <th key={h} className="border-b border-line-muted px-3.5 py-3">{h}</th>)}
            </tr>
          </thead>
          <tbody>
            {orders.isPending && <tr><td colSpan={6} className="px-3.5 py-10 text-center text-muted"><Spinner className="mr-2 inline" />Loading</td></tr>}
            {orders.data?.length === 0 && <tr><td colSpan={6} className="px-3.5 py-10 text-center text-muted">No {status} orders.</td></tr>}
            {orders.data?.map((wo) => {
              const to = `/work-orders/${encodeURIComponent(wo.wo_id)}`
              return (
                <tr key={wo.wo_id} className="cursor-pointer align-top hover:bg-subtle/60" onClick={() => navigate(to)}>
                  <td className={`${cell} font-mono whitespace-nowrap`}>{wo.wo_id}<div className="font-sans text-xs text-muted">{wo.status.replace('_', ' ')}</div></td>
                  <td className={cell}><span className="inline-flex gap-1"><SeverityBadge severity={wo.priority} />{wo.safety_flag && <SafetyBadge />}</span></td>
                  <td className={cell}><div className="font-medium">{wo.asset_name}</div><div className="text-xs text-muted">{MILLS[wo.mill]}</div></td>
                  <td className={cx(cell, closed && 'w-1/2')}>{wo.symptom}{closed && wo.fix && <div className="mt-1 text-muted">{wo.fix}</div>}</td>
                  <td className={`${cell} text-xs whitespace-nowrap`}>{closed && <div>{wo.closed_at?.slice(0, 10)}</div>}<span className={cx('font-mono', closed && 'text-muted')}>{wo.crew_id}</span></td>
                  <td className={cell}>
                    <Link to={to} onClick={(e) => e.stopPropagation()}
                      className="whitespace-nowrap rounded-md border border-line px-2.5 py-1 text-[13px] font-semibold hover:bg-subtle">
                      {closed ? 'View summary' : canClose ? 'Open / close out' : 'Open'}
                    </Link>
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
