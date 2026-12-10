import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useParams } from 'react-router'
import type { Draft, Option, RunState, RunView, Step, TraceItem } from '../api'
import { MILLS, api, isBusy } from '../api'
import type { Action } from '../session'
import { can, useUser } from '../session'
import { Card, ErrorNote, RunStatus, SafetyBadge, SeverityBadge, Spinner, Who, button, cx, input } from '../ui'

/** Shown to roles that may not answer this step: who it is waiting for. */
function WaitingOn({ who, action, children }: { who: string; action: Action; children: React.ReactNode }) {
  const user = useUser()
  if (can(user, action)) return <>{children}</>
  return (
    <Card className="flex flex-col gap-1 p-6 text-sm">
      <div className="font-semibold">Waiting for {who}</div>
      <div className="text-muted">Signed in as {user?.role_label}, you can follow this report; {who} makes this decision.</div>
    </Card>
  )
}

function stepDetail(step: Step, s: RunState): string {
  switch (step.key) {
    case 'intake':
      if (s.intake_status === 'not_found') return s.why ?? 'Asset not found.'
      if (s.intake_status === 'duplicate') return `Same problem as open order ${s.duplicate_of}. ${s.intake_reason ?? ''}`
      return s.report ? `Asset found. ${s.intake_reason ?? ''}` : ''
    case 'classify':
      return s.triage ? `${s.triage.severity}${s.triage.safety_flag ? ', safety flag' : ''}. ${s.triage.reason}` : ''
    case 'gate': {
      if (!s.gate) return ''
      const rules = s.gate.rules.map((r) => `${r.rule_id} ${r.hazard}`).join('; ')
      if (s.outcome === 'paged') return `Emergency: ${s.why}`
      return s.gate.safety_risk ? `Safety risk: ${rules}. Not an emergency; controls attached.` : 'No safety risk.'
    }
    case 'search':
      if (s.match_wo_id) return `Picked ${s.match_wo_id}, the same failure${s.match_score != null ? ` (similarity ${s.match_score})` : ''}.`
      if (!s.search_hits) return ''
      // s.why belongs to the latest step once the run moves on, so only show it while it is the search's
      return s.outcome === 'engineer' && !s.drafts?.length && s.why?.includes('no match')
        ? s.why : `No past fix matched (${s.search_hits.length} looked at), so an engineer gets 3 options.`
    case 'options':
      if (!s.options) return ''
      return s.round ? `Round ${s.round + 1}: wrote 3 new options using the supervisor's notes.` : 'Wrote 3 unverified options for an engineer.'
    case 'engineer':
      if (step.state === 'waiting') return s.options ? 'Waiting for an engineer to pick an option or write a plan.' : 'Waiting for an engineer to write the plan.'
      if (step.state !== 'done') return ''
      if (s.engineer_plan) return `${s.engineer_by ?? 'Engineer'} wrote their own plan: ${s.engineer_plan.title}.`
      return `${s.engineer_by ?? 'Engineer'} ${s.engineer_pick == null ? 'will write their own plan' : `picked option ${s.engineer_pick + 1}`}.`
    case 'draft':
      return step.state === 'done' ? 'Crew, parts, stock, source and LOTO checked by code.' : ''
    case 'review': {
      const d = s.decisions ?? []
      if (step.state === 'waiting') return d.length ? `Rejected ${d.filter((x) => x.type === 'reject').length}x so far; new draft waiting.` : 'Waiting for the supervisor.'
      return d.map((x) => (x.type === 'approve' ? `Approved${x.by ? ` by ${x.by}` : ''}` : `Rejected${x.by ? ` by ${x.by}` : ''}: ${x.message}`)).join(' · ')
    }
  }
  return ''
}

function StepIcon({ state }: { state: Step['state'] }) {
  if (state === 'done')
    return (
      <span className="flex size-6 flex-none items-center justify-center rounded-full bg-success text-on-success">
        <svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round"><path d="M5 12l5 5L20 7" /></svg>
      </span>
    )
  if (state === 'running') return <span className="flex size-6 flex-none items-center justify-center text-accent"><Spinner className="size-5" /></span>
  if (state === 'waiting') return <span className="size-6 flex-none rounded-full border-2 border-attention-line bg-surface" />
  return <span className="size-6 flex-none rounded-full border-2 border-line bg-surface" />
}

