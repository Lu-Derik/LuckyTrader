import { useEffect } from 'react'

/**
 * Runs `fn` immediately, then every `intervalMs`, skipping ticks while the tab
 * is hidden (and firing one right when it becomes visible again) so background
 * tabs don't keep burning API rate-limit budget for no reason.
 *
 * Also re-fires immediately whenever `fn`'s identity changes -- callers should
 * wrap it in useCallback with the values it depends on (e.g. the selected
 * network) so switching those triggers an instant refresh instead of waiting
 * out the rest of the interval.
 */
export function usePolling(fn: () => void, intervalMs: number) {
  useEffect(() => {
    fn()
    const tick = () => {
      if (document.visibilityState === 'visible') fn()
    }
    const id = setInterval(tick, intervalMs)
    document.addEventListener('visibilitychange', tick)
    return () => {
      clearInterval(id)
      document.removeEventListener('visibilitychange', tick)
    }
  }, [fn, intervalMs])
}
