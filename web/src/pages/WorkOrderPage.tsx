import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { Link, useParams } from 'react-router'
import type { Part, WorkOrderDetail } from '../api'
import { MILLS, api } from '../api'
import { can, useUser } from '../session'
import { Card, ErrorNote, SafetyBadge, SeverityBadge, Spinner, button, cx, input } from '../ui'

const money = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })
export const usd = (n: number | null | undefined) => (n == null ? '—' : money.format(n))

const STATUS: Record<WorkOrderDetail['status'], { label: string; cls: string }> = {
  approved: { label: 'Approved, not started', cls: 'bg-accent-bg text-accent-strong' },
  in_progress: { label: 'In progress', cls: 'bg-warn-bg text-warn' },
  closed: { label: 'Closed', cls: 'bg-success-bg text-success' },
}

// A focused number box changes value on the scroll wheel: blur it so scrolling
// the page never edits a quantity or price by accident.
const noWheel = (e: React.WheelEvent<HTMLInputElement>) => e.currentTarget.blur()

const th = 'border-b border-line-muted px-3 py-2.5 text-left text-xs font-semibold text-muted'
const td = 'border-b border-line-muted px-3 py-2.5 align-top'

function Section({ id, title, note, children }: { id?: string; title: string; note?: string; children: React.ReactNode }) {
  return (
    <Card id={id} className="flex scroll-mt-4 flex-col gap-3 p-5">
      <div>
        <h2 className="m-0 text-base font-semibold">{title}</h2>
        {note && <p className="mt-0.5 mb-0 text-xs text-muted">{note}</p>}
      </div>
      {children}
    </Card>
  )
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-4 border-b border-line-muted py-2 text-sm last:border-0">
      <span className="text-muted">{label}</span>
      <span className="text-right">{children}</span>
    </div>
  )
}

