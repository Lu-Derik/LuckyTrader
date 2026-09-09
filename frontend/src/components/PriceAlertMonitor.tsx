import { usePriceAlertMonitor } from '../hooks/usePriceAlertMonitor'

/** Renders nothing -- just keeps the price-alert background poll running for as
 * long as the app is open, regardless of which page/route is active. */
export default function PriceAlertMonitor() {
  usePriceAlertMonitor()
  return null
}
