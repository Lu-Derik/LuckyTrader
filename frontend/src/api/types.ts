export type Side = 'LONG' | 'SHORT'
export type OrderType = 'MARKET' | 'LIMIT'
export type SlotStatus = 'PENDING' | 'FILLED' | 'CLOSED' | 'CANCELLED'

export interface DailySlot {
  trade_date: string
  symbol: string
  side: Side
  status: SlotStatus
  entry_order_id: number
  sl_order_id: number | null
  tp_order_id: number | null
  stop_loss_price: number
  take_profit_price: number
  quantity: number
  entry_price: number | null
  created_at: string
  updated_at: string
}

export interface SlotResponse {
  slot: DailySlot | null
  // Checked live against Binance (position/open orders/trades since Beijing
  // midnight), not just the local `slot` record above -- can be true even when
  // slot is null if the local bookkeeping is missing or out of date.
  already_traded_today: boolean
}

export interface AccountInfo {
  available_usdt: number
  symbol: string
  mark_price: number
  leverage: number
}

export interface PositionRisk {
  symbol: string
  positionAmt: string
  entryPrice: string
  markPrice: string
  unRealizedProfit: string
  liquidationPrice: string
  leverage: string
  positionSide: string
}

export interface OpenOrder {
  orderId: number
  symbol: string
  side: string
  type: string
  price: string
  stopPrice: string
  origQty: string
  status: string
  time: number
}

export interface UserTrade {
  id: number
  symbol: string
  side: string
  price: string
  qty: string
  quoteQty: string
  realizedPnl: string
  commission: string
  commissionAsset: string
  time: number
}
