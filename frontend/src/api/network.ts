export type Network = 'mainnet' | 'testnet'

const STORAGE_KEY = 'lucky_trading_network'

// Defaults to testnet so a fresh browser/device never fires a real-money order
// until the user has explicitly and deliberately switched to mainnet.
export function loadNetwork(): Network {
  try {
    return localStorage.getItem(STORAGE_KEY) === 'mainnet' ? 'mainnet' : 'testnet'
  } catch {
    return 'testnet'
  }
}

export function saveNetwork(network: Network) {
  try {
    localStorage.setItem(STORAGE_KEY, network)
  } catch {
    /* ignore */
  }
}
