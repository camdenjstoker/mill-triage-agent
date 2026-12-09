import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import type { PastFix, WorkOrder } from '../api'
import { MILLS, api } from '../api'
import { can, useUser } from '../session'
import { Card, ErrorNote, SafetyBadge, SeverityBadge, Spinner, button, cx, input } from '../ui'

function CloseOut({ wo, onClose }: { wo: WorkOrder; onClose: () => void }) {
  const qc = useQueryClient()
  const [notes, setNotes] = useState('')
  const close = useMutation({
    mutationFn: () => api.closeOut(wo.wo_id, notes),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['work-orders'] })
      qc.invalidateQueries({ queryKey: ['past-fixes'] })
    },
  })
  const fix: PastFix | undefined = close.data
  return (
    <Card className="flex flex-col gap-4 p-5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="m-0 text-lg font-semibold">Close out <span className="font-mono">{wo.wo_id}</span></h2>
          <p className="mt-1 mb-0 text-sm text-muted">{wo.asset_name} · {wo.symptom}</p>
        </div>
        <button type="button" aria-label="Close panel" className="rounded-md p-1.5 text-muted hover:bg-subtle" onClick={onClose}>
          <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><path d="M6 6l12 12M18 6L6 18" /></svg>
        </button>
      </div>
      {fix ? (
        <div className="flex flex-col gap-2 text-sm">
          <div className="rounded-md bg-success-bg px-3 py-2 font-semibold text-success">Closed. The next report like this will find it as a past fix.</div>
          <div><span className="text-muted">Symptom:</span> {fix.symptom}</div>
          <div><span className="text-muted">Root cause:</span> {fix.root_cause}</div>
          <div><span className="text-muted">Fix:</span> {fix.fix}</div>
          <div><span className="text-muted">Parts:</span> {fix.parts.length ? fix.parts.map((p) => `${p.part_id} ×${p.qty}`).join(', ') : 'none'} · <span className="text-muted">Hours:</span> {fix.hours}</div>
        </div>
      ) : (
        <form className="flex flex-col gap-3" onSubmit={(e) => { e.preventDefault(); close.mutate() }}>
          <label htmlFor="notes" className="text-sm font-semibold">Crew notes</label>
          <textarea id="notes" rows={5} required className={cx(input, 'resize-y')} value={notes} onChange={(e) => setNotes(e.target.value)}
            placeholder="What you found, what worked, parts used and hours, e.g. swapped both motor bearings with the 6309s from stores. Me and Kyle, 2.5 hrs each." />
          <ErrorNote error={close.error} />
          <div className="flex items-center gap-3">
            <button type="submit" className={button.go} disabled={close.isPending || !notes.trim()}>{close.isPending && <Spinner />}Close and save the fix</button>
            <span className="text-sm text-muted">The close-out agent writes the past-fix record.</span>
          </div>
        </form>
      )}
    </Card>
  )
}

export default function WorkOrders() {
  const orders = useQuery({ queryKey: ['work-orders', 'open'], queryFn: () => api.workOrders('open') })
  const [selected, setSelected] = useState<WorkOrder | null>(null)
  const canClose = can(useUser(), 'close_work_order')
  return (
    <div className="flex flex-col gap-5">
      <header>
        <h1 className="m-0 text-2xl font-semibold">Open work orders</h1>
        <p className="mt-1 mb-0 text-sm text-muted">Approved and in-progress orders.{canClose ? ' When the crew is done, close one out with their notes.' : ' The crew closes them out when the work is done.'}</p>
      </header>
      <ErrorNote error={orders.error} />
      <div className="flex flex-wrap items-start gap-5">
        <Card className="min-w-0 flex-[999_1_560px] overflow-x-auto">
          <table className="w-full min-w-[760px] border-collapse text-sm">
            <thead>
              <tr className="bg-canvas text-left text-xs font-semibold text-muted">
                {['Order', 'Priority', 'Machine', 'Symptom', 'Crew', ''].map((h) => <th key={h} className="border-b border-line-muted px-3.5 py-3">{h}</th>)}
              </tr>
            </thead>
            <tbody>
              {orders.isPending && <tr><td colSpan={6} className="px-3.5 py-10 text-center text-muted"><Spinner className="mr-2 inline" />Loading</td></tr>}
              {orders.data?.length === 0 && <tr><td colSpan={6} className="px-3.5 py-10 text-center text-muted">No open orders.</td></tr>}
              {orders.data?.map((wo) => (
                <tr key={wo.wo_id} className={cx('align-top', selected?.wo_id === wo.wo_id && 'bg-accent-bg/40')}>
                  <td className="border-b border-line-muted px-3.5 py-3 font-mono whitespace-nowrap">{wo.wo_id}<div className="font-sans text-xs text-muted">{wo.status.replace('_', ' ')}</div></td>
                  <td className="border-b border-line-muted px-3.5 py-3"><span className="inline-flex gap-1"><SeverityBadge severity={wo.priority} />{wo.safety_flag && <SafetyBadge />}</span></td>
                  <td className="border-b border-line-muted px-3.5 py-3"><div className="font-medium">{wo.asset_name}</div><div className="text-xs text-muted">{MILLS[wo.mill]}</div></td>
                  <td className="border-b border-line-muted px-3.5 py-3">{wo.symptom}</td>
                  <td className="border-b border-line-muted px-3.5 py-3 font-mono text-xs whitespace-nowrap">{wo.crew_id}</td>
                  <td className="border-b border-line-muted px-3.5 py-3">
                    {canClose && <button type="button" className="whitespace-nowrap rounded-md border border-line px-2.5 py-1 text-[13px] font-semibold hover:bg-subtle" onClick={() => setSelected(wo)}>Close out</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
        {selected && <div className="flex-[1_1_360px]"><CloseOut key={selected.wo_id} wo={selected} onClose={() => setSelected(null)} /></div>}
      </div>
    </div>
  )
}
