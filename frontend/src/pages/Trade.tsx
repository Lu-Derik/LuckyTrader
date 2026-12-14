import { useState, useCallback } from 'react'
import { api, ApiError } from '../api/client'
import type { AccountInfo, DailySlot, PositionRisk, SlotResponse, Side, OrderType } from '../api/types'
import { Card, Field, Input, Button, Badge } from '../components/ui'
import { usePolling } from '../hooks/usePolling'
import { useNetworkContext, withNetwork } from '../contexts/NetworkContext'

const statusLabel: Record<string, string> = {
  PENDING: '挂单中',
  FILLED: '持仓中',
  CLOSED: '已平仓',
  CANCELLED: '已撤单',
}

const closeReasonLabel: Record<string, string> = {
  TAKE_PROFIT: '止盈平仓',
  STOP_LOSS: '止损平仓',
  MANUAL: '手动平仓',
  UNKNOWN: '已平仓',
}

export default function Trade() {
  const { network } = useNetworkContext()
  const [account, setAccount] = useState<AccountInfo | null>(null)
  const [slot, setSlot] = useState<DailySlot | null>(null)
  const [canPlaceNewTrade, setCanPlaceNewTrade] = useState(true)
  const [position, setPosition] = useState<PositionRisk | null>(null)
  const [side, setSide] = useState<Side>('LONG')
  const [orderType, setOrderType] = useState<OrderType>('MARKET')
  const [price, setPrice] = useState('')
  const [stopLoss, setStopLoss] = useState('')
  const [takeProfit, setTakeProfit] = useState('')
  const [newSl, setNewSl] = useState('')
  const [newTp, setNewTp] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [info, setInfo] = useState('')

  const refresh = useCallback(async () => {
    try {
      const [acc, slotRes] = await Promise.all([
        api.get<AccountInfo>(withNetwork('/api/positions/account', network)),
        api.get<SlotResponse>(withNetwork('/api/orders/slot', network)),
      ])
      setAccount(acc)
      setSlot(slotRes.slot)
      setCanPlaceNewTrade(slotRes.can_place_new_trade)
      if (slotRes.slot?.status === 'FILLED') {
        const positions = await api.get<PositionRisk[]>(withNetwork('/api/positions', network))
        setPosition(positions.find((p) => p.symbol === slotRes.slot!.symbol) ?? null)
      } else {
        setPosition(null)
      }
    } catch (e) {
      if (e instanceof ApiError) setError(e.message)
    }
  }, [network])

  usePolling(refresh, 20000)

  // The order form only ever shows when the backend confirms a trade is still
  // allowed today: fewer than 2 trades used, and the last close (if any) wasn't
  // a take-profit.
  const canPlaceOrder = canPlaceNewTrade

  const placeOrder = async () => {
    setError('')
    setInfo('')
    const parsedPrice = orderType === 'LIMIT' ? Number(price) : null
    const parsedSl = Number(stopLoss)
    const parsedTp = Number(takeProfit)
    if ((orderType === 'LIMIT' && !Number.isFinite(parsedPrice)) || !Number.isFinite(parsedSl) || !Number.isFinite(parsedTp)) {
      setError('价格格式不正确，请用小数点（.）而不是逗号，只能输入数字')
      return
    }
    setBusy(true)
    try {
      await api.post(withNetwork('/api/orders', network), {
        side,
        order_type: orderType,
        price: parsedPrice,
        stop_loss_price: parsedSl,
        take_profit_price: parsedTp,
      })
      setInfo('下单成功')
      await refresh()
    } catch (e) {
      if (e instanceof ApiError) setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  const cancelOrder = async () => {
    setBusy(true)
    setError('')
    try {
      await api.post(withNetwork('/api/orders/cancel', network))
      setInfo('已撤单，可重新挂单')
      await refresh()
    } catch (e) {
      if (e instanceof ApiError) setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  const modifySlTp = async () => {
    setError('')
    const parsedSl = newSl ? Number(newSl) : null
    const parsedTp = newTp ? Number(newTp) : null
    if ((newSl && !Number.isFinite(parsedSl)) || (newTp && !Number.isFinite(parsedTp))) {
      setError('价格格式不正确，请用小数点（.）而不是逗号，只能输入数字')
      return
    }
    setBusy(true)
    try {
      await api.post(withNetwork('/api/orders/modify-sl-tp', network), {
        stop_loss_price: parsedSl,
        take_profit_price: parsedTp,
      })
      setInfo('止盈止损已更新')
      setNewSl('')
      setNewTp('')
      await refresh()
    } catch (e) {
      if (e instanceof ApiError) setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  const closeNow = async () => {
    if (!confirm('确认以市价立即平仓？')) return
    setBusy(true)
    setError('')
    try {
      await api.post(withNetwork('/api/orders/close', network))
      setInfo('已市价平仓')
      await refresh()
    } catch (e) {
      if (e instanceof ApiError) setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex justify-between items-center">
          <div>
            <div className="text-xs text-muted">可用余额 (USDT)</div>
            <div className="text-xl font-semibold">{account?.available_usdt.toFixed(2) ?? '--'}</div>
          </div>
          <div className="text-right">
            <div className="text-xs text-muted">
              {account?.symbol} 标记价 · {account?.leverage}x
            </div>
            <div className="text-xl font-semibold">{account?.mark_price.toFixed(2) ?? '--'}</div>
          </div>
        </div>

        {position && (
          <div className="flex justify-between items-center mt-3 pt-3 border-t border-border">
            <div>
              <div className="text-xs text-muted">当前盈亏 (USDT)</div>
              <div className={`text-xl font-semibold ${Number(position.unRealizedProfit) >= 0 ? 'text-up' : 'text-down'}`}>
                {Number(position.unRealizedProfit) >= 0 ? '+' : ''}
                {Number(position.unRealizedProfit).toFixed(2)}
              </div>
            </div>
            <div className="text-right">
              <div className="text-xs text-muted">预估市值 (USDT)</div>
              <div className="text-xl font-semibold">
                {(Math.abs(Number(position.positionAmt)) * Number(position.markPrice)).toFixed(2)}
              </div>
            </div>
          </div>
        )}
      </Card>

      {error && <div className="text-down text-sm bg-down/10 border border-down/30 rounded-lg px-3 py-2">{error}</div>}
      {info && <div className="text-up text-sm bg-up/10 border border-up/30 rounded-lg px-3 py-2">{info}</div>}

      {!canPlaceNewTrade && !slot && (
        <div className="text-muted text-sm bg-panel-2 border border-border rounded-lg px-3 py-2">
          Binance 检测到未结束的仓位或挂单，或本地缺少今天的开仓记录。为避免重复开仓，暂不能开新仓。
        </div>
      )}

      {slot && (
        <Card>
          <div className="flex items-center justify-between mb-3">
            <h3 className="font-semibold">订单 · {slot.trade_date} · {slot.trade_count}/2 笔</h3>
            <Badge tone={slot.side === 'LONG' ? 'up' : 'down'}>
              {slot.side} ·{' '}
              {slot.status === 'CLOSED' && slot.close_reason
                ? closeReasonLabel[slot.close_reason]
                : statusLabel[slot.status]}
            </Badge>
          </div>
          <div className="grid grid-cols-2 gap-2 text-sm text-muted mb-3">
            <div>数量: {slot.quantity}</div>
            {slot.order_price != null && slot.status === 'PENDING' && (
              <div>挂单价: {slot.order_price.toFixed(2)}</div>
            )}
            {slot.entry_price != null && <div>开仓均价: {slot.entry_price.toFixed(2)}</div>}
            <div>止损: {slot.stop_loss_price}</div>
            <div>止盈: {slot.take_profit_price}</div>
          </div>

          {slot.status === 'CLOSED' && (
            <div className="text-xs text-muted">
              {slot.close_reason === 'TAKE_PROFIT'
                ? '本笔止盈平仓，今日不再允许开仓。'
                : canPlaceNewTrade
                  ? '今日还可以再开一笔。'
                  : '今日两笔额度已用完。'}
            </div>
          )}

          {slot.status === 'PENDING' && (
            <Button variant="danger" onClick={cancelOrder} disabled={busy}>
              撤销挂单
            </Button>
          )}

          {slot.status === 'FILLED' && (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <Field label="新止损价">
                  <Input value={newSl} onChange={(e) => setNewSl(e.target.value)} placeholder={String(slot.stop_loss_price)} />
                </Field>
                <Field label="新止盈价">
                  <Input value={newTp} onChange={(e) => setNewTp(e.target.value)} placeholder={String(slot.take_profit_price)} />
                </Field>
              </div>
              <div className="flex gap-3">
                <Button className="flex-1" onClick={modifySlTp} disabled={busy || (!newSl && !newTp)}>
                  更新止盈止损
                </Button>
                <Button className="flex-1" variant="danger" onClick={closeNow} disabled={busy}>
                  市价平仓
                </Button>
              </div>
            </div>
          )}
        </Card>
      )}

      {canPlaceOrder && (
        <Card>
          <h3 className="font-semibold mb-3">开仓（每日最多两笔，止盈后不再开）</h3>
          <div className="grid grid-cols-2 gap-3 mb-3">
            <Button variant={side === 'LONG' ? 'primary' : 'ghost'} onClick={() => setSide('LONG')}>
              做多 LONG
            </Button>
            <Button variant={side === 'SHORT' ? 'danger' : 'ghost'} onClick={() => setSide('SHORT')}>
              做空 SHORT
            </Button>
          </div>
          <div className="grid grid-cols-2 gap-3 mb-3">
            <Button variant={orderType === 'MARKET' ? 'primary' : 'ghost'} onClick={() => setOrderType('MARKET')}>
              市价
            </Button>
            <Button variant={orderType === 'LIMIT' ? 'primary' : 'ghost'} onClick={() => setOrderType('LIMIT')}>
              限价
            </Button>
          </div>
          {orderType === 'LIMIT' && (
            <Field label="委托价格">
              <Input value={price} onChange={(e) => setPrice(e.target.value)} placeholder="0.00" />
            </Field>
          )}
          <div className="grid grid-cols-2 gap-3">
            <Field label="止损价格 (必填)">
              <Input value={stopLoss} onChange={(e) => setStopLoss(e.target.value)} placeholder="0.00" />
            </Field>
            <Field label="止盈价格 (必填)">
              <Input value={takeProfit} onChange={(e) => setTakeProfit(e.target.value)} placeholder="0.00" />
            </Field>
          </div>
          <Button
            className="w-full mt-2"
            onClick={placeOrder}
            disabled={busy || !stopLoss || !takeProfit || (orderType === 'LIMIT' && !price)}
          >
            提交订单（{account?.leverage ?? '—'}x 全仓资金）
          </Button>
        </Card>
      )}
    </div>
  )
}
