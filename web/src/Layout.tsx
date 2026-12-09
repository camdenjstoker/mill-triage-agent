import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, Outlet, useLocation } from 'react-router'
import { ApiError, api, isBusy, setPasscode } from './api'
import { button, cx, input } from './ui'
import { ThemeSwitch } from './theme'

export function useRuns() {
  return useQuery({
    queryKey: ['runs'],
    queryFn: api.runs,
    // Poll fast while the agent works, slowly otherwise (other people's actions)
    refetchInterval: (q) => (q.state.data?.some((r) => isBusy(r.status)) ? 2000 : 15000),
  })
}

function NavItem({ to, label, count, tone }: { to: string; label: string; count?: number; tone?: string }) {
  // Active when path and ?filter match exactly, so the queue's filters light up their own item
  const loc = useLocation()
  const active = loc.pathname + loc.search === to || (to !== '/' && !to.includes('?') && loc.pathname.startsWith(to))
  return (
    <Link
      to={to}
      aria-current={active ? 'page' : undefined}
      className={cx(
        'flex items-center justify-between rounded-md px-2.5 py-2 text-sm text-fg no-underline hover:bg-subtle',
        active && 'bg-subtle font-semibold',
      )}
    >
      {label}
      {count ? <span className={cx('rounded-full px-2 py-px text-xs', tone ?? 'bg-line')}>{count}</span> : null}
    </Link>
  )
}

function PasscodeGate() {
  const [value, setValue] = useState('')
  const qc = useQueryClient()
  return (
    <form
      className="mx-auto mt-24 flex max-w-sm flex-col gap-3 rounded-lg border border-line bg-surface p-6"
      onSubmit={(e) => { e.preventDefault(); setPasscode(value); qc.invalidateQueries() }}
    >
      <h1 className="m-0 text-xl font-semibold">Demo passcode</h1>
      <p className="m-0 text-sm text-muted">This demo runs real AI models, so it is behind a passcode.</p>
      <label htmlFor="passcode" className="text-sm font-semibold">Passcode</label>
      <input id="passcode" type="password" className={input} value={value} onChange={(e) => setValue(e.target.value)} autoFocus />
      <button type="submit" className={button.primary}>Continue</button>
    </form>
  )
}

function ResetDemo() {
  const qc = useQueryClient()
  const [sure, setSure] = useState(false)
  const reset = useMutation({
    mutationFn: api.reset,
    onSuccess: () => { setSure(false); qc.invalidateQueries() },
  })
  if (!sure)
    return <button type="button" className="h-8 rounded-md border border-line bg-surface text-xs text-fg hover:bg-subtle" onClick={() => setSure(true)}>Reset demo data</button>
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-xs text-fg">Delete every run and go back to the seed data?</span>
      <div className="flex gap-1.5">
        <button type="button" className="h-8 flex-1 rounded-md bg-danger-solid text-xs font-semibold text-on-danger disabled:opacity-50" disabled={reset.isPending} onClick={() => reset.mutate()}>
          {reset.isPending ? 'Resetting' : 'Reset'}
        </button>
        <button type="button" className="h-8 flex-1 rounded-md border border-line bg-surface text-xs" onClick={() => setSure(false)}>Cancel</button>
      </div>
    </div>
  )
}

export default function Layout() {
  const runs = useRuns()
  const health = useQuery({ queryKey: ['health'], queryFn: api.health, staleTime: Infinity })
  const locked = runs.error instanceof ApiError && runs.error.status === 401
  const list = runs.data ?? []
  const approvals = list.filter((r) => r.waiting_for === 'supervisor_review').length
  const engineer = list.filter((r) => r.waiting_for === 'engineer_pick').length

  return (
    <div className="flex min-h-screen flex-wrap">
      <nav aria-label="Main" className="flex flex-[1_1_220px] flex-col gap-6 border-r border-line bg-surface px-4 py-5 md:max-w-[260px]">
        <Link to="/" className="flex items-center gap-2.5 text-fg no-underline">
          <span className="flex size-8 items-center justify-center rounded-lg bg-fg text-canvas">
            <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z" /></svg>
          </span>
          <span>
            <span className="block text-[15px] font-bold">Mill Triage</span>
            <span className="block text-xs text-muted">Demo · both mills</span>
          </span>
        </Link>
        <Link to="/new" className="flex h-10 items-center justify-center gap-2 rounded-md bg-go text-sm font-semibold text-on-go no-underline hover:brightness-95">
          <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round"><path d="M12 5v14M5 12h14" /></svg>
          New report
        </Link>
        <div className="flex flex-col gap-0.5">
          <NavItem to="/" label="Work queue" count={list.length} />
          <NavItem to="/?filter=approvals" label="Approvals" count={approvals} tone="bg-warn-bg text-warn" />
          <NavItem to="/?filter=engineer" label="Engineer review" count={engineer} tone="bg-accent-bg text-accent-strong" />
          <NavItem to="/?filter=paged" label="Paged (P1)" />
          <NavItem to="/?filter=routed" label="Routed to a crew" />
          <NavItem to="/work-orders" label="Open work orders" />
          <NavItem to="/past-fixes" label="Past fixes" />
          <NavItem to="/scorecard" label="Scorecard" />
        </div>
        <div className="mt-auto flex flex-col gap-2 border-t border-line pt-4 text-xs text-muted">
          <div>Model: <span className="font-mono text-fg">{health.data?.model?.split(':').pop() ?? '…'}</span></div>
          <ThemeSwitch />
          <ResetDemo />
        </div>
      </nav>
      <main className="min-w-0 flex-[999_1_560px] px-8 py-7">
        {locked ? <PasscodeGate /> : <Outlet />}
      </main>
    </div>
  )
}
