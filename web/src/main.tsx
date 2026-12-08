import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Route, Routes } from 'react-router'
import { ApiError } from './api'
import './index.css'
import Layout from './Layout'
import NewReport from './pages/NewReport'
import PastFixes from './pages/PastFixes'
import Queue from './pages/Queue'
import RunPage from './pages/RunPage'
import Scorecard from './pages/Scorecard'
import WorkOrders from './pages/WorkOrders'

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
          <Route element={<Layout />}>
            <Route index element={<Queue />} />
            <Route path="new" element={<NewReport />} />
            <Route path="runs/:id" element={<RunPage />} />
            <Route path="work-orders" element={<WorkOrders />} />
            <Route path="past-fixes" element={<PastFixes />} />
            <Route path="scorecard" element={<Scorecard />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
)
