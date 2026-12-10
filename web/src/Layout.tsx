import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { Link, Navigate, Outlet, useLocation, useNavigate } from 'react-router'
import type { RunRow } from './api'
import { api, isBusy } from './api'
import type { Role } from './session'
import { ROLE_INFO, can, signOut, useUser } from './session'
import { ThemeSwitch } from './theme'
import { cx } from './ui'

type NavDef = { to: string; label: string; roles: Role[] | 'all'; count?: (runs: RunRow[], name: string) => number; tone?: string }

// Each role's menu, in order. Its first item is its home page.
const NAV: NavDef[] = [
  { to: '/?filter=mine', label: 'My reports', roles: ['operator'], count: (r, n) => r.filter((x) => x.reporter === n).length },
  { to: '/?filter=approvals', label: 'Approvals', roles: ['supervisor'], tone: 'bg-warn-bg text-warn',
    count: (r) => r.filter((x) => x.waiting_for === 'supervisor_review').length },
  { to: '/?filter=engineer', label: 'Engineer review', roles: ['engineer'], tone: 'bg-accent-bg text-accent-strong',
    count: (r) => r.filter((x) => x.waiting_for === 'engineer_pick').length },
  { to: '/work-orders', label: 'Open work orders', roles: ['crew'] },
  { to: '/work-orders?status=closed', label: 'Closed work orders', roles: ['crew'] },
  { to: '/', label: 'Work queue', roles: ['crew', 'engineer', 'supervisor', 'admin'], count: (r) => r.length },
  { to: '/?filter=approvals', label: 'Approvals', roles: ['admin'], tone: 'bg-warn-bg text-warn',
    count: (r) => r.filter((x) => x.waiting_for === 'supervisor_review').length },
  { to: '/?filter=engineer', label: 'Engineer review', roles: ['supervisor', 'admin'], tone: 'bg-accent-bg text-accent-strong',
    count: (r) => r.filter((x) => x.waiting_for === 'engineer_pick').length },
  { to: '/?filter=paged', label: 'Paged (P1)', roles: ['supervisor', 'admin'] },
  { to: '/?filter=routed', label: 'Routed to a crew', roles: ['crew', 'supervisor', 'admin'] },
  { to: '/work-orders', label: 'Open work orders', roles: ['engineer', 'supervisor', 'admin'] },
  { to: '/work-orders?status=closed', label: 'Closed work orders', roles: ['engineer', 'supervisor', 'admin'] },
  { to: '/past-fixes', label: 'Past fixes', roles: ['crew', 'engineer', 'supervisor', 'admin'] },
  { to: '/scorecard', label: 'Scorecard', roles: ['engineer', 'supervisor', 'admin'] },
]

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
  const active = loc.pathname + loc.search === to || (to !== '/' && !to.includes('?') && !loc.search && loc.pathname.startsWith(to))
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

function UserCard() {
  const user = useUser()!
  const navigate = useNavigate()
  const qc = useQueryClient()
  return (
    <div className="flex items-center gap-2.5 rounded-lg border border-line bg-canvas p-2.5">
      <span aria-hidden="true" className="flex size-8 flex-none items-center justify-center rounded-full bg-accent-bg text-sm font-bold text-accent-strong">
        {user.name.slice(0, 1).toUpperCase()}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-semibold text-fg">{user.name}</span>
        <span className="block text-xs text-muted">{user.role_label}</span>
      </span>
      <button type="button" className="rounded-md px-2 py-1 text-xs font-medium text-accent hover:bg-accent-bg"
        onClick={() => { signOut(); qc.clear(); navigate('/login') }}>
        Switch
      </button>
    </div>
  )
}

export default function Layout() {
  const user = useUser()
  if (!user) return <Navigate to="/login" replace />
  return <SignedIn />
}

function SignedIn() {
  const user = useUser()!
  const runs = useRuns()
  const health = useQuery({ queryKey: ['health'], queryFn: api.health, staleTime: Infinity })
  const list = runs.data ?? []
  // A new page starts at its top, not where the last one was scrolled to
  const { pathname } = useLocation()
  useEffect(() => { window.scrollTo(0, 0) }, [pathname])
  const nav = NAV.filter((n) => n.roles === 'all' || n.roles.includes(user.role))

  return (
    <div className="flex min-h-screen flex-wrap">
      <nav aria-label="Main" className="flex flex-[1_1_220px] flex-col gap-6 border-r border-line bg-surface px-4 py-5 md:max-w-[260px]">
        <Link to={ROLE_INFO[user.role].home} className="flex items-center gap-2.5 text-fg no-underline">
          <span className="flex size-8 items-center justify-center rounded-lg bg-fg text-canvas">
            <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z" /></svg>
          </span>
          <span>
            <span className="block text-[15px] font-bold">Mill Triage</span>
            <span className="block text-xs text-muted">Demo · both mills</span>
          </span>
        </Link>
        {can(user, 'submit_report') && (
          <Link to="/new" className="flex h-10 items-center justify-center gap-2 rounded-md bg-go text-sm font-semibold text-on-go no-underline hover:brightness-95">
            <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round"><path d="M12 5v14M5 12h14" /></svg>
            New report
          </Link>
        )}
        <div className="flex flex-col gap-0.5">
          {nav.map((n) => <NavItem key={n.to + n.label} to={n.to} label={n.label} count={n.count?.(list, user.name)} tone={n.tone} />)}
        </div>
        <div className="mt-auto flex flex-col gap-2 border-t border-line pt-4 text-xs text-muted">
          <UserCard />
          {user.role === 'admin' && <div>Model: <span className="font-mono text-fg">{health.data?.model?.split(':').pop() ?? '…'}</span></div>}
          <ThemeSwitch />
          {can(user, 'reset_demo') && <ResetDemo />}
        </div>
      </nav>
      <main className="min-w-0 flex-[999_1_560px] px-8 py-7">
        <Outlet />
      </main>
    </div>
  )
}
