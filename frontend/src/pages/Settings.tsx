import { useState } from 'react'
import { Card, Field, Input, Button } from '../components/ui'
import { loadCredentials, saveCredentials, clearCredentials } from '../api/credentials'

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
    </div>
  )
}
