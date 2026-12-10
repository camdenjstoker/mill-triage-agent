// Who is signed in, and what their role sees and may do. The API enforces the
// same permissions (src/triage/auth.py); this file only shapes the UI.
import { useSyncExternalStore } from 'react'

export type Role = 'operator' | 'crew' | 'engineer' | 'supervisor' | 'admin'
export type Action = 'submit_report' | 'engineer_pick' | 'review' | 'close_work_order' | 'scorecard' | 'reset_demo'

export interface User { name: string; role: Role; role_label: string; can: Action[] }
interface Session { token: string; user: User }

const KEY = 'mill-triage-session'
const listeners = new Set<() => void>()
let cached: Session | null | undefined

function read(): Session | null {
  if (cached === undefined) {
    try { cached = JSON.parse(localStorage.getItem(KEY) ?? 'null') } catch { cached = null }
  }
  return cached ?? null
}

export function setSession(s: Session | null) {
  cached = s
  if (s) localStorage.setItem(KEY, JSON.stringify(s))
  else localStorage.removeItem(KEY)
  listeners.forEach((l) => l())
}

export const getToken = () => read()?.token ?? ''
export const signOut = () => setSession(null)

export function useUser(): User | null {
  return useSyncExternalStore((l) => { listeners.add(l); return () => listeners.delete(l) }, () => read()?.user ?? null)
}

export const can = (user: User | null, action: Action) => !!user?.can.includes(action)

export const ROLE_INFO: Record<Role, { label: string; blurb: string; sees: string[]; home: string }> = {
  operator: {
    label: 'Line operations', home: '/?filter=mine',
    blurb: 'Report a problem on the line and follow what happens to it.',
    sees: ['New report form', 'Your reports and their status'],
  },
  crew: {
    label: 'Maintenance crew', home: '/work-orders',
    blurb: 'Work approved orders and close them out with your notes.',
    sees: ['Open work orders', 'Close out with crew notes', 'Closed orders and past fixes'],
  },
  engineer: {
    label: 'Engineer', home: '/?filter=engineer',
    blurb: 'Pick a troubleshooting option when no past fix matches.',
    sees: ['Engineer review queue', 'Pick 1 of 3 options, or write your own plan', 'Past fixes, scorecard'],
  },
  supervisor: {
    label: 'Supervisor', home: '/?filter=approvals',
    blurb: 'Approve or reject every work order before it goes to a crew.',
    sees: ['Approvals queue', 'Send paged emergencies to a crew', 'Close out any work order'],
  },
  admin: {
    label: 'Dev / admin', home: '/',
    blurb: 'Everything, plus the agent traces, scorecard and demo reset.',
    sees: ['Every page and action', 'Agent tool calls', 'Reset demo data'],
  },
}
