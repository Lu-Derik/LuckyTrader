import { useEffect } from 'react'
import { BrowserRouter, Routes, Route } from 'react-router-dom'
import Layout from './components/Layout'
import Trade from './pages/Trade'
import Positions from './pages/Positions'
import History from './pages/History'
import Settings from './pages/Settings'
import { NetworkProvider } from './contexts/NetworkContext'
import PriceAlertMonitor from './components/PriceAlertMonitor'
import { unlockAudio } from './lib/alertDelivery'

export default function App() {
  useEffect(() => {
    // Browsers block audio playback until the page has seen a user gesture;
    // unlock it on the first tap/click anywhere so the alert beep can play
    // later without needing to be triggered directly by a click.
    const unlock = () => {
      unlockAudio()
      window.removeEventListener('pointerdown', unlock)
    }
    window.addEventListener('pointerdown', unlock)
    return () => window.removeEventListener('pointerdown', unlock)
  }, [])

  return (
    <NetworkProvider>
      <PriceAlertMonitor />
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
