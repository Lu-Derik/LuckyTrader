export type Side = 'LONG' | 'SHORT'
export type OrderType = 'MARKET' | 'LIMIT'
export type SlotStatus = 'PENDING' | 'FILLED' | 'CLOSED' | 'CANCELLED'
export type CloseReason = 'TAKE_PROFIT' | 'STOP_LOSS' | 'MANUAL' | 'UNKNOWN' | null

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
  order_price: number | null
  entry_price: number | null
  filled_at: string | null
  trade_count: number
  close_reason: CloseReason
  created_at: string
  updated_at: string
}

export interface SlotResponse {
  slot: DailySlot | null
  // The real two-trades-a-day gate: false once today's trade closed via take-
  // profit, or once 2 trades have been used, or while an order/position is
  // active. Checked live against Binance when `slot` is null (local bookkeeping
  // missing/stale), otherwise derived from slot's trade_count/close_reason.
  can_place_new_trade: boolean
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

export interface Kline {
  open_time: number
  open: number
  high: number
  low: number
  close: number
  close_time: number
}

export interface UserTrade {
  id: number | string
  orderId: number | string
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

export interface BinanceTradeRecord {
  time_utc: string
  symbol: string
  side: string
  price: string
  qty: string
  quote_qty: string
  fee: string
  fee_asset: string
  realized_pnl: string
  trade_id: string
  order_id: string
}

export interface BinanceTradeReport {
  network: 'mainnet' | 'testnet'
  year: number
  month: number
  records: BinanceTradeRecord[]
  cached: boolean
}
