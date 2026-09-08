import { createContext, useContext, useState, useCallback, type PropsWithChildren } from 'react'
import { loadNetwork, saveNetwork, type Network } from '../api/network'

interface NetworkContextValue {
  network: Network
  setNetwork: (n: Network) => void
}

const NetworkContext = createContext<NetworkContextValue | null>(null)

export function NetworkProvider({ children }: PropsWithChildren) {
  const [network, setNetworkState] = useState<Network>(loadNetwork)

  const setNetwork = useCallback((n: Network) => {
    setNetworkState(n)
    saveNetwork(n)
  }, [])

  return <NetworkContext.Provider value={{ network, setNetwork }}>{children}</NetworkContext.Provider>
}

export function useNetworkContext(): NetworkContextValue {
  const ctx = useContext(NetworkContext)
  if (!ctx) throw new Error('useNetworkContext must be used within NetworkProvider')
  return ctx
}

export function withNetwork(path: string, network: Network): string {
  const sep = path.includes('?') ? '&' : '?'
  return `${path}${sep}network=${network}`
}
