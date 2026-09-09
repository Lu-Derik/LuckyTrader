import { useCallback, useRef, useState } from 'react'
import { api, ApiError } from '../api/client'
import type { Kline } from '../api/types'
import { loadPriceAlertConfig } from '../api/priceAlert'
import { triggerPriceAlert } from '../lib/alertDelivery'
import { usePolling } from './usePolling'
import { useNetworkContext, withNetwork } from '../contexts/NetworkContext'

/**
 * Watches the last (currently-forming) 5m candle; if its move from open to the
 * latest close crosses the configured threshold, fires an alert once per candle
 * (de-duplicated by the candle's open_time, so it doesn't re-fire every poll
 * while the same candle stays past threshold).
 */
export function usePriceAlertMonitor() {
  const { network } = useNetworkContext()
  const lastAlertedOpenTime = useRef<number | null>(null)
  const symbolRef = useRef<string>('')
  const [lastChangePct, setLastChangePct] = useState<number | null>(null)

  const check = useCallback(async () => {
    const config = loadPriceAlertConfig()
    if (!config.enabled) return
    try {
      if (!symbolRef.current) {
        const health = await api.get<{ symbol: string }>('/api/health')
        symbolRef.current = health.symbol
      }

      const klines = await api.get<Kline[]>(withNetwork('/api/market/klines?interval=5m&limit=2', network))
      const last = klines[klines.length - 1]
      if (!last || last.open <= 0) return

      const changePct = ((last.close - last.open) / last.open) * 100
      setLastChangePct(changePct)

      if (Math.abs(changePct) < config.thresholdPct) return
      if (lastAlertedOpenTime.current === last.open_time) return

      lastAlertedOpenTime.current = last.open_time
      triggerPriceAlert(config.durationSec, { changePct, symbol: symbolRef.current })
    } catch (e) {
      if (!(e instanceof ApiError)) throw e
      // Silently skip -- this is a background monitor, not a page the user is
      // looking at an error banner on.
    }
  }, [network])

  usePolling(check, 20000)

  return { lastChangePct }
}