function Timeline({ run }: { run: RunView }) {
  return (
    <ol className="m-0 flex list-none flex-col p-0">
      {run.steps.map((step, i) => (
        <li key={step.key} className="relative flex gap-3 pb-4">
          {i < run.steps.length - 1 && <span aria-hidden="true" className="absolute top-7 bottom-1 left-3 w-px bg-line" />}
          <StepIcon state={step.state} />
          <div className={cx('text-sm', step.state === 'pending' && 'text-muted')}>
            <div className="font-semibold">{step.label}<Who who={step.who === 'person' ? 'you' : step.who} /></div>
            <div className="mt-0.5 text-muted">{stepDetail(step, run.state)}</div>
          </div>
        </li>
      ))}
    </ol>
  )
}

function PastFixCard({ woId, mill }: { woId: string; mill: RunView['mill'] }) {
  const fixes = useQuery({ queryKey: ['past-fixes', '', mill ?? ''], queryFn: () => api.pastFixes('', mill ?? ''), staleTime: 60000 })
  const fix = fixes.data?.find((f) => f.wo_id === woId)
  return (
    <Card className="flex flex-col gap-2 p-4 text-sm">
      <div className="flex justify-between"><span className="font-semibold">Past fix it follows</span><span className="font-mono text-accent">{woId}</span></div>
      {fix ? (
        <>
          <div className="text-[13px] text-muted">Closed {fix.closed_at?.slice(0, 10)} · {fix.crew_id} · {fix.hours} h</div>
          <div><span className="text-muted">Symptom:</span> {fix.symptom}</div>
          <div><span className="text-muted">Cause:</span> {fix.root_cause}</div>
          <div><span className="text-muted">Fix:</span> {fix.fix}</div>
        </>
      ) : <div className="text-muted">{fixes.isPending ? 'Loading' : 'Not found'}</div>}
    </Card>
  )
}

function Trace({ trace, tokens }: { trace: Record<string, TraceItem[]>; tokens: number }) {
  const agents = Object.entries(trace).filter(([, items]) => items.length)
  if (!agents.length) return null
  return (
    <Card className="p-4 text-sm">
      <div className="mb-2 flex justify-between"><span className="font-semibold">Agent tool calls</span><span className="text-muted">{tokens.toLocaleString()} tokens</span></div>
      {agents.map(([name, items]) => (
        <details key={name} className="border-t border-line-muted py-2">
          <summary className="cursor-pointer font-medium capitalize">{name} <span className="font-normal text-muted">· {items.filter((t) => t.kind === 'tool_call').length} tool calls</span></summary>
          <ol className="mt-2 flex list-none flex-col gap-2 p-0">
            {items.map((t, i) => (
              <li key={i} className="rounded-md bg-canvas p-2">
                {t.kind === 'tool_call' && <><div className="font-mono text-xs font-semibold text-ai">→ {t.name}</div><pre className="m-0 mt-1 overflow-x-auto font-mono text-xs whitespace-pre-wrap">{JSON.stringify(t.args, null, 1)}</pre></>}
                {t.kind === 'tool_result' && <><div className="font-mono text-xs font-semibold text-success">← {t.name}</div><pre className="m-0 mt-1 max-h-40 overflow-auto font-mono text-xs whitespace-pre-wrap">{t.text}</pre></>}
                {t.kind === 'answer' && <div className="text-xs">{t.text}</div>}
              </li>
            ))}
          </ol>
        </details>
      ))}
    </Card>
  )
}

