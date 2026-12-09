import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router'
import { api } from '../api'
import type { Role } from '../session'
import { ROLE_INFO, setSession } from '../session'
import { ThemeSwitch } from '../theme'
import { ErrorNote, button, cx, input } from '../ui'

const ICONS: Record<Role, string> = {
  operator: 'M3 21h18M5 21V8l7-5 7 5v13M9 21v-6h6v6',
  crew: 'M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z',
  engineer: 'M9 18h6M10 22h4M12 2a7 7 0 0 0-4 12.7V17h8v-2.3A7 7 0 0 0 12 2z',
  supervisor: 'M9 11l3 3L22 4M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11',
  admin: 'M16 18l6-6-6-6M8 6l-6 6 6 6',
}

export default function Login() {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const health = useQuery({ queryKey: ['health'], queryFn: api.health, staleTime: Infinity })
  const [name, setName] = useState('')
  const [role, setRole] = useState<Role>('supervisor')
  const [passcode, setPasscode] = useState('')
  const login = useMutation({
    mutationFn: () => api.login(name.trim(), role, passcode),
    onSuccess: (s) => {
      setSession(s)
      qc.clear()  // nothing cached from another role
      navigate(ROLE_INFO[s.user.role].home, { replace: true })
    },
  })

  return (
    <main className="flex min-h-screen items-start justify-center px-4 py-12 md:items-center">
      <form
        className="flex w-full max-w-3xl flex-col gap-6 rounded-xl border border-line bg-surface p-6 md:p-8"
        onSubmit={(e) => { e.preventDefault(); login.mutate() }}
      >
        <div className="flex items-start justify-between gap-4">
          <div className="flex items-center gap-3">
            <span className="flex size-10 items-center justify-center rounded-lg bg-fg text-canvas">
              <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d={ICONS.crew} /></svg>
            </span>
            <div>
              <h1 className="m-0 text-xl font-semibold">Sign in to Mill Triage</h1>
              <p className="m-0 text-sm text-muted">Demo: pick the role you want to see the app as. Each role has its own home page and permissions.</p>
            </div>
          </div>
          <div className="hidden w-52 flex-none sm:block"><ThemeSwitch /></div>
        </div>

        <div className="flex flex-col gap-1.5">
          <label htmlFor="name" className="text-sm font-semibold">Your name</label>
          <input id="name" className={input} required maxLength={60} autoFocus autoComplete="name"
            placeholder="e.g. Dana M." value={name} onChange={(e) => setName(e.target.value)} />
        </div>

        <fieldset className="m-0 flex flex-col gap-2 border-0 p-0">
          <legend className="mb-2 p-0 text-sm font-semibold">Role</legend>
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
            {(Object.keys(ROLE_INFO) as Role[]).map((r) => {
              const info = ROLE_INFO[r]
              const on = role === r
              return (
                <label key={r} className={cx('flex cursor-pointer flex-col gap-2 rounded-lg border p-4 transition-colors',
                  on ? 'border-accent bg-accent-bg/40 ring-2 ring-accent/30' : 'border-line hover:border-accent/60')}>
                  <input type="radio" name="role" value={r} checked={on} onChange={() => setRole(r)} className="sr-only" />
                  <span className="flex items-center gap-2 font-semibold">
                    <span className={cx('flex size-7 items-center justify-center rounded-md', on ? 'bg-accent text-on-accent' : 'bg-subtle text-muted')}>
                      <svg aria-hidden="true" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d={ICONS[r]} /></svg>
                    </span>
                    {info.label}
                  </span>
                  <span className="text-[13px] text-muted">{info.blurb}</span>
                  <ul className="m-0 list-disc pl-4 text-xs text-muted">{info.sees.map((s) => <li key={s}>{s}</li>)}</ul>
                </label>
              )
            })}
          </div>
        </fieldset>

        {health.data?.passcode_required && (
          <div className="flex flex-col gap-1.5">
            <label htmlFor="passcode" className="text-sm font-semibold">Demo passcode</label>
            <input id="passcode" type="password" className={input} required autoComplete="current-password"
              value={passcode} onChange={(e) => setPasscode(e.target.value)} />
            <span className="text-xs text-muted">This demo runs real AI models, so it is behind a passcode.</span>
          </div>
        )}

        <ErrorNote error={login.error} />
        <div className="flex flex-wrap items-center gap-3">
          <button type="submit" className={button.primary} disabled={login.isPending || !name.trim()}>
            Sign in as {ROLE_INFO[role].label}
          </button>
          <span className="text-xs text-muted">A demo sign-in: no personal accounts. A real deployment would use the mill's single sign-on.</span>
        </div>
      </form>
    </main>
  )
}
