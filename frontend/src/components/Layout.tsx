import { NavLink, Outlet } from 'react-router-dom'
import { useTheme } from '../hooks/useTheme'
import { useNetworkContext } from '../contexts/NetworkContext'

const tabs = [
  { to: '/', label: '下单', end: true },
  { to: '/positions', label: '持仓/挂单' },
  { to: '/history', label: '历史成交' },
  { to: '/settings', label: '设置' },
]

function NetworkSwitch() {
  const { network, setNetwork } = useNetworkContext()

  const pick = (n: 'mainnet' | 'testnet') => {
    if (n === network) return
    setNetwork(n)
  }

  return (
    <div className="flex rounded-lg border border-border overflow-hidden text-xs font-medium">
      <button
        onClick={() => pick('testnet')}
        className={`px-2.5 py-1.5 transition ${
          network === 'testnet' ? 'bg-accent text-white' : 'text-muted hover:bg-panel-2'
        }`}
      >
        测试网
      </button>
      <button
        onClick={() => pick('mainnet')}
        className={`px-2.5 py-1.5 transition ${
          network === 'mainnet' ? 'bg-down text-white' : 'text-muted hover:bg-panel-2'
        }`}
      >
        主网 · 实盘
      </button>
    </div>
  )
}

export default function Layout() {
  const { theme, toggle } = useTheme()

  return (
    <div className="min-h-screen flex flex-col bg-bg text-text">
      <header className="border-b border-border px-4 py-3 flex items-center justify-between gap-3">
        <h1 className="text-lg font-semibold tracking-tight">LuckyTrading</h1>
        <div className="flex items-center gap-2">
          <NetworkSwitch />
          <button
            onClick={toggle}
            aria-label="切换白天/黑夜模式"
            className="w-9 h-9 flex items-center justify-center rounded-lg border border-border text-text hover:bg-panel-2 transition shrink-0"
          >
            {theme === 'dark' ? (
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="12" cy="12" r="4" />
                <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41" />
              </svg>
            ) : (
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" />
              </svg>
            )}
          </button>
        </div>
      </header>

      <main className="flex-1 w-full max-w-2xl mx-auto px-4 py-4 pb-24 sm:pb-4">
        <Outlet />
      </main>

      <nav className="fixed bottom-0 left-0 right-0 sm:static border-t border-border bg-panel sm:bg-transparent">
        <div className="max-w-2xl mx-auto grid grid-cols-4 sm:flex sm:justify-center sm:gap-8">
          {tabs.map((tab) => (
            <NavLink
              key={tab.to}
              to={tab.to}
              end={tab.end}
              className={({ isActive }) =>
                `text-center py-3 text-sm sm:py-3 ${
                  isActive ? 'text-accent font-medium' : 'text-muted'
                }`
              }
            >
              {tab.label}
            </NavLink>
          ))}
        </div>
      </nav>
    </div>
  )
}
