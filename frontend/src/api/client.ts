import { importPrivateKey, randomNonce, signMessage } from './crypto'
import { loadCredentials } from './credentials'

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

// FastAPI's `detail` is usually a plain string, but on a Pydantic validation
// error (422) it's a list of {loc, msg, ...} objects -- rendering that
// directly in JSX just shows "[object Object]", so turn it into text here.
function stringifyDetail(detail: unknown): string {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail
      .map((d) => (d && typeof d === 'object' && 'msg' in d ? String((d as { msg: unknown }).msg) : JSON.stringify(d)))
      .join('; ')
  }
  if (detail && typeof detail === 'object') return JSON.stringify(detail)
  return String(detail)
}

let cachedKey: CryptoKey | null = null
let cachedPem = ''

async function getSigningKey(pem: string): Promise<CryptoKey> {
  if (cachedKey && cachedPem === pem) return cachedKey
  cachedKey = await importPrivateKey(pem)
  cachedPem = pem
  return cachedKey
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const creds = loadCredentials()
  if (!creds) throw new ApiError(0, 'No credentials configured. Go to Settings first.')

  const key = await getSigningKey(creds.privateKeyPem)
  const timestamp = (Date.now() / 1000).toString()
  const nonce = randomNonce()
  const bodyStr = body !== undefined ? JSON.stringify(body) : ''
  const message = `${method}\n${path}\n${timestamp}\n${nonce}\n${bodyStr}`
  const signature = await signMessage(key, message)

  const resp = await fetch(`${creds.serverUrl}${path}`, {
    method,
    headers: {
      'Content-Type': 'application/json',
      'X-Client-Id': creds.clientId,
      'X-Timestamp': timestamp,
      'X-Nonce': nonce,
      'X-Signature': signature,
    },
    body: body !== undefined ? bodyStr : undefined,
  })

  if (!resp.ok) {
    let detail: unknown = resp.statusText
    try {
      const data = await resp.json()
      detail = data.detail ?? detail
    } catch {
      /* ignore */
    }
    throw new ApiError(resp.status, stringifyDetail(detail))
  }
  if (resp.status === 204) return undefined as T
  return resp.json() as Promise<T>
}

export const api = {
  get: <T>(path: string) => request<T>('GET', path),
  post: <T>(path: string, body?: unknown) => request<T>('POST', path, body ?? {}),
}
