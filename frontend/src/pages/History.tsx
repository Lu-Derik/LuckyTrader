import { useEffect, useState } from 'react'
import { api, ApiError } from '../api/client'
import type { BinanceTradeReport, UserTrade } from '../api/types'
import { Card, Badge } from '../components/ui'
import { useNetworkContext, withNetwork } from '../contexts/NetworkContext'

interface TradeGroup {
  orderId: number | string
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
  const byOrder = new Map<number | string, UserTrade[]>()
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

function TradeGroupRow({ group }: { group: TradeGroup }) {
  return (
    <div className="border-t border-border first:border-t-0 py-3">
      <div className="flex justify-between items-center mb-1">
        <span className="font-medium">{group.symbol}</span>
        <Badge tone={group.side === 'BUY' ? 'up' : 'down'}>{group.side}</Badge>
      </div>
      <div className="grid grid-cols-2 gap-y-1 text-sm text-muted">
        <div>成交均价: {group.avgPrice.toFixed(2)}</div>
        <div>数量: {group.totalQty.toFixed(4)}{group.fillCount > 1 ? ` (${group.fillCount} 笔成交)` : ''}</div>
        <div className={group.totalPnl !== 0 ? (group.totalPnl > 0 ? 'text-up' : 'text-down') : ''}>
          已实现盈亏: {group.totalPnl.toFixed(4)}
        </div>
        <div>手续费: {group.commissions.map((c) => `${c.total.toFixed(8)} ${c.asset}`).join(' + ')}</div>
        <div className="col-span-2 text-xs">{new Date(group.lastTime).toLocaleString('zh-CN')}</div>
      </div>
    </div>
  )
}

export default function History() {
  const { network } = useNetworkContext()
  const [trades, setTrades] = useState<UserTrade[]>([])
  const [error, setError] = useState('')
  const [month, setMonth] = useState('2026-09')
  const [report, setReport] = useState<BinanceTradeReport | null>(null)
  const [reportError, setReportError] = useState('')
  const [reportLoading, setReportLoading] = useState(false)

  useEffect(() => {
    api
      .get<UserTrade[]>(withNetwork('/api/history/trades?limit=100', network))
      .then(setTrades)
      .catch((e) => {
        if (e instanceof ApiError) setError(e.message)
      })
    setReport(null)
    setReportError('')
    const [year, selectedMonth] = month.split('-').map(Number)
    if (!year || !selectedMonth) return
    setReportLoading(true)
    api
      .get<BinanceTradeReport>(withNetwork(`/api/history/trade-report?year=${year}&month=${selectedMonth}`, network))
      .then(setReport)
      .catch((e) => setReportError(e instanceof Error ? e.message : '读取 Binance 交易流水失败'))
      .finally(() => setReportLoading(false))
  }, [network, month])

  const groups = groupTrades(trades)
  const archiveTrades: UserTrade[] = report?.records.map((record) => ({
    id: record.trade_id,
    orderId: record.order_id,
    symbol: record.symbol,
    side: record.side,
    price: record.price,
    qty: record.qty,
    quoteQty: record.quote_qty,
    realizedPnl: record.realized_pnl,
    commission: record.fee,
    commissionAsset: record.fee_asset,
    time: new Date(`${record.time_utc.replace(' ', 'T')}Z`).getTime(),
  })) ?? []
  const fillsByOrder = new Map<number | string, UserTrade[]>()
  for (const fill of archiveTrades) {
    const fills = fillsByOrder.get(fill.orderId)
    if (fills) fills.push(fill)
    else fillsByOrder.set(fill.orderId, [fill])
  }
  // In this view, the first fill of each zero-realized-PnL order represents the
  // opening order. Count it as an order; any later partial fills remain fills.
  const openingOrderIds = new Set<number | string>()
  const openingFirstFillIds = new Set<number | string>()
  for (const [orderId, fills] of fillsByOrder) {
    if (fills.every((fill) => Number(fill.realizedPnl) === 0)) {
      openingOrderIds.add(orderId)
      const firstFill = [...fills].sort((a, b) => a.time - b.time)[0]
      if (firstFill) openingFirstFillIds.add(firstFill.id)
    }
  }
  const countedFills = archiveTrades.filter((fill) => !openingFirstFillIds.has(fill.id))
  const archivedGroups = groupTrades(countedFills)

  return (
    <div className="space-y-4">
      {error && <div className="text-down text-sm bg-down/10 border border-down/30 rounded-lg px-3 py-2">{error}</div>}
      <Card>
        <h3 className="font-semibold mb-3">历史成交</h3>
        {groups.length === 0 && <div className="text-muted text-sm">暂无成交记录</div>}
        {groups.map((group) => <TradeGroupRow key={`recent-${group.orderId}`} group={group} />)}
        <div className="mt-4 border-t border-border pt-4">
        <div className="flex items-center justify-between gap-3 mb-3">
          <div>
            <h3 className="font-semibold">历史成交</h3>
            <p className="text-muted text-xs mt-1">Binance Futures · 当前网络</p>
          </div>
          <input
            aria-label="选择历史月份"
            type="month"
            value={month}
            onChange={(event) => setMonth(event.target.value)}
            className="max-w-40 rounded-lg border border-border bg-transparent px-2 py-2 text-sm"
          />
        </div>
        {reportLoading && <div className="text-muted text-sm py-3">正在从 Binance 读取流水报告…</div>}
        {reportError && <div className="text-down text-sm bg-down/10 border border-down/30 rounded-lg px-3 py-2">{reportError}</div>}
        {report && !reportLoading && (
          archivedGroups.length === 0 ? (
            <div className="text-muted text-sm">该月份暂无成交记录。</div>
          ) : (
            <>
              <div className="text-muted text-xs mb-2">
                {report.year}年{report.month}月 · {openingOrderIds.size} 笔开仓订单 · {countedFills.length} 笔成交
              </div>
              {archivedGroups.map((group) => <TradeGroupRow key={`archive-${group.orderId}`} group={group} />)}
            </>
          )
        )}
        </div>
      </Card>
    </div>
  )
}
