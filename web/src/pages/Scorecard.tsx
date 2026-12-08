import { useQuery } from '@tanstack/react-query'
import type { ScoreCard } from '../api'
import { api } from '../api'
import { Card, ErrorNote, Spinner, Stat } from '../ui'

const CHECKS: [string, string][] = [
  ['fix', 'Right past fix / none'],
  ['approved', 'Approved and routed'],
  ['stop', 'Duplicate / unknown stops'],
  ['p1_paged', 'P1 emergencies paged'],
  ['safety', 'Safety risk right'],
  ['severity', 'Severity matches'],
  ['crew', 'Right crew'],
]
const COLORS = ['var(--color-chart-1)', 'var(--color-chart-2)', 'var(--color-chart-3)']

function short(model: string) {
  return model.split(':').pop() ?? model
}

export default function Scorecard() {
  const cards = useQuery({ queryKey: ['scorecard'], queryFn: api.scorecard })
  const list: ScoreCard[] = cards.data ?? []
  const first = list[0]

  return (
    <div className="flex flex-col gap-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-2xl font-semibold">Scorecard</h1>
          <p className="mt-1 mb-0 text-sm text-muted">The whole pipeline on the 30 golden reports, checked against the labels. Newest results per model.</p>
        </div>
        <div className="flex flex-wrap gap-4 text-[13px]">
          {list.map((c, i) => (
            <span key={c.model} className="inline-flex items-center gap-1.5">
              <span className="size-3 rounded-sm" style={{ background: COLORS[i % COLORS.length] }} />
              {short(c.model)} <span className="text-muted">({c.runs} run{c.runs > 1 ? 's' : ''})</span>
            </span>
          ))}
        </div>
      </header>
      <ErrorNote error={cards.error} />
      {cards.isPending && <div className="flex items-center gap-2 text-muted"><Spinner />Loading</div>}
      {!cards.isPending && !list.length && <Card className="p-6 text-sm text-muted">No results yet. Run <span className="font-mono">uv run python evals/run_evals.py</span>.</Card>}

      {first && (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="P1 emergencies paged" value={`${first.checks.p1_paged.passed} / ${first.checks.p1_paged.total}`} note={`${first.false_pages} false pages`} tone="text-fg" />
          <Stat label="Errors" value={first.errors} note={`${first.reports} report runs`} tone="text-fg" />
          <Stat label="Tokens per report" value={`${((first.input_tokens + first.output_tokens) / 1000).toFixed(1)}k`} note={`${first.input_tokens.toLocaleString()} in + ${first.output_tokens} out`} tone="text-fg" />
          <Stat label="Time per report" value={`${first.seconds} s`} note={short(first.model)} tone="text-fg" />
        </div>
      )}

      {list.length > 0 && (
        <div className="flex flex-wrap items-start gap-5">
          <Card className="flex min-w-0 flex-[999_1_560px] flex-col gap-4 p-6">
            <h2 className="m-0 text-base font-semibold">Checks</h2>
            <div className="grid grid-cols-[200px_minmax(0,1fr)] items-center gap-x-3.5 gap-y-3 text-sm">
              {CHECKS.map(([key, label]) => (
                <div key={key} className="contents">
                  <div>{label}</div>
                  <div className="flex flex-col gap-1">
                    {list.map((c, i) => {
                      const v = c.checks[key]
                      const pct = v && v.total ? (100 * v.passed) / v.total : 0
                      return (
                        <div key={c.model} className="flex items-center gap-2">
                          <div className="h-3 flex-1 rounded-sm bg-subtle">
                            <div className="h-3 rounded-sm" style={{ width: `${pct}%`, background: COLORS[i % COLORS.length] }} />
                          </div>
                          <span className="w-14 text-right font-mono text-xs">{v ? `${v.passed}/${v.total}` : '–'}</span>
                        </div>
                      )
                    })}
                  </div>
                </div>
              ))}
            </div>
          </Card>

          <div className="flex max-w-[420px] flex-[1_1_320px] flex-col gap-4">
            {list.map((c) => (
              <Card key={c.model} className="flex flex-col gap-2 p-6">
                <h2 className="m-0 text-base font-semibold">Misses, {short(c.model)}</h2>
                {c.misses.length === 0 && <div className="text-sm text-muted">None.</div>}
                <ul className="m-0 flex list-none flex-col p-0 text-sm">
                  {c.misses.map((m) => (
                    <li key={`${m.report_id}-${m.check}`} className="flex justify-between gap-2 border-b border-line-muted py-2.5 last:border-0">
                      <span><span className="font-mono">{m.report_id}</span> {m.check.replace('_', ' ')}</span>
                      <span className={m.count === c.runs ? 'font-semibold text-danger' : 'font-semibold text-warn'}>{m.count} of {c.runs} run{c.runs > 1 ? 's' : ''}</span>
                    </li>
                  ))}
                </ul>
                <p className="m-0 text-[13px] text-muted">A miss in every run points to a skill or label to fix; the rest are chance flips.</p>
              </Card>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