/** Parts on the order: planned (open) or used (closed), with storeroom and price. */
function PartsTable({ wo }: { wo: WorkOrderDetail }) {
  const closed = wo.status === 'closed'
  if (!wo.parts.length && !wo.other_costs.length)
    return <p className="m-0 text-sm text-muted">{closed ? 'No parts recorded.' : 'No parts on the plan.'}</p>
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[560px] border-collapse text-sm">
        <thead><tr>
          <th className={th}>Part</th><th className={th}>Storeroom</th>
          {!closed && <th className={cx(th, 'text-right')}>On hand</th>}
          <th className={cx(th, 'text-right')}>Qty</th><th className={cx(th, 'text-right')}>Unit</th><th className={cx(th, 'text-right')}>Total</th>
        </tr></thead>
        <tbody>
          {wo.parts.map((p) => (
            <tr key={p.part_id}>
              <td className={td}><div>{p.description}</div><div className="font-mono text-xs text-muted">{p.part_id}</div></td>
              <td className={cx(td, 'font-mono text-xs whitespace-nowrap')}>{p.storeroom_location}</td>
              {!closed && <td className={cx(td, 'text-right', p.qty_on_hand < p.qty && 'font-semibold text-danger')}>{p.qty_on_hand}</td>}
              <td className={cx(td, 'text-right')}>{p.qty}</td>
              <td className={cx(td, 'text-right')}>{usd(p.unit_cost)}</td>
              <td className={cx(td, 'text-right font-medium')}>{usd(p.line_total)}</td>
            </tr>
          ))}
          {wo.other_costs.map((c, i) => (
            <tr key={`o${i}`}>
              <td className={td} colSpan={closed ? 4 : 5}>{c.description} <span className="text-xs text-muted">(other cost)</span></td>
              <td className={cx(td, 'text-right font-medium')}>{usd(c.amount)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <td colSpan={closed ? 4 : 5} className="px-3 pt-3 text-right font-semibold">{closed ? 'Total cost' : 'Estimated parts cost'}</td>
            <td className="px-3 pt-3 text-right font-semibold">{usd(wo.costs.total)}</td>
          </tr>
          {wo.costs.missing_prices > 0 && (
            <tr><td colSpan={6} className="px-3 pt-1 text-right text-xs text-muted">{wo.costs.missing_prices} part(s) have no price and are not in the total.</td></tr>
          )}
        </tfoot>
      </table>
    </div>
  )
}

interface Line { part_id: string; qty: string; unit_cost: string }
interface Extra { description: string; amount: string }

/** The crew's close-out: what was done, hours, parts used with prices, other costs. */
function CloseOutForm({ wo }: { wo: WorkOrderDetail }) {
  const qc = useQueryClient()
  const catalog = useQuery({ queryKey: ['parts', wo.asset.mill], queryFn: () => api.parts(wo.asset.mill), staleTime: 60_000 })
  const byId = useMemo(() => new Map((catalog.data ?? []).map((p) => [p.part_id, p])), [catalog.data])
  const [notes, setNotes] = useState('')
  const [planDone, setPlanDone] = useState(false)
  const hasPlan = !!wo.plan?.steps.length
  const [hours, setHours] = useState('')
  // Nothing to take the hours from: no notes to read and no estimate on the plan
  const needHours = planDone && !notes.trim() && !wo.plan?.est_hours && !hours
  // Start from the planned parts: the crew fixes the quantities to what they used.
  const [lines, setLines] = useState<Line[]>(wo.parts.map((p) => ({ part_id: p.part_id, qty: String(p.qty), unit_cost: '' })))
  const [extras, setExtras] = useState<Extra[]>([])
  const [adding, setAdding] = useState('')

  const priceOf = (l: Line) => (l.unit_cost.trim() !== '' ? Number(l.unit_cost) : byId.get(l.part_id)?.unit_cost ?? null)
  const partsTotal = lines.reduce((sum, l) => sum + (Number(l.qty) || 0) * (priceOf(l) ?? 0), 0)
  const otherTotal = extras.reduce((sum, e) => sum + (Number(e.amount) || 0), 0)
  const setLine = (i: number, patch: Partial<Line>) => setLines((ls) => ls.map((l, j) => (j === i ? { ...l, ...patch } : l)))
  const setExtra = (i: number, patch: Partial<Extra>) => setExtras((es) => es.map((e, j) => (j === i ? { ...e, ...patch } : e)))

  const close = useMutation({
    mutationFn: () => api.closeOut(wo.wo_id, {
      notes,
      plan_finished: planDone,
      hours: hours ? Number(hours) : null,
      // No lines = let the close-out agent pick the parts out of the notes.
      parts: lines.length ? lines.map((l) => ({ part_id: l.part_id, qty: Number(l.qty), unit_cost: l.unit_cost.trim() === '' ? null : Number(l.unit_cost) })) : notes.trim() ? null : [],
      other_costs: extras.filter((e) => e.description.trim()).map((e) => ({ description: e.description.trim(), amount: Number(e.amount) || 0 })),
    }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['work-order', wo.wo_id] })
      qc.invalidateQueries({ queryKey: ['work-orders'] })
      qc.invalidateQueries({ queryKey: ['runs'] })
      qc.invalidateQueries({ queryKey: ['run'] })
      qc.invalidateQueries({ queryKey: ['past-fixes'] })
      window.scrollTo(0, 0)  // the summary is the first section now
    },
  })
  const badLine = lines.some((l) => !(Number(l.qty) > 0) || (l.unit_cost.trim() !== '' && !(Number(l.unit_cost) >= 0)))
  const available = (catalog.data ?? []).filter((p) => !lines.some((l) => l.part_id === p.part_id))

  return (
    <Section id="close-out" title="Close out" note="Add a note, or just tick that the plan was finished. The agent writes the summary and adds it to Past fixes.">
      <form className="flex flex-col gap-5" onSubmit={(e) => { e.preventDefault(); close.mutate() }}>
        {hasPlan ? (
          <label className={cx('flex cursor-pointer items-start gap-3 rounded-lg border p-4', planDone ? 'border-accent bg-accent-bg/40' : 'border-line hover:border-accent/60')}>
            <input type="checkbox" className="mt-0.5 size-4 accent-accent" checked={planDone} onChange={(e) => setPlanDone(e.target.checked)} />
            <span className="text-sm"><span className="font-semibold">The plan was finished as written</span>
              <span className="block text-muted">Notes are optional. Add one if you found or did something different.</span></span>
          </label>
        ) : <p className="m-0 text-sm text-muted">This order has no saved plan, so add a short note on what was done.</p>}

        <div className="flex flex-col gap-1.5">
          <label htmlFor="notes" className="text-sm font-semibold">What was done {planDone && <span className="font-normal text-muted">(optional)</span>}</label>
          <textarea id="notes" rows={planDone ? 3 : 5} required={!planDone} maxLength={4000} className={cx(input, 'resize-y')} value={notes} onChange={(e) => setNotes(e.target.value)}
            placeholder="What you found, what you did, what worked. e.g. Inboard bearing was spalled, oil line plugged. Replaced bearing, flushed the line, checked flow at 0.5 L/min." />
        </div>

        <div className="flex max-w-xs flex-col gap-1.5">
          <label htmlFor="hours" className="text-sm font-semibold">Labour hours <span className="font-normal text-muted">(all techs together)</span></label>
          <input id="hours" type="number" onWheel={noWheel} min="0.25" step="0.25" inputMode="decimal" className={input} value={hours} onChange={(e) => setHours(e.target.value)} placeholder={planDone && wo.plan?.est_hours ? `${wo.plan.est_hours} (plan estimate)` : 'e.g. 6'} />
          {needHours && <span className="text-xs text-warn">This plan has no estimate, so enter the hours.</span>}
        </div>

        <fieldset className="m-0 flex flex-col gap-2 border-0 p-0">
          <legend className="mb-1 p-0 text-sm font-semibold">Parts used</legend>
          <p className="m-0 text-xs text-muted">Started from the plan. Fix the quantities, remove what you didn't use, add what you did. Leave the price blank to use the storeroom price.</p>
          {lines.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[560px] border-collapse text-sm">
                <thead><tr>
                  <th className={th}>Part</th><th className={cx(th, 'w-20')}>Qty</th><th className={cx(th, 'w-32')}>Unit price</th><th className={cx(th, 'text-right')}>Total</th><th className={cx(th, 'w-10')}><span className="sr-only">Remove</span></th>
                </tr></thead>
                <tbody>
                  {lines.map((l, i) => {
                    const part: Part | undefined = byId.get(l.part_id)
                    const price = priceOf(l)
                    return (
                      <tr key={l.part_id}>
                        <td className={td}>
                          <div>{part?.description ?? l.part_id}</div>
                          <div className="font-mono text-xs text-muted">{l.part_id}{part && ` · ${part.storeroom_location}`}</div>
                        </td>
                        <td className={td}>
                          <label className="sr-only" htmlFor={`qty-${i}`}>Quantity of {l.part_id}</label>
                          <input id={`qty-${i}`} type="number" onWheel={noWheel} min="1" step="1" className={cx(input, 'px-2 py-1')} value={l.qty} onChange={(e) => setLine(i, { qty: e.target.value })} />
                        </td>
                        <td className={td}>
                          <label className="sr-only" htmlFor={`cost-${i}`}>Unit price of {l.part_id}</label>
                          <input id={`cost-${i}`} type="number" onWheel={noWheel} min="0" step="0.01" inputMode="decimal" className={cx(input, 'px-2 py-1')} value={l.unit_cost}
                            placeholder={part?.unit_cost != null ? part.unit_cost.toFixed(2) : 'price'} onChange={(e) => setLine(i, { unit_cost: e.target.value })} />
                        </td>
                        <td className={cx(td, 'text-right font-medium')}>{price == null ? '—' : usd((Number(l.qty) || 0) * price)}</td>
                        <td className={td}>
                          <button type="button" aria-label={`Remove ${l.part_id}`} className="rounded-md p-1 text-muted hover:bg-subtle hover:text-danger" onClick={() => setLines((ls) => ls.filter((_, j) => j !== i))}>
                            <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><path d="M6 6l12 12M18 6L6 18" /></svg>
                          </button>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
          {!lines.length && <p className="m-0 rounded-md bg-subtle px-3 py-2 text-xs text-muted">{notes.trim() || !planDone ? 'No parts listed. The agent will pick any parts out of your notes, or record none.' : 'No parts will be recorded.'}</p>}
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="add-part" className="sr-only">Add a part</label>
            <select id="add-part" className={cx(input, 'w-auto max-w-full')} value={adding} onChange={(e) => setAdding(e.target.value)} disabled={catalog.isPending}>
              <option value="">{catalog.isPending ? 'Loading parts…' : `Add a part from ${MILLS[wo.asset.mill]} stores…`}</option>
              {available.map((p) => <option key={p.part_id} value={p.part_id}>{p.description} ({p.part_id}) · {usd(p.unit_cost)}</option>)}
            </select>
            <button type="button" className={cx(button.plain, 'h-10')} disabled={!adding}
              onClick={() => { setLines((ls) => [...ls, { part_id: adding, qty: '1', unit_cost: '' }]); setAdding('') }}>Add part</button>
          </div>
        </fieldset>

        <fieldset className="m-0 flex flex-col gap-2 border-0 p-0">
          <legend className="mb-1 p-0 text-sm font-semibold">Other costs <span className="font-normal text-muted">(optional)</span></legend>
          <p className="m-0 text-xs text-muted">Anything not from stores: a vendor part, a rental, an outside service.</p>
          {extras.map((e, i) => (
            <div key={i} className="grid grid-cols-[minmax(0,1fr)_8rem_auto] items-center gap-2">
              <label className="sr-only" htmlFor={`extra-d-${i}`}>Description</label>
              <input id={`extra-d-${i}`} className={input} placeholder="e.g. Rush-shipped seal from vendor" maxLength={200} value={e.description} onChange={(ev) => setExtra(i, { description: ev.target.value })} />
              <label className="sr-only" htmlFor={`extra-a-${i}`}>Amount</label>
              <input id={`extra-a-${i}`} type="number" onWheel={noWheel} min="0" step="0.01" inputMode="decimal" className={input} placeholder="Amount" value={e.amount} onChange={(ev) => setExtra(i, { amount: ev.target.value })} />
              <button type="button" aria-label="Remove cost" className="rounded-md p-1 text-muted hover:bg-subtle hover:text-danger" onClick={() => setExtras((es) => es.filter((_, j) => j !== i))}>
                <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><path d="M6 6l12 12M18 6L6 18" /></svg>
              </button>
            </div>
          ))}
          <div><button type="button" className="text-sm font-semibold text-accent hover:underline" onClick={() => setExtras((es) => [...es, { description: '', amount: '' }])}>+ Add a cost</button></div>
        </fieldset>

        <div className="flex flex-col gap-1 rounded-lg bg-subtle px-4 py-3 text-sm">
          <div className="flex justify-between"><span className="text-muted">Parts</span><span>{usd(partsTotal)}</span></div>
          <div className="flex justify-between"><span className="text-muted">Other costs</span><span>{usd(otherTotal)}</span></div>
          <div className="flex justify-between border-t border-line pt-1 font-semibold"><span>Estimated total</span><span>{usd(partsTotal + otherTotal)}</span></div>
        </div>

        <ErrorNote error={close.error} />
        <div className="flex flex-wrap items-center gap-3">
          <button type="submit" className={button.go} disabled={close.isPending || (!notes.trim() && !planDone) || needHours || badLine}>
            {close.isPending && <Spinner />}{close.isPending ? 'Writing the past fix…' : 'Close work order'}
          </button>
          <span className="text-xs text-muted">Takes a few seconds: the agent writes the record.</span>
        </div>
      </form>
    </Section>
  )
}

export default function WorkOrderPage() {
  const { id = '' } = useParams()
  const user = useUser()
  const mayClose = can(user, 'close_work_order')
  const q = useQuery({ queryKey: ['work-order', id], queryFn: () => api.workOrder(id) })
  const wo = q.data

  return (
    <div className="flex flex-col gap-5">
      <div className="text-sm text-muted">
        <Link to={wo?.status === 'closed' ? '/work-orders?status=closed' : '/work-orders'} className="text-accent hover:underline">
          {wo?.status === 'closed' ? 'Closed work orders' : 'Open work orders'}
        </Link> / <span className="font-mono">{id}</span>
      </div>
      <ErrorNote error={q.error} />
      {q.isPending && <div className="flex items-center gap-2 text-muted"><Spinner />Loading</div>}
      {wo && (
        <>
          <header className="flex flex-col gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-sm font-semibold">{wo.wo_id}</span>
              <SeverityBadge severity={wo.priority} />
              {wo.safety_flag && <SafetyBadge />}
              <span className={cx('rounded-full px-2 py-0.5 text-xs font-semibold', STATUS[wo.status].cls)}>{STATUS[wo.status].label}</span>
            </div>
            <h1 className="m-0 text-2xl font-semibold">{wo.title ?? wo.symptom}</h1>
            <p className="m-0 text-sm text-muted">{wo.asset.name} · {wo.asset.area} · {MILLS[wo.asset.mill]}</p>
            {wo.status !== 'closed' && (mayClose
              ? <div><button type="button" className={button.go} onClick={() => {
                  document.getElementById('close-out')?.scrollIntoView({ behavior: 'smooth' })
                  document.getElementById('notes')?.focus({ preventScroll: true })
                }}>Close out this order</button></div>
              : <p className="m-0 text-sm">You're signed in as {user?.role_label}. To close this order, switch to Maintenance crew or Supervisor.</p>)}
          </header>

          <div className="flex flex-wrap items-start gap-5">
            <div className="flex min-w-0 flex-[999_1_560px] flex-col gap-5">
              {wo.closeout && (
                <Section title="Close-out summary" note={[wo.closeout.closed_by && `Closed by ${wo.closeout.closed_by}`, wo.closeout.closed_at].filter(Boolean).join(' · ')}>
                  <div className="flex flex-col gap-2 text-sm">
                    {wo.closeout.root_cause && <div><span className="text-muted">Root cause:</span> {wo.closeout.root_cause}</div>}
                    {wo.closeout.fix && <div><span className="text-muted">What was done:</span> {wo.closeout.fix}</div>}
                    {wo.closeout.hours != null && <div><span className="text-muted">Labour:</span> {wo.closeout.hours} h</div>}
                    {wo.closeout.notes && (
                      <details className="text-sm">
                        <summary className="cursor-pointer text-accent">The crew's own notes</summary>
                        <p className="mt-2 mb-0 whitespace-pre-wrap text-muted">{wo.closeout.notes}</p>
                      </details>
                    )}
                  </div>
                </Section>
              )}

              <Section title="The problem">
                <p className="m-0 text-sm">{wo.symptom}</p>
                {wo.report?.description && wo.report.description !== wo.symptom && (
                  <blockquote className="m-0 border-l-2 border-line pl-3 text-sm text-muted">
                    “{wo.report.description}”{wo.report.reporter && <> — {wo.report.reporter}</>}
                  </blockquote>
                )}
                {wo.plan?.likely_cause && <p className="m-0 text-sm"><span className="text-muted">Likely cause:</span> {wo.plan.likely_cause}</p>}
              </Section>

              {wo.plan && (
                <Section title="The plan" note={[wo.plan.sent_by ? `Sent by ${wo.plan.sent_by}.` : 'Approved by a supervisor.', wo.plan.est_hours && `Estimated ${wo.plan.est_hours} h.`].filter(Boolean).join(' ')}>
                  {(wo.plan.loto_required || wo.plan.permits.length > 0) && (
                    <div className="flex flex-wrap gap-2 rounded-md bg-danger-bg px-3 py-2 text-sm font-semibold text-danger">
                      {wo.plan.loto_required && <span>Lockout / tagout required</span>}
                      {wo.plan.permits.length > 0 && <span>Permits: {wo.plan.permits.join(', ')}</span>}
                    </div>
                  )}
                  <ol className="m-0 flex list-decimal flex-col gap-1.5 pl-5 text-sm">{wo.plan.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
                </Section>
              )}

              <Section title={wo.status === 'closed' ? 'Parts used and cost' : 'Parts on the plan'}
                note={wo.status === 'closed' ? undefined : 'Storeroom prices. Red on hand means not enough in stock.'}>
                <PartsTable wo={wo} />
              </Section>

              {wo.status !== 'closed' && mayClose && <CloseOutForm key={wo.wo_id} wo={wo} />}
            </div>

            <div className="flex flex-[1_1_280px] flex-col gap-5">
              <Section title="Details">
                <div>
                  <Row label="Machine"><span className="font-mono text-xs">{wo.asset.asset_id}</span></Row>
                  <Row label="Criticality">{wo.asset.criticality}</Row>
                  <Row label="Crew"><span className="font-mono text-xs">{wo.crew.crew_id}</span> · {wo.crew.trade.replace('_', ' ')}</Row>
                  <Row label="Channel">{wo.crew.channel}</Row>
                  <Row label="CMMS queue"><span className="font-mono text-xs">{wo.crew.cmms_queue}</span></Row>
                  <Row label="On-call supervisor">{wo.crew.on_call_supervisor}</Row>
                  <Row label="Reported">{wo.reported_at.replace('T', ' ').slice(0, 16)}</Row>
                  {wo.closeout?.closed_at && <Row label="Closed">{wo.closeout.closed_at}</Row>}
                </div>
                {wo.report && (
                  <Link to={`/runs/${encodeURIComponent(wo.report.thread_id)}`} className="text-sm font-semibold text-accent hover:underline">
                    Open report {wo.report.report_id} →
                  </Link>
                )}
              </Section>
            </div>
          </div>
        </>
      )}
    </div>
  )
}