function DraftBody({ draft, controls }: { draft: Draft; controls: string[] }) {
  return (
    <div className="flex flex-col gap-4">
      <h2 className="m-0 text-xl font-semibold">{draft.title}</h2>
      {controls.length > 0 && (
        <div className="flex gap-3 rounded-md border border-safety-line bg-warn-bg px-4 py-3.5 text-warn">
          <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="mt-px flex-none"><path d="M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0zM12 9v4M12 17h.01" /></svg>
          <div className="text-sm text-safety-text"><div className="mb-1 font-bold">Required safety controls, first</div>{controls.join(' · ')}</div>
        </div>
      )}
      <div className="grid grid-cols-2 gap-3 text-[13px] md:grid-cols-4">
        {[['Crew', draft.crew_id], ['Estimate', `${draft.est_hours} h`], ['LOTO', draft.loto_required ? 'Required' : 'Not required'],
          ['Permits', draft.permits.length ? draft.permits.join(', ') : 'None']].map(([k, v]) => (
          <div key={k} className="rounded-md border border-line-muted px-3 py-2.5"><div className="text-muted">{k}</div><div className="mt-0.5 font-semibold">{v}</div></div>
        ))}
      </div>
      <div>
        <div className="mb-1.5 text-[13px] font-semibold text-muted">Problem · likely cause</div>
        <p className="m-0 text-sm leading-relaxed">{draft.problem} {draft.likely_cause}</p>
      </div>
      <div>
        <div className="mb-1.5 text-[13px] font-semibold text-muted">Steps</div>
        <ol className="m-0 pl-5 text-sm leading-7">{draft.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
      </div>
      <div>
        <div className="mb-1.5 text-[13px] font-semibold text-muted">Parts</div>
        {draft.parts.length ? (
          <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
            {draft.parts.map((p) => <li key={p.part_id} className="rounded-md border border-line-muted px-3 py-2 text-sm"><span className="font-mono">{p.part_id}</span> · qty {p.qty}</li>)}
          </ul>
        ) : <div className="text-sm text-muted">No parts</div>}
      </div>
    </div>
  )
}

function useAct(id: string) {
  const qc = useQueryClient()
  return () => { qc.invalidateQueries({ queryKey: ['run', id] }); qc.invalidateQueries({ queryKey: ['runs'] }) }
}

function Review({ run, draft }: { run: RunView; draft: Draft }) {
  const [note, setNote] = useState('')
  const done = useAct(run.thread_id)
  const decide = useMutation({
    mutationFn: (type: 'approve' | 'reject') => api.review(run.thread_id, type, type === 'reject' ? note : undefined),
    onSuccess: done,
  })
  const attempt = run.waiting?.type === 'supervisor_review' ? run.waiting.attempt : 1
  const short = run.waiting?.type === 'supervisor_review' ? run.waiting.short_parts ?? [] : []
  return (
    <Card className="overflow-hidden">
      <div className="flex flex-wrap justify-between gap-2 border-b border-line bg-canvas px-5 py-3.5 text-[13px] text-muted">
        <span><strong className="text-fg">Draft work order</strong> · attempt {attempt}</span>
        <span>Source {draft.source === 'engineer_plan'
          ? <span className="text-fg">own plan by {run.state.engineer_by ?? 'the engineer'}</span>
          : <span className="font-mono text-fg">{draft.source}</span>}</span>
      </div>
      <div className="flex flex-col gap-5 p-5">
        <DraftBody draft={draft} controls={run.state.safety_controls ?? []} />
        {short.length > 0 && (
          <div role="note" className="rounded-md border border-attention-line bg-attention-bg px-4 py-3 text-sm text-attention">
            <div className="font-semibold">Out of stock: {short.join(' · ')}</div>
            <div>Approving saves the work order and tells a planner to order these parts.</div>
          </div>
        )}
        <div className="flex flex-col gap-2.5 border-t border-line pt-5">
          <label htmlFor="note" className="text-[13px] font-semibold">Note for the agent if you reject</label>
          <textarea id="note" rows={2} className={cx(input, 'resize-y')} value={note} onChange={(e) => setNote(e.target.value)}
            placeholder="What should change, e.g. add a check of the guide arm bearings" />
          <ErrorNote error={decide.error} />
          <div className="flex flex-wrap items-center gap-2.5">
            <button type="button" className={button.go} disabled={decide.isPending} onClick={() => decide.mutate('approve')}>Approve and send to {draft.crew_id}</button>
            <button type="button" className={button.danger} disabled={decide.isPending || !note.trim()} onClick={() => decide.mutate('reject')}>Reject and redraft</button>
            <span className="text-[13px] text-muted">{attempt > 1 ? 'Rejecting again sends it back to an engineer with 3 new options.' : 'The agent redrafts with your note.'}</span>
          </div>
        </div>
      </div>
    </Card>
  )
}

/** The engineer's own plan. The agent turns it into a work order for the supervisor. */
function OwnPlan({ run, onCancel }: { run: RunView; onCancel?: () => void }) {
  const done = useAct(run.thread_id)
  const [title, setTitle] = useState('')
  const [cause, setCause] = useState('')
  const [steps, setSteps] = useState('')
  const lines = steps.split('\n').map((l) => l.replace(/^\s*(\d+[.)]|[-*•])\s+/, '').trim()).filter(Boolean)
  const send = useMutation({
    mutationFn: () => api.engineer(run.thread_id, { plan: { title: title.trim(), likely_cause: cause.trim(), steps: lines } }),
    onSuccess: done,
  })
  return (
    <Card className="p-5">
      <form className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); send.mutate() }}>
        <div>
          <h3 className="m-0 text-base font-semibold">Your own plan</h3>
          <p className="mt-1 mb-0 text-sm text-muted">The agent keeps your steps and adds lockout, parts and the crew. A supervisor still approves it.</p>
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor="plan-title" className="text-sm font-semibold">What needs doing</label>
          <input id="plan-title" className={input} required autoFocus maxLength={80} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. Replace the suction strainer on the hydraulic unit" />
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor="plan-cause" className="text-sm font-semibold">Likely cause <span className="font-normal text-muted">(optional)</span></label>
          <input id="plan-cause" className={input} maxLength={500} value={cause} onChange={(e) => setCause(e.target.value)} />
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor="plan-steps" className="text-sm font-semibold">Steps <span className="font-normal text-muted">(one per line)</span></label>
          <textarea id="plan-steps" rows={6} required className={cx(input, 'resize-y')} value={steps} onChange={(e) => setSteps(e.target.value)} />
        </div>
        <ErrorNote error={send.error} />
        <div className="flex flex-wrap items-center gap-2.5">
          <button type="submit" className={button.go} disabled={send.isPending || !title.trim() || !lines.length}>{send.isPending && <Spinner />}Send for drafting</button>
          {onCancel && <button type="button" className={button.plain} onClick={onCancel}>Back to the options</button>}
        </div>
      </form>
    </Card>
  )
}

