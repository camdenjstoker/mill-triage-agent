import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'
import type { Mill } from '../api'
import { MILLS, api } from '../api'
import { Card, ErrorNote, Spinner, button, input } from '../ui'

export default function PastFixes() {
  const [draft, setDraft] = useState('')
  const [q, setQ] = useState('')
  const [mill, setMill] = useState<Mill | ''>('')
  const fixes = useQuery({ queryKey: ['past-fixes', q, mill], queryFn: () => api.pastFixes(q, mill) })

  return (
    <div className="flex flex-col gap-5">
      <header>
        <h1 className="m-0 text-2xl font-semibold">Past fixes</h1>
        <p className="mt-1 mb-0 text-sm text-muted">Closed work orders: what the search agent looks through. Search the way a reporter would describe it.</p>
      </header>
      <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); setQ(draft.trim()) }}>
        <label htmlFor="q" className="sr-only">Describe the problem</label>
        <input id="q" className={`${input} max-w-xl flex-1`} placeholder="e.g. fan shaking and the motor is growling" value={draft} onChange={(e) => setDraft(e.target.value)} />
        <label htmlFor="mill" className="sr-only">Mill</label>
        <select id="mill" className={`${input} w-auto`} value={mill} onChange={(e) => setMill(e.target.value as Mill | '')}>
          <option value="">Both mills</option>
          {(Object.keys(MILLS) as Mill[]).map((m) => <option key={m} value={m}>{MILLS[m]}</option>)}
        </select>
        <button type="submit" className={`${button.primary} h-10`}>Search</button>
        {q && <button type="button" className={`${button.plain} h-10`} onClick={() => { setQ(''); setDraft('') }}>Show all</button>}
      </form>
      <ErrorNote error={fixes.error} />
      {fixes.isPending && <div className="flex items-center gap-2 text-muted"><Spinner />Loading</div>}
      <div className="grid gap-3 md:grid-cols-2">
        {fixes.data?.map((f) => (
          <Card key={f.wo_id} className="flex flex-col gap-1.5 p-4 text-sm">
            <div className="flex items-center justify-between gap-2">
              <Link to={`/work-orders/${encodeURIComponent(f.wo_id)}`} className="font-mono font-semibold text-accent hover:underline">{f.wo_id}</Link>
              {f.score != null
                ? <span className="rounded-full bg-accent-bg px-2 py-0.5 text-xs font-semibold text-accent-strong">similarity {f.score}</span>
                : <span className="text-xs text-muted">{f.closed_at?.slice(0, 10)}</span>}
            </div>
            <div className="text-xs text-muted">{f.asset_name ?? f.asset_id}{f.crew_id ? ` · ${f.crew_id}` : ''}{f.hours ? ` · ${f.hours} h` : ''}</div>
            <div><span className="text-muted">Symptom:</span> {f.symptom}</div>
            <div><span className="text-muted">Cause:</span> {f.root_cause ?? f.cause}</div>
            <div><span className="text-muted">Fix:</span> {f.fix}</div>
            <Link to={`/work-orders/${encodeURIComponent(f.wo_id)}`} className="mt-auto pt-1 font-semibold text-accent hover:underline">Open full summary →</Link>
          </Card>
        ))}
      </div>
    </div>
  )
}
