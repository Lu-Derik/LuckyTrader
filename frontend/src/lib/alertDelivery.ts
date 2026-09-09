// Delivers a price-move alert via whatever the current device/browser supports:
//   - Mobile vibration (Android Chrome only -- iOS Safari has never implemented
//     the Vibration API, there's no web workaround for that)
//   - A beep tone via Web Audio (works everywhere, needs no permission, but
//     browsers block audio until the page has seen at least one user gesture --
//     call unlockAudio() from a click/touch handler early to avoid that)
//   - A desktop/mobile OS notification via the Notification API (needs the user
//     to grant permission once; request it from a button click, not on load)
// None of this works once the tab/app is fully closed -- it's foreground/
// background-tab alerting, not a push notification system.

let audioCtx: AudioContext | null = null

export function unlockAudio() {
  if (audioCtx) return
  const Ctx = window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
  if (!Ctx) return
  audioCtx = new Ctx()
  if (audioCtx.state === 'suspended') audioCtx.resume().catch(() => {})
}

function beep(durationSec: number) {
  if (!audioCtx) return
  if (audioCtx.state === 'suspended') audioCtx.resume().catch(() => {})

  const pulseOnMs = 250
  const pulseOffMs = 150
  const totalMs = Math.max(durationSec, 0.2) * 1000
  let elapsed = 0
  let pulseIndex = 0

  while (elapsed < totalMs) {
    const startAt = audioCtx.currentTime + elapsed / 1000
    const osc = audioCtx.createOscillator()
    const gain = audioCtx.createGain()
    osc.type = 'sine'
    osc.frequency.value = pulseIndex % 2 === 0 ? 880 : 660
    gain.gain.setValueAtTime(0.0001, startAt)
    gain.gain.exponentialRampToValueAtTime(0.25, startAt + 0.02)
    gain.gain.exponentialRampToValueAtTime(0.0001, startAt + pulseOnMs / 1000)
    osc.connect(gain)
    gain.connect(audioCtx.destination)
    osc.start(startAt)
    osc.stop(startAt + pulseOnMs / 1000 + 0.02)
    elapsed += pulseOnMs + pulseOffMs
    pulseIndex++
  }
}

export async function requestNotificationPermission(): Promise<boolean> {
  if (!('Notification' in window)) return false
  if (Notification.permission === 'granted') return true
  if (Notification.permission === 'denied') return false
  const result = await Notification.requestPermission()
  return result === 'granted'
}

export interface AlertTriggerInfo {
  changePct: number
  symbol: string
}

export function triggerPriceAlert(durationSec: number, info: AlertTriggerInfo) {
  if (navigator.vibrate) {
    navigator.vibrate(Math.round(durationSec * 1000))
  }
  beep(durationSec)

  if ('Notification' in window && Notification.permission === 'granted') {
    const direction = info.changePct >= 0 ? '上涨' : '下跌'
    try {
      new Notification('LuckyTrading 价格提醒', {
        body: `${info.symbol} 最近 5 分钟${direction} ${Math.abs(info.changePct).toFixed(2)}%`,
        tag: 'lucky-trading-price-alert',
      })
    } catch {
      /* Notification constructor can throw in some contexts (e.g. some mobile
         browsers require a service worker); vibration/sound already covered it. */
    }
  }
}