function Pick({ run, options }: { run: RunView; options: Option[] }) {
  const done = useAct(run.thread_id)
  const [writing, setWriting] = useState(false)
  const pick = useMutation({ mutationFn: (n: number) => api.engineer(run.thread_id, { pick: n }), onSuccess: done })
  const why = run.waiting?.type === 'engineer_pick' ? run.waiting.why : ''
  if (!options.length)
    return (
      <div className="flex flex-col gap-4">
        <Card className="px-5 py-4 text-sm">
          <div className="font-semibold">The supervisor kept rejecting the drafts, so this one needs your plan</div>
          <div className="mt-1 text-muted">{why}</div>
        </Card>
        <OwnPlan run={run} />
      </div>
    )
  if (writing) return <OwnPlan run={run} onCancel={() => setWriting(false)} />
  return (
    <div className="flex flex-col gap-4">
      <Card className="px-5 py-4 text-sm">
        <div className="font-semibold">{run.state.round ? 'The supervisor rejected the draft twice: 3 new options, written with their notes' : 'No past fix matched, so these are unverified'}</div>
        <div className="mt-1 text-muted">Pick the option to draft a work order from, or write your own plan. {why}</div>
      </Card>
      <ErrorNote error={pick.error} />
      {options.map((o, i) => (
        <Card key={i} className="flex flex-col gap-3 p-5">
          <div className="flex items-start justify-between gap-3">
            <h3 className="m-0 text-base font-semibold"><span className="text-muted">Option {i + 1}.</span> {o.title}</h3>
            <button type="button" className={cx(button.primary, 'h-9 flex-none px-4 text-sm')} disabled={pick.isPending} onClick={() => pick.mutate(i)}>Use this option</button>
          </div>
          <p className="m-0 text-sm text-muted">{o.why}</p>
          <ol className="m-0 list-decimal pl-5 text-sm leading-7">{o.steps.map((s, j) => <li key={j}>{s}</li>)}</ol>
        </Card>
      ))}
      <div><button type="button" className={button.plain} disabled={pick.isPending} onClick={() => setWriting(true)}>Write my own plan</button></div>
    </div>
  )
}

