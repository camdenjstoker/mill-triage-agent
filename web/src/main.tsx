import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router'
import { ApiError } from './api'
import './index.css'
import Layout from './Layout'
import Login from './pages/Login'
import NewReport from './pages/NewReport'
import PastFixes from './pages/PastFixes'
import Queue from './pages/Queue'
import RunPage from './pages/RunPage'
import Scorecard from './pages/Scorecard'
import WorkOrderPage from './pages/WorkOrderPage'
import WorkOrders from './pages/WorkOrders'
import type { Action } from './session'
import { ROLE_INFO, can, useUser } from './session'

/** A page only some roles may open; others go to their own home page. */
function Allow({ action, children }: { action: Action; children: React.ReactNode }) {
  const user = useUser()
  return can(user, action) ? <>{children}</> : <Navigate to={user ? ROLE_INFO[user.role].home : '/login'} replace />
}

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: (n, err) => !(err instanceof ApiError && err.status < 500) && n < 2,
      refetchOnWindowFocus: true,
    },
  },
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route path="login" element={<Login />} />
          <Route element={<Layout />}>
            <Route index element={<Queue />} />
            <Route path="new" element={<Allow action="submit_report"><NewReport /></Allow>} />
            <Route path="runs/:id" element={<RunPage />} />
            <Route path="work-orders" element={<WorkOrders />} />
            <Route path="work-orders/:id" element={<WorkOrderPage />} />
            <Route path="past-fixes" element={<PastFixes />} />
            <Route path="scorecard" element={<Allow action="scorecard"><Scorecard /></Allow>} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
)
