import { useState } from 'react'
import { Card, Field, Input, Button } from '../components/ui'
import { loadCredentials, saveCredentials, clearCredentials } from '../api/credentials'

export default function Settings() {
  const existing = loadCredentials()
  const [clientId, setClientId] = useState(existing?.clientId ?? '')
  const [privateKeyPem, setPrivateKeyPem] = useState(existing?.privateKeyPem ?? '')
  const [serverUrl, setServerUrl] = useState(existing?.serverUrl ?? window.location.origin)
  const [saved, setSaved] = useState(false)

  const save = () => {
    saveCredentials({ clientId, privateKeyPem, serverUrl })
    setSaved(true)
    setTimeout(() => setSaved(false), 2000)
  }

  return (
    <div className="space-y-4">
      <Card>
        <h2 className="text-base font-semibold mb-4">终端身份设置</h2>
        <p className="text-xs text-muted mb-4">
          私钥仅保存在本设备浏览器本地存储中，不会上传服务器。请通过{' '}
          <code className="text-accent">scripts/gen_client_key.py</code> 生成密钥对，将公钥加入服务器
          clients.json 白名单后，把私钥内容粘贴到下方。这里的终端身份和测试网/主网无关——同一份身份切换网络后无需重新配置，网络在顶部标题栏切换。
        </p>
        <Field label="终端 ID (Client ID)">
          <Input value={clientId} onChange={(e) => setClientId(e.target.value)} placeholder="my-phone" />
        </Field>
        <Field label="服务器地址">
          <Input value={serverUrl} onChange={(e) => setServerUrl(e.target.value)} placeholder="http://192.168.1.10:8000" />
        </Field>
        <Field label="私钥 (PEM)">
          <textarea
            value={privateKeyPem}
            onChange={(e) => setPrivateKeyPem(e.target.value)}
            rows={8}
            placeholder="-----BEGIN PRIVATE KEY-----..."
            className="w-full bg-panel-2 border border-border rounded-lg px-3 py-2 text-text outline-none focus:border-accent font-mono text-xs"
          />
        </Field>
        <div className="flex items-center gap-3">
          <Button onClick={save} disabled={!clientId || !privateKeyPem || !serverUrl}>
            保存
          </Button>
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