/** A paged P1 has no work order until a supervisor says what to do and sends it. */
function SendEmergency({ run }: { run: RunView }) {
  const qc = useQueryClient()
  const [text, setText] = useState('')
  const controls = run.state.gate?.rules.map((r) => r.required_controls) ?? []
  const send = useMutation({
    mutationFn: () => api.sendEmergency(run.thread_id, text),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['run', run.thread_id] })
      qc.invalidateQueries({ queryKey: ['runs'] })
      qc.invalidateQueries({ queryKey: ['work-orders'] })
    },
  })
  return (
    <Card className="p-5">
      <form className="flex flex-col gap-3" onSubmit={(e) => { e.preventDefault(); send.mutate() }}>
        <div>
          <h2 className="m-0 text-base font-semibold">Send to the crew</h2>
          <p className="mt-1 mb-0 text-sm text-muted">Makes a P1 work order for {run.state.asset?.default_crew_id ?? "the machine's crew"}, so they can open it and close it out. No AI writes this one.</p>
        </div>
        {controls.length > 0 && (
          <div className="rounded-md bg-danger-bg px-3 py-2 text-sm text-danger">
            <div className="font-semibold">Safety controls, added as the first steps</div>
            <ul className="m-0 list-disc pl-5">{controls.map((c) => <li key={c}>{c}</li>)}</ul>
          </div>
        )}
        <label htmlFor="instructions" className="text-sm font-semibold">What should the crew do?</label>
        <textarea id="instructions" rows={4} required maxLength={2000} className={cx(input, 'resize-y')} value={text} onChange={(e) => setText(e.target.value)}
          placeholder="One step per line" />
        <ErrorNote error={send.error} />
        <div><button type="submit" className={button.go} disabled={send.isPending || !text.trim()}>{send.isPending && <Spinner />}Send P1 work order</button></div>
      </form>
    </Card>
  )
}

function Outcome({ run }: { run: RunView }) {
  const user = useUser()
  const s = run.state
  const last = s.drafts?.[s.drafts.length - 1]
  return (
    <div className="flex flex-col gap-4">
      <Card className="p-5 text-sm">
        <div className="text-base"><RunStatus run={run} /></div>
        {s.page && <pre className="m-0 mt-3 rounded-md bg-danger-bg p-3 font-mono text-xs whitespace-pre-wrap text-danger">{s.page}</pre>}
        {s.route && <div className="mt-3 text-muted">Posted to <span className="font-mono text-fg">{s.route.cmms_queue}</span> and <span className="font-mono text-fg">{s.route.channel}</span>.</div>}
        {s.route && s.why?.includes('parts to order: ') && (
          <div className="mt-2 font-semibold text-attention">Parts for a planner to order: {s.why.split('parts to order: ')[1]}</div>
        )}
        {run.why && !s.page && !s.route && <div className="mt-2 text-muted">{run.why}</div>}
        {run.wo_id && (
          <Link to={`/work-orders/${encodeURIComponent(run.wo_id)}`} className={cx(button.primary, 'mt-4 no-underline')}>
            {run.wo_status !== 'closed' && can(user, 'close_work_order') ? `Open / close out ${run.wo_id}` : `Open ${run.wo_id}`}
          </Link>
        )}
      </Card>
      {run.outcome === 'paged' && !run.wo_id && can(user, 'review') && <SendEmergency run={run} />}
      {last && <Card className="p-5"><DraftBody draft={last} controls={s.safety_controls ?? []} /></Card>}
    </div>
  )
}

