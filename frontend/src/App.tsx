import { BrowserRouter, Routes, Route } from 'react-router-dom'
import Layout from './components/Layout'
import Trade from './pages/Trade'
import Positions from './pages/Positions'
import History from './pages/History'
import Settings from './pages/Settings'
import { NetworkProvider } from './contexts/NetworkContext'

export default function App() {
  return (
    <NetworkProvider>
      <BrowserRouter>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<Trade />} />
            <Route path="/positions" element={<Positions />} />
            <Route path="/history" element={<History />} />
            <Route path="/settings" element={<Settings />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </NetworkProvider>
  )
}
