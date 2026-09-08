import { useEffect, useState } from 'react'
import { api, ApiError } from '../api/client'
import type { UserTrade } from '../api/types'
import { Card, Badge } from '../components/ui'
import { useNetworkContext, withNetwork } from '../contexts/NetworkContext'

export default function History() {
  const { network } = useNetworkContext()
  const [trades, setTrades] = useState<UserTrade[]>([])
  const [error, setError] = useState('')

  useEffect(() => {
    api
      .get<UserTrade[]>(withNetwork('/api/history/trades?limit=100', network))
      .then(setTrades)
      .catch((e) => {
        if (e instanceof ApiError) setError(e.message)
      })
  }, [network])

  return (
    <div className="space-y-4">
      {error && <div className="text-down text-sm bg-down/10 border border-down/30 rounded-lg px-3 py-2">{error}</div>}
      <Card>
        <h3 className="font-semibold mb-3">历史成交</h3>
        {trades.length === 0 && <div className="text-muted text-sm">暂无成交记录</div>}
        {trades.map((t) => {
          const pnl = parseFloat(t.realizedPnl)
          return (
            <div key={t.id} className="border-t border-border first:border-t-0 py-3">
              <div className="flex justify-between items-center mb-1">
                <span className="font-medium">{t.symbol}</span>
                <Badge tone={t.side === 'BUY' ? 'up' : 'down'}>{t.side}</Badge>
              </div>
              <div className="grid grid-cols-2 gap-y-1 text-sm text-muted">
                <div>成交价: {t.price}</div>
                <div>数量: {t.qty}</div>
                <div className={pnl !== 0 ? (pnl > 0 ? 'text-up' : 'text-down') : ''}>
                  已实现盈亏: {pnl.toFixed(4)}
                </div>
                <div>手续费: {t.commission} {t.commissionAsset}</div>
                <div className="col-span-2 text-xs">{new Date(t.time).toLocaleString('zh-CN')}</div>
              </div>
            </div>
          )
        })}
      </Card>
    </div>
  )
}
