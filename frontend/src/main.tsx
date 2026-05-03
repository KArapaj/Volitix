import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Routes, Route, Outlet } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import App from './App.tsx'
import { ReportPage } from './pages/ReportPage.tsx'
import { HistoryPage } from './pages/HistoryPage.tsx'
import { ToastProvider } from './components/Toast.tsx'
/** Shared query client with sensible defaults for this app. */
const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 5 * 60 * 1000,     // 5 min — analytics data rarely changes once computed
      gcTime: 15 * 60 * 1000,       // 15 min — keep unused data in cache a bit longer
      retry: 2,                      // retry failed fetches twice
      refetchOnWindowFocus: false,   // avoid surprise refetches while reviewing results
    },
  },
})

/** Export for use in components that need to imperatively interact with the cache. */
export { queryClient }

function AppShell() {
  return <Outlet />;
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <BrowserRouter>
          <Routes>
            <Route element={<AppShell />}>
              <Route path="/" element={<App />} />
              <Route path="/history" element={<HistoryPage />} />
              <Route path="/report/:videoId" element={<ReportPage />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </ToastProvider>
    </QueryClientProvider>
  </StrictMode>,
)
