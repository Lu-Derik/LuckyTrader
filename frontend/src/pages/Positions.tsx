import { useState, useCallback } from 'react'
import { api, ApiError } from '../api/client'
import type { OpenOrder, PositionRisk } from '../api/types'
import { Card, Badge } from '../components/ui'
import { usePolling } from '../hooks/usePolling'
import { useNetworkContext, withNetwork } from '../contexts/NetworkContext'

export default function Positions() {
  const { network } = useNetworkContext()
  const [positions, setPositions] = useState<PositionRisk[]>([])
  const [orders, setOrders] = useState<OpenOrder[]>([])
  const [error, setError] = useState('')

  const refresh = useCallback(async () => {
    try {
      const [pos, ord] = await Promise.all([
        api.get<PositionRisk[]>(withNetwork('/api/positions', network)),
        api.get<OpenOrder[]>(withNetwork('/api/positions/open-orders', network)),
      ])
      setPositions(pos)
      setOrders(ord)
    } catch (e) {
      if (e instanceof ApiError) setError(e.message)
    }
  }, [network])

  usePolling(refresh, 20000)

  return (
    <div className="space-y-4">
      {error && <div className="text-down text-sm bg-down/10 border border-down/30 rounded-lg px-3 py-2">{error}</div>}

      <Card>
        <h3 className="font-semibold mb-3">当前持仓</h3>
        {positions.length === 0 && <div className="text-muted text-sm">暂无持仓</div>}
        {positions.map((p) => {
          const amt = parseFloat(p.positionAmt)
          const pnl = parseFloat(p.unRealizedProfit)
          return (
            <div key={p.symbol} className="border-t border-border first:border-t-0 py-3">
              <div className="flex justify-between items-center mb-2">
                <span className="font-medium">{p.symbol}</span>
                <Badge tone={amt > 0 ? 'up' : 'down'}>{amt > 0 ? 'LONG' : 'SHORT'}</Badge>
              </div>
              <div className="grid grid-cols-2 gap-y-1 text-sm text-muted">
                <div>数量: {Math.abs(amt)}</div>
                <div>杠杆: {p.leverage}x</div>
                <div>开仓价: {p.entryPrice}</div>
                <div>标记价: {p.markPrice}</div>
                <div>强平价: {p.liquidationPrice}</div>
                <div className={pnl >= 0 ? 'text-up' : 'text-down'}>未实现盈亏: {pnl.toFixed(2)}</div>
              </div>
            </div>
          )
        })}
      </Card>

      <Card>
        <h3 className="font-semibold mb-3">当前挂单</h3>
        {orders.length === 0 && <div className="text-muted text-sm">暂无挂单</div>}
        {orders.map((o) => (
          <div key={o.orderId} className="border-t border-border first:border-t-0 py-3">
            <div className="flex justify-between items-center mb-2">
              <span className="font-medium">{o.symbol}</span>
              <Badge>{o.type}</Badge>
            </div>
            <div className="grid grid-cols-2 gap-y-1 text-sm text-muted">
              <div>方向: {o.side}</div>
              <div>数量: {o.origQty}</div>
              {Number(o.price) > 0 && <div>价格: {o.price}</div>}
              {Number(o.stopPrice) > 0 && <div>触发价: {o.stopPrice}</div>}
              <div>状态: {o.status}</div>
            </div>
          </div>
        ))}
      </Card>
    </div>
  )
}
