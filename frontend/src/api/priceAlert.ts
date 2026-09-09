export interface PriceAlertConfig {
  enabled: boolean
  thresholdPct: number // e.g. 0.4 means +/-0.4%
  durationSec: number
}

const STORAGE_KEY = 'lucky_trading_price_alert'

export const DEFAULT_PRICE_ALERT_CONFIG: PriceAlertConfig = {
  enabled: false,
  thresholdPct: 0.4,
  durationSec: 3,
}

export function loadPriceAlertConfig(): PriceAlertConfig {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return DEFAULT_PRICE_ALERT_CONFIG
    return { ...DEFAULT_PRICE_ALERT_CONFIG, ...JSON.parse(raw) }
  } catch {
    return DEFAULT_PRICE_ALERT_CONFIG
  }
}

export function savePriceAlertConfig(config: PriceAlertConfig) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(config))
  } catch {
    /* ignore */
  }
}
