export interface Credentials {
  clientId: string
  privateKeyPem: string
  serverUrl: string
}

const STORAGE_KEY = 'lucky_trading_credentials'

export function loadCredentials(): Credentials | null {
  const raw = localStorage.getItem(STORAGE_KEY)
  if (!raw) return null
  try {
    return JSON.parse(raw) as Credentials
  } catch {
    return null
  }
}

export function saveCredentials(creds: Credentials) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(creds))
}

export function clearCredentials() {
  localStorage.removeItem(STORAGE_KEY)
}