export default function RunPage() {
  const user = useUser()
  const showTrace = !!user && ['engineer', 'supervisor', 'admin'].includes(user.role)
  const { id = '' } = useParams()
  const run = useQuery({
    queryKey: ['run', id],
    queryFn: () => api.run(id),
    refetchInterval: (q) => (q.state.data && isBusy(q.state.data.status) ? 1500 : false),
  })
  if (run.isPending) return <div className="flex items-center gap-2 text-muted"><Spinner />Loading run</div>
  if (run.error) return <ErrorNote error={run.error} />
  const r = run.data
  const s = r.state
  const w = r.waiting

  return (
    <div className="flex flex-col gap-5">
      <div className="text-sm text-muted"><Link to="/" className="text-accent hover:underline">Work queue</Link> / <span className="font-mono">{r.report_id}</span></div>

      <header className="flex flex-wrap items-start justify-between gap-4 border-b border-line pb-5">
        <div className="max-w-3xl">
          <div className="flex flex-wrap items-center gap-2">
            <SeverityBadge severity={s.triage?.severity} />
            {r.safety && <SafetyBadge />}
            {isBusy(r.status) && <span className="inline-flex items-center gap-1.5 rounded-full bg-accent-bg px-2.5 py-0.5 text-[13px] font-semibold text-accent-strong"><Spinner className="size-3.5" />Agent working</span>}
            {w && <span className="rounded-full bg-attention-bg px-2.5 py-0.5 text-[13px] font-semibold text-attention">{w.type === 'engineer_pick' ? 'Waiting for an engineer' : 'Waiting for supervisor approval'}</span>}
          </div>
          <h1 className="mt-2.5 mb-1.5 text-[26px] font-semibold">{r.asset_name ?? s.asset?.name ?? r.asset_id}</h1>
          <p className="m-0 text-[15px] leading-normal">“{r.description}”</p>
          <p className="mt-1.5 mb-0 text-[13px] text-muted">
            {r.reporter} · {r.mill ? MILLS[r.mill] : ''} · <span className="font-mono">{r.asset_id}</span>
            {s.asset && ` · criticality ${s.asset.criticality}`}{s.report?.reporter_says_urgent && ' · ticked Urgent'}
          </p>
        </div>
        <div className="text-right text-[13px] text-muted">Run <span className="font-mono text-fg">{r.thread_id}</span></div>
      </header>

      <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,420px)_minmax(0,1fr)]">
        <section aria-label="Next step" className="min-w-0 xl:order-last">
          {r.status === 'error' && <ErrorNote error={new Error(r.error ?? 'The run failed')} />}
          {isBusy(r.status) && (
            <Card className="flex items-center gap-3 p-6 text-sm text-muted">
              <Spinner className="size-5 text-accent" />
              The agent is working on {r.steps.find((x) => x.state === 'running')?.label.toLowerCase() ?? 'the next step'}. This page updates by itself.
            </Card>
          )}
          {w?.type === 'supervisor_review' && r.status === 'waiting' && (
            <WaitingOn who="a supervisor" action="review"><Review run={r} draft={w.draft} /></WaitingOn>
          )}
          {w?.type === 'engineer_pick' && r.status === 'waiting' && (
            <WaitingOn who="an engineer" action="engineer_pick"><Pick run={r} options={w.options?.options ?? []} /></WaitingOn>
          )}
          {r.status === 'done' && <Outcome run={r} />}
        </section>

        <section aria-label="What the agent did" className="flex max-w-[420px] min-w-0 flex-col gap-3.5">
          <h2 className="m-0 text-base font-semibold">What the agent did</h2>
          <Timeline run={r} />
          {s.match_wo_id && <PastFixCard woId={s.match_wo_id} mill={r.mill} />}
          {showTrace && <Trace trace={r.trace} tokens={r.tokens} />}
        </section>
      </div>
    </div>
  )
}
