import { useEffect, useState } from 'react'
import { api, ApiError } from '../api/client'
import type { UserTrade } from '../api/types'
import { Card, Badge } from '../components/ui'
import { useNetworkContext, withNetwork } from '../contexts/NetworkContext'

interface TradeGroup {
  orderId: number
  symbol: string
  side: string
  avgPrice: number
  totalQty: number
  totalPnl: number
  commissions: { asset: string; total: number }[]
  firstTime: number
  lastTime: number
  fillCount: number
}

// A single order (a market close, or a SL/TP fill) can execute as several
// partial fills against the order book. Group by orderId so the history
// shows one line per real trading decision instead of one per fill.
function groupTrades(trades: UserTrade[]): TradeGroup[] {
  const byOrder = new Map<number, UserTrade[]>()
  for (const t of trades) {
    const list = byOrder.get(t.orderId)
    if (list) list.push(t)
    else byOrder.set(t.orderId, [t])
  }

  const groups = Array.from(byOrder.values()).map((fills): TradeGroup => {
    const totalQty = fills.reduce((sum, f) => sum + parseFloat(f.qty), 0)
    const avgPrice = fills.reduce((sum, f) => sum + parseFloat(f.price) * parseFloat(f.qty), 0) / totalQty
    const totalPnl = fills.reduce((sum, f) => sum + parseFloat(f.realizedPnl), 0)
    const commissionByAsset = new Map<string, number>()
    for (const f of fills) {
      commissionByAsset.set(f.commissionAsset, (commissionByAsset.get(f.commissionAsset) ?? 0) + parseFloat(f.commission))
    }
    const times = fills.map((f) => f.time)
    return {
      orderId: fills[0].orderId,
      symbol: fills[0].symbol,
      side: fills[0].side,
      avgPrice,
      totalQty,
      totalPnl,
      commissions: Array.from(commissionByAsset, ([asset, total]) => ({ asset, total })),
      firstTime: Math.min(...times),
      lastTime: Math.max(...times),
      fillCount: fills.length,
    }
  })

  return groups.sort((a, b) => b.lastTime - a.lastTime)
}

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

  const groups = groupTrades(trades)

  return (
    <div className="space-y-4">
      {error && <div className="text-down text-sm bg-down/10 border border-down/30 rounded-lg px-3 py-2">{error}</div>}
      <Card>
        <h3 className="font-semibold mb-3">历史成交</h3>
        {groups.length === 0 && <div className="text-muted text-sm">暂无成交记录</div>}
        {groups.map((g) => (
          <div key={g.orderId} className="border-t border-border first:border-t-0 py-3">
            <div className="flex justify-between items-center mb-1">
              <span className="font-medium">{g.symbol}</span>
              <Badge tone={g.side === 'BUY' ? 'up' : 'down'}>{g.side}</Badge>
            </div>
            <div className="grid grid-cols-2 gap-y-1 text-sm text-muted">
              <div>成交均价: {g.avgPrice.toFixed(2)}</div>
              <div>数量: {g.totalQty.toFixed(4)}{g.fillCount > 1 ? ` (${g.fillCount} 笔成交)` : ''}</div>
              <div className={g.totalPnl !== 0 ? (g.totalPnl > 0 ? 'text-up' : 'text-down') : ''}>
                已实现盈亏: {g.totalPnl.toFixed(4)}
              </div>
              <div>
                手续费: {g.commissions.map((c) => `${c.total.toFixed(8)} ${c.asset}`).join(' + ')}
              </div>
              <div className="col-span-2 text-xs">
                {new Date(g.lastTime).toLocaleString('zh-CN')}
              </div>
            </div>
          </div>
        ))}
      </Card>
    </div>
  )
}
