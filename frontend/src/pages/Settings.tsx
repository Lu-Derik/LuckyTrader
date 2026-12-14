import { useState } from 'react'
import { Card, Field, Input, Button } from '../components/ui'
import { loadCredentials, saveCredentials, clearCredentials } from '../api/credentials'
import { loadPriceAlertConfig, savePriceAlertConfig } from '../api/priceAlert'
import { requestNotificationPermission, triggerPriceAlert, unlockAudio } from '../lib/alertDelivery'

export default function Settings() {
  const existing = loadCredentials()
  const hasSavedKey = !!existing?.privateKeyPem

  const [clientId, setClientId] = useState(existing?.clientId ?? '')
  const [serverUrl, setServerUrl] = useState(existing?.serverUrl ?? window.location.origin)
  // The saved private key is never loaded into this field or rendered anywhere --
  // only a masked placeholder is shown. Typing here always means "set a new key".
  const [privateKeyPem, setPrivateKeyPem] = useState('')
  const [editingKey, setEditingKey] = useState(!hasSavedKey)
  const [saved, setSaved] = useState(false)

  const effectiveKey = editingKey ? privateKeyPem : existing?.privateKeyPem ?? ''
  const canSave = !!clientId && !!serverUrl && !!effectiveKey

  const save = () => {
    saveCredentials({ clientId, privateKeyPem: effectiveKey, serverUrl })
    setPrivateKeyPem('')
    setEditingKey(false)
    setSaved(true)
    setTimeout(() => setSaved(false), 2000)
  }

  const [alertConfig, setAlertConfig] = useState(loadPriceAlertConfig)
  const [notifyPermission, setNotifyPermission] = useState(
    'Notification' in window ? Notification.permission : 'unsupported',
  )

  const updateAlertConfig = (patch: Partial<typeof alertConfig>) => {
    const next = { ...alertConfig, ...patch }
    setAlertConfig(next)
    savePriceAlertConfig(next)
  }

  const toggleAlertEnabled = async () => {
    const enabling = !alertConfig.enabled
    // Persist the switch immediately. Notification permission is optional for
    // price alerts, and a browser permission prompt may be delayed or rejected.
    updateAlertConfig({ enabled: enabling })
    if (!enabling) return

    unlockAudio()
    try {
      await requestNotificationPermission()
      setNotifyPermission('Notification' in window ? Notification.permission : 'unsupported')
    } catch {
      // Keep alerts enabled; sound (and vibration where supported) still work.
      setNotifyPermission('unsupported')
    }
  }

  const testAlert = () => {
    unlockAudio()
    triggerPriceAlert(alertConfig.durationSec, { changePct: alertConfig.thresholdPct, symbol: 'ETHUSDT' })
  }

  return (
    <div className="space-y-4">
      <Card>
        <h2 className="text-base font-semibold mb-4">终端身份设置</h2>
        <p className="text-xs text-muted mb-4">
          私钥仅保存在本设备浏览器本地存储中，不会上传服务器，页面上也不会完整显示已保存的私钥。请通过{' '}
          <code className="text-accent">scripts/add_client.py</code> 生成密钥对，将公钥加入服务器
          clients.json 白名单后，把私钥内容粘贴到下方。这里的终端身份和测试网/主网无关——同一份身份切换网络后无需重新配置，网络在顶部标题栏切换。
        </p>
        <Field label="终端 ID (Client ID)">
          <Input value={clientId} onChange={(e) => setClientId(e.target.value)} placeholder="my-phone" />
        </Field>
        <Field label="服务器地址">
          <Input value={serverUrl} onChange={(e) => setServerUrl(e.target.value)} placeholder="http://192.168.1.10:8000" />
        </Field>
        <Field label="私钥 (PEM)">
          {editingKey ? (
            <textarea
              value={privateKeyPem}
              onChange={(e) => setPrivateKeyPem(e.target.value)}
              rows={8}
              placeholder="-----BEGIN PRIVATE KEY-----..."
              className="w-full bg-panel-2 border border-border rounded-lg px-3 py-2 text-text outline-none focus:border-accent font-mono text-xs"
              autoFocus={hasSavedKey}
            />
          ) : (
            <div className="flex items-center justify-between bg-panel-2 border border-border rounded-lg px-3 py-2">
              <span className="font-mono text-xs text-muted tracking-widest">••••••••••••••••••••••••</span>
              <button
                type="button"
                onClick={() => setEditingKey(true)}
                className="text-xs text-accent hover:underline shrink-0 ml-3"
              >
                更换私钥
              </button>
            </div>
          )}
        </Field>
        <div className="flex items-center gap-3">
          <Button onClick={save} disabled={!canSave}>
            保存
          </Button>
          {hasSavedKey && editingKey && (
            <Button
              variant="ghost"
              onClick={() => {
                setPrivateKeyPem('')
                setEditingKey(false)
              }}
            >
              取消
            </Button>
          )}
          <Button
            variant="ghost"
            onClick={() => {
              clearCredentials()
              window.location.reload()
            }}
          >
            清除
          </Button>
          {saved && <span className="text-up text-sm">已保存</span>}
        </div>
      </Card>

      <Card>
        <h2 className="text-base font-semibold mb-1">价格预警</h2>
        <p className="text-xs text-muted mb-4">
          监控最近一根 5 分钟 K 线的涨跌幅，超过阈值时提示。桌面浏览器用提示音 + 系统通知，安卓手机浏览器还会震动
          （iOS Safari 不支持网页震动，只有声音/通知可用）。仅在浏览器/App 还开着时有效，不是后台推送，完全退出后不会提示。
        </p>
        <div className="flex items-center justify-between mb-4">
          <span className="text-sm">启用预警</span>
          <button
            type="button"
            onClick={toggleAlertEnabled}
            role="switch"
            aria-checked={alertConfig.enabled}
            aria-label="启用价格预警"
            className={`w-11 h-6 p-0 overflow-hidden rounded-full transition-colors relative shrink-0 ${
              alertConfig.enabled ? 'bg-accent' : 'bg-panel-2 border border-border'
            }`}
          >
            <span
              className={`absolute inset-y-0 my-auto w-5 h-5 rounded-full bg-white border border-black/10 shadow-sm transition-[left] ${
                alertConfig.enabled ? 'left-[22px]' : 'left-0.5'
              }`}
            />
          </button>
        </div>
        <div className="grid grid-cols-2 gap-3 mb-4">
          <Field label="涨跌幅阈值 (%)">
            <Input
              type="number"
              step="0.1"
              min="0.1"
              value={alertConfig.thresholdPct}
              onChange={(e) => updateAlertConfig({ thresholdPct: Number(e.target.value) || 0.1 })}
            />
          </Field>
          <Field label="提示时长 (秒)">
            <Input
              type="number"
              step="1"
              min="1"
              max="30"
              value={alertConfig.durationSec}
              onChange={(e) => updateAlertConfig({ durationSec: Number(e.target.value) || 1 })}
            />
          </Field>
        </div>
        {alertConfig.enabled && notifyPermission === 'denied' && (
          <p className="text-xs text-down mb-3">
            系统通知权限被拒绝了，只能靠声音/震动提示。可以去浏览器网站设置里重新允许通知。
          </p>
        )}
        <Button variant="ghost" onClick={testAlert}>
          测试提示
        </Button>
      </Card>
    </div>
  )
}
