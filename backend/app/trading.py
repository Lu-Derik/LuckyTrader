import asyncio
import math
import re
import secrets
import time
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from fastapi import HTTPException

from . import db
from .binance_client import BinanceFuturesClient, get_binance_client, BinanceAPIError
from .config import NETWORKS, get_settings
from .db import BEIJING_TZ

CLOSE_REASONS = ("TAKE_PROFIT", "STOP_LOSS", "MANUAL", "UNKNOWN")


def _round_step(value: float, step: float) -> float:
    precision = max(0, -int(round(math.log10(step)))) if step < 1 else 0
    return round(math.floor(value / step) * step, precision)


# Sizing off 100% of available balance leaves no room for taker fees and market-order
# slippage between the price used to size the order and the actual fill price, which
# can make the exchange reject the order as under-margined. Keep a small buffer instead.
MARGIN_SAFETY_BUFFER = 0.98
_APP_CLIENT_ORDER_RE = re.compile(r"LT1([LS])([0-9A-Z]+)\.([0-9A-Z]+)\.([0-9a-f]{6})")
_reconcile_checked_at: dict[str, float] = {}
_reconcile_locks: dict[str, asyncio.Lock] = {}


def _base36(value: int) -> str:
    digits = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    if value == 0:
        return "0"
    encoded = ""
    while value:
        value, remainder = divmod(value, 36)
        encoded = digits[remainder] + encoded
    return encoded


def _from_base36(value: str) -> int:
    return int(value, 36)


def _round_price_to_tick(value: float, tick_size: float) -> float:
    tick = Decimal(str(tick_size))
    ticks = (Decimal(str(value)) / tick).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return float(ticks * tick)


def _app_client_order_id(side: str, stop_loss: float, take_profit: float, tick_size: float) -> str:
    tick = Decimal(str(tick_size))
    sl_ticks = int((Decimal(str(stop_loss)) / tick).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    tp_ticks = int((Decimal(str(take_profit)) / tick).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return f"LT1{side[0]}{_base36(sl_ticks)}.{_base36(tp_ticks)}.{secrets.token_hex(3)}"


def _decode_app_client_order_id(client_order_id: str | None, tick_size: float) -> dict | None:
    if not client_order_id:
        return None
    match = _APP_CLIENT_ORDER_RE.fullmatch(client_order_id)
    if not match:
        return None
    tick = Decimal(str(tick_size))
    side = "LONG" if match.group(1) == "L" else "SHORT"
    return {
        "side": side,
        "stop_loss_price": float(Decimal(_from_base36(match.group(2))) * tick),
        "take_profit_price": float(Decimal(_from_base36(match.group(3))) * tick),
    }


def _algo_client_id(entry_order_id: int, kind: str, revision: bool = False) -> str:
    suffix = f"-{secrets.token_hex(3)}" if revision else ""
    return f"LT1{kind}{entry_order_id}{suffix}"


def _timestamp_iso(timestamp_ms: int) -> str:
    return datetime.fromtimestamp(timestamp_ms / 1000, BEIJING_TZ).isoformat()


async def _already_traded_today(client: BinanceFuturesClient, symbol: str, network: str) -> bool:
    """Whether an opening order was filled today when no local day slot exists.

    An overnight position or any still-open order blocks trading regardless of
    its entry date. A TP/SL fill today for an order opened yesterday does not use
    today's trade quota.
    """
    positions = await client.get_position_risk(symbol)
    if any(p["symbol"] == symbol and float(p["positionAmt"]) != 0 for p in positions):
        return True

    if await client.get_open_orders(symbol):
        return True
    if await client.get_algo_open_orders(symbol):
        return True

    midnight_beijing = datetime.now(BEIJING_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    start_ms = int(midnight_beijing.timestamp() * 1000)
    trades_today = await client.get_user_trades(symbol, limit=1000, start_time_ms=start_ms)
    if not trades_today:
        return False
    return bool(await _entry_order_ids_for_day(client, symbol, network, start_ms, trades_today))


def can_place_new_trade(slot) -> bool:
    """The actual two-trades-a-day gate, given today's local slot row (or None).
    A trade that closed via take-profit ends the day immediately, even with only
    1 of 2 trades used; stop-loss/manual/unknown closes allow a second attempt,
    capped at trade_count 2 either way."""
    if slot is None:
        return True  # caller must separately check _already_traded_today for this case
    if slot["status"] in ("PENDING", "FILLED"):
        return False
    if slot["trade_count"] >= 2:
        return False
    if slot["close_reason"] == "TAKE_PROFIT":
        return False
    return True


async def _infer_close_reason(client: BinanceFuturesClient, symbol: str, slot,
                              start_time_ms: int | None = None) -> str:
    """Identify TP/SL from Binance's triggered algo order, with price-distance
    inference as a fallback if the order history is unavailable."""
    entry_binance_side = "BUY" if slot["side"] == "LONG" else "SELL"
    exit_side = "SELL" if entry_binance_side == "BUY" else "BUY"

    filled_at = slot["filled_at"] or slot["created_at"]
    start_ms = start_time_ms or (int(datetime.fromisoformat(filled_at).timestamp() * 1000) - 2000)

    try:
        trades = await client.get_user_trades(symbol, limit=50, start_time_ms=start_ms)
    except BinanceAPIError:
        return "UNKNOWN"

    exit_trades = [t for t in trades if t["side"] == exit_side and t["time"] >= start_ms]
    total_qty = sum(float(t["qty"]) for t in exit_trades)
    if total_qty <= 0:
        return "UNKNOWN"

    exit_order_ids = {str(trade["orderId"]) for trade in exit_trades}
    for algo_id, reason in (
        (slot["tp_order_id"], "TAKE_PROFIT"),
        (slot["sl_order_id"], "STOP_LOSS"),
    ):
        if not algo_id:
            continue
        try:
            algo = await client.get_algo_order(algo_id)
        except BinanceAPIError:
            continue
        if str(algo.get("actualOrderId", "")) in exit_order_ids:
            return reason

    try:
        orders = await client.get_all_orders(symbol, start_time_ms=start_ms)
    except BinanceAPIError:
        orders = []
    manual_order_ids = {
        str(order["orderId"])
        for order in orders
        if order.get("reduceOnly") in (True, "true", "TRUE")
    }
    if exit_order_ids & manual_order_ids:
        return "MANUAL"

    avg_exit_price = sum(float(t["price"]) * float(t["qty"]) for t in exit_trades) / total_qty
    dist_to_tp = abs(avg_exit_price - slot["take_profit_price"])
    dist_to_sl = abs(avg_exit_price - slot["stop_loss_price"])
    return "TAKE_PROFIT" if dist_to_tp < dist_to_sl else "STOP_LOSS"


async def _entry_order_ids_for_day(client: BinanceFuturesClient, symbol: str, network: str,
                                   start_time_ms: int, trades: list[dict],
                                   orders: list[dict] | None = None,
                                   algo_orders: list[dict] | None = None) -> set[str]:
    """Return today's opening order IDs, excluding closes of older positions.

    Reduce-only closes made by this app can be identified from Binance orders.
    Triggered TP/SL closes are identified by their algo order's actualOrderId.
    realizedPnl is a fallback for closes that have aged out of order history.
    """
    close_order_ids: set[str] = set()
    prior_slot = db.get_latest_slot_before_today(network)
    now_ms = int(datetime.now().timestamp() * 1000)
    if algo_orders is None:
        algo_orders = await client.get_algo_orders(
            symbol, start_time_ms=now_ms - 6 * 24 * 60 * 60 * 1000, end_time_ms=now_ms
        )
    close_order_ids.update(
        str(order["actualOrderId"])
        for order in algo_orders
        if order.get("actualOrderId")
    )

    if prior_slot and prior_slot["symbol"] == symbol:
        for algo_id in (prior_slot["sl_order_id"], prior_slot["tp_order_id"]):
            if not algo_id:
                continue
            try:
                algo = await client.get_algo_order(algo_id)
                if algo.get("actualOrderId"):
                    close_order_ids.add(str(algo["actualOrderId"]))
            except BinanceAPIError:
                pass

    tagged_entry_order_ids: set[str] = set()
    order_times: dict[str, int] = {}
    history_start_ms = max(0, start_time_ms - 6 * 24 * 60 * 60 * 1000)
    if orders is None:
        orders = await client.get_all_orders(symbol, start_time_ms=history_start_ms)
    order_times = {str(order["orderId"]): int(order.get("time") or 0) for order in orders}
    tagged_entry_order_ids.update(
        str(order["orderId"])
        for order in orders
        if int(order.get("time") or 0) >= start_time_ms
        and _APP_CLIENT_ORDER_RE.fullmatch(str(order.get("clientOrderId", "")))
    )
    close_order_ids.update(
        str(order["orderId"])
        for order in orders
        if order.get("reduceOnly") in (True, "true", "TRUE")
    )

    entry_order_ids = set()
    for trade in trades:
        order_id = str(trade["orderId"])
        # Quota follows the entry order's creation date, not the later fill date.
        # A previous-day limit order that fills today must not consume today's count.
        if order_times.get(order_id, 0) < start_time_ms:
            continue
        if order_id in close_order_ids:
            continue
        if order_id in tagged_entry_order_ids:
            entry_order_ids.add(order_id)
            continue
        if float(trade.get("realizedPnl", 0) or 0) != 0:
            continue
        entry_order_ids.add(order_id)
    return entry_order_ids


async def _has_live_position_or_orders(client: BinanceFuturesClient, symbol: str) -> bool:
    positions = await client.get_position_risk(symbol)
    if any(p["symbol"] == symbol and float(p["positionAmt"]) != 0 for p in positions):
        return True
    if await client.get_open_orders(symbol):
        return True
    return bool(await client.get_algo_open_orders(symbol))


def _find_position_entry_trade(trades: list[dict], position_amount: float) -> dict | None:
    """Walk recent fills backwards to find the fill that opened the live position."""
    current_amount = position_amount
    tolerance = max(abs(position_amount) * 1e-8, 1e-10)
    for trade in sorted(trades, key=lambda row: (row.get("time", 0), row.get("id", 0)), reverse=True):
        delta = float(trade["qty"]) * (1 if trade["side"] == "BUY" else -1)
        previous_amount = current_amount - delta
        if abs(previous_amount) <= tolerance or previous_amount * current_amount < 0:
            return trade
        current_amount = previous_amount
    return None


async def _find_position_entry_trade_from_history(
    client: BinanceFuturesClient, symbol: str, position_amount: float
) -> dict | None:
    """Search the recent three months in Binance's supported seven-day windows."""
    now_ms = int(time.time() * 1000)
    trades = await client.get_user_trades(symbol, limit=1000)
    entry = _find_position_entry_trade(trades, position_amount)
    if entry is not None:
        return entry

    seen = {str(trade.get("id", f'{trade.get("time")}:{trade.get("orderId")}:{trade.get("qty")}')) for trade in trades}
    end_ms = now_ms - 7 * 24 * 60 * 60 * 1000
    earliest_ms = now_ms - 89 * 24 * 60 * 60 * 1000
    while end_ms > earliest_ms:
        start_ms = max(earliest_ms, end_ms - 6 * 24 * 60 * 60 * 1000)
        try:
            chunk = await client.get_user_trades(
                symbol, limit=1000, start_time_ms=start_ms, end_time_ms=end_ms
            )
        except BinanceAPIError:
            break
        for trade in chunk:
            key = str(trade.get("id", f'{trade.get("time")}:{trade.get("orderId")}:{trade.get("qty")}'))
            if key not in seen:
                trades.append(trade)
                seen.add(key)
        entry = _find_position_entry_trade(trades, position_amount)
        if entry is not None:
            return entry
        end_ms = start_ms
    return None


def _find_protective_algos(algos: list[dict], entry_order_id: int, side: str,
                           known_sl_id: int | None = None,
                           known_tp_id: int | None = None) -> tuple[dict | None, dict | None]:
    close_side = "SELL" if side == "LONG" else "BUY"
    prefix_sl = f"LT1S{entry_order_id}"
    prefix_tp = f"LT1T{entry_order_id}"
    tagged_stop = tagged_tp = known_stop = known_tp = None
    stop_candidates = []
    tp_candidates = []
    close_position_algos = [
        algo for algo in algos
        if algo.get("side") == close_side and algo.get("closePosition") in (True, "true", "TRUE")
    ]
    for algo in close_position_algos:
        client_id = str(algo.get("clientAlgoId", ""))
        kind = str(algo.get("orderType") or algo.get("type") or "").upper()
        if kind.startswith("STOP"):
            stop_candidates.append(algo)
            if client_id.startswith(prefix_sl):
                tagged_stop = algo
            if known_sl_id is not None and str(algo.get("algoId")) == str(known_sl_id):
                known_stop = algo
        elif kind.startswith("TAKE_PROFIT"):
            tp_candidates.append(algo)
            if client_id.startswith(prefix_tp):
                tagged_tp = algo
            if known_tp_id is not None and str(algo.get("algoId")) == str(known_tp_id):
                known_tp = algo
    stop = tagged_stop or known_stop or (stop_candidates[0] if len(stop_candidates) == 1 else None)
    take_profit = tagged_tp or known_tp or (tp_candidates[0] if len(tp_candidates) == 1 else None)
    return stop, take_profit


async def _reconcile_missing_active_slot(network: str, client: BinanceFuturesClient, symbol: str):
    """Rebuild an order slot from Binance when another app instance placed it.

    Binance's client order id carries the entry side and protection prices, while
    Binance order/trade/algo history supplies the order ids and timestamps. This
    lets local and VPS SQLite files independently converge on the exchange state.
    """
    existing = db.get_latest_active_slot(network)
    if existing is not None:
        return existing

    positions = await client.get_position_risk(symbol)
    position = next((row for row in positions if row["symbol"] == symbol), None)
    position_amount = float(position["positionAmt"]) if position else 0.0
    open_orders = await client.get_open_orders(symbol)
    # Algo orders and exchange filters are only needed to rebuild a position.
    # Avoid those signed requests on every idle reconciliation cycle.
    open_algos = []
    filters = None

    if position_amount != 0:
        open_algos = await client.get_algo_open_orders(symbol)
        filters = await client.get_symbol_filters(symbol)
        entry_trade = await _find_position_entry_trade_from_history(client, symbol, position_amount)
        if entry_trade is not None:
            entry_order_id = int(entry_trade["orderId"])
            try:
                order = await client.get_order(symbol, entry_order_id)
            except BinanceAPIError:
                order = {}
            metadata = _decode_app_client_order_id(order.get("clientOrderId"), filters["tickSize"])
            side = "LONG" if position_amount > 0 else "SHORT"
            if metadata is None or metadata["side"] == side:
                stop_algo, tp_algo = _find_protective_algos(open_algos, entry_order_id, side)
                stop_price = metadata["stop_loss_price"] if metadata else 0.0
                tp_price = metadata["take_profit_price"] if metadata else 0.0
                if stop_algo:
                    stop_price = float(stop_algo.get("triggerPrice") or stop_price)
                if tp_algo:
                    tp_price = float(tp_algo.get("triggerPrice") or tp_price)
                order_time = int(order.get("time") or entry_trade["time"])
                trade_date = datetime.fromtimestamp(order_time / 1000, BEIJING_TZ).strftime("%Y-%m-%d")
                existing_day = db.get_slot_for_date(network, trade_date)
                status = "PENDING" if order.get("status") in ("NEW", "PARTIALLY_FILLED") else "FILLED"
                trade_count = max(int(existing_day["trade_count"]) if existing_day else 0, int(status == "FILLED"))
                if trade_date == db.beijing_today_str():
                    day_start = datetime.now(BEIJING_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
                    day_trades = await client.get_user_trades(
                        symbol, limit=1000, start_time_ms=int(day_start.timestamp() * 1000)
                    )
                    day_entry_ids = await _entry_order_ids_for_day(
                        client, symbol, network, int(day_start.timestamp() * 1000), day_trades
                    )
                    if status == "PENDING":
                        day_entry_ids.discard(str(entry_order_id))
                    trade_count = max(trade_count, len(day_entry_ids))

                slot = {
                    "trade_date": trade_date,
                    "network": network,
                    "symbol": symbol,
                    "side": side,
                    "status": status,
                    "entry_order_id": entry_order_id,
                    "sl_order_id": int(stop_algo["algoId"]) if stop_algo else None,
                    "tp_order_id": int(tp_algo["algoId"]) if tp_algo else None,
                    "stop_loss_price": stop_price,
                    "take_profit_price": tp_price,
                    "quantity": float(order.get("origQty") or abs(position_amount)),
                    "order_price": float(order.get("price") or 0) or None,
                    "entry_price": float(order.get("avgPrice") or position.get("entryPrice") or 0) or None,
                    "filled_at": _timestamp_iso(int(order.get("updateTime") or entry_trade["time"])),
                    "trade_count": trade_count,
                    "close_reason": None,
                    "created_at": _timestamp_iso(order_time),
                }
                if db.upsert_slot_from_exchange(slot):
                    if status == "FILLED" and metadata and (stop_algo is None or tp_algo is None):
                        sl_id, tp_id = await _place_protective_orders(
                            client, symbol, side, slot["stop_loss_price"], slot["take_profit_price"],
                            entry_order_id, filters["tickSize"],
                        )
                        db.update_slot_for_date(
                            network, trade_date, sl_order_id=sl_id, tp_order_id=tp_id
                        )
                    return db.get_latest_active_slot(network)

    # A still-resting entry order has no user trade yet, so find it in openOrders.
    if open_orders:
        filters = filters or await client.get_symbol_filters(symbol)
    for order in sorted(open_orders, key=lambda row: row.get("time", 0)):
        metadata = _decode_app_client_order_id(order.get("clientOrderId"), filters["tickSize"])
        if metadata is None:
            continue
        order_time = int(order.get("time") or int(datetime.now().timestamp() * 1000))
        trade_date = datetime.fromtimestamp(order_time / 1000, BEIJING_TZ).strftime("%Y-%m-%d")
        day_slot = db.get_slot_for_date(network, trade_date)
        trade_count = int(day_slot["trade_count"]) if day_slot else 0
        if trade_date == db.beijing_today_str():
            day_start = datetime.now(BEIJING_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
            day_start_ms = int(day_start.timestamp() * 1000)
            day_trades = await client.get_user_trades(symbol, limit=1000, start_time_ms=day_start_ms)
            day_entry_ids = await _entry_order_ids_for_day(
                client, symbol, network, day_start_ms, day_trades
            )
            trade_count = max(trade_count, len(day_entry_ids))
        slot = {
            "trade_date": trade_date,
            "network": network,
            "symbol": symbol,
            "side": metadata["side"],
            "status": "PENDING",
            "entry_order_id": int(order["orderId"]),
            "sl_order_id": None,
            "tp_order_id": None,
            "stop_loss_price": metadata["stop_loss_price"],
            "take_profit_price": metadata["take_profit_price"],
            "quantity": float(order.get("origQty") or 0),
            "order_price": float(order.get("price") or 0) or None,
            "entry_price": None,
            "filled_at": None,
            "trade_count": trade_count,
            "close_reason": None,
            "created_at": _timestamp_iso(order_time),
        }
        if db.upsert_slot_from_exchange(slot):
            return db.get_latest_active_slot(network)
    return None


async def _reconcile_closed_today_slot(network: str, client: BinanceFuturesClient, symbol: str):
    """Rebuild today's closed trade summary if the other instance placed it."""
    start = datetime.now(BEIJING_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    start_ms = int(start.timestamp() * 1000)
    trades = await client.get_user_trades(symbol, limit=1000, start_time_ms=start_ms)
    if not trades:
        return None
    recent_orders = await client.get_all_orders(
        symbol, start_time_ms=max(0, start_ms - 6 * 24 * 60 * 60 * 1000), limit=1000
    )
    now_ms = int(datetime.now().timestamp() * 1000)
    try:
        algo_orders = await client.get_algo_orders(
            symbol, start_time_ms=max(0, now_ms - 6 * 24 * 60 * 60 * 1000), end_time_ms=now_ms
        )
    except BinanceAPIError:
        algo_orders = []
    entry_ids = await _entry_order_ids_for_day(
        client, symbol, network, start_ms, trades,
        orders=recent_orders, algo_orders=algo_orders,
    )
    if not entry_ids:
        return None

    entry_orders = [
        order for order in recent_orders
        if str(order.get("orderId")) in entry_ids
        and int(order.get("time") or 0) >= start_ms
        and float(order.get("executedQty") or 0) > 0
    ]
    if not entry_orders:
        return None

    # If a position/order is still live, the active-slot recovery owns it.
    positions = await client.get_position_risk(symbol)
    if any(p["symbol"] == symbol and float(p["positionAmt"]) != 0 for p in positions):
        return None
    if await client.get_open_orders(symbol):
        return None

    latest = max(entry_orders, key=lambda order: int(order.get("time") or 0))
    entry_id = str(latest["orderId"])
    side = "LONG" if latest["side"] == "BUY" else "SHORT"
    close_side = "SELL" if side == "LONG" else "BUY"
    entry_time = int(latest.get("time") or start_ms)
    exit_trades = [
        trade for trade in trades
        if str(trade["orderId"]) != entry_id
        and trade["side"] == close_side
        and int(trade.get("time") or 0) >= entry_time
    ]
    if not exit_trades:
        return None

    exit_ids = {str(trade["orderId"]) for trade in exit_trades}
    triggered = [algo for algo in algo_orders if str(algo.get("actualOrderId", "")) in exit_ids]
    reason = None
    for algo in triggered:
        kind = str(algo.get("orderType") or algo.get("type") or "").upper()
        if kind.startswith("TAKE_PROFIT"):
            reason = "TAKE_PROFIT"
            break
        if kind.startswith("STOP"):
            reason = "STOP_LOSS"
    if reason is None:
        reduce_order_ids = {
            str(order["orderId"]) for order in recent_orders
            if order.get("reduceOnly") in (True, "true", "TRUE")
        }
        if exit_ids & reduce_order_ids:
            reason = "MANUAL"

    filters = await client.get_symbol_filters(symbol)
    metadata = _decode_app_client_order_id(latest.get("clientOrderId"), filters["tickSize"])
    if metadata:
        stop_price = metadata["stop_loss_price"]
        tp_price = metadata["take_profit_price"]
    else:
        stop_price = tp_price = 0.0
    if reason is None and stop_price > 0 and tp_price > 0:
        exit_qty = sum(float(trade["qty"]) for trade in exit_trades)
        avg_exit_price = sum(float(trade["price"]) * float(trade["qty"]) for trade in exit_trades) / exit_qty
        reason = "TAKE_PROFIT" if abs(avg_exit_price - tp_price) < abs(avg_exit_price - stop_price) else "STOP_LOSS"
    reason = reason or "UNKNOWN"
    stop_algo, tp_algo = _find_protective_algos(algo_orders, int(entry_id), side)
    for algo in triggered:
        kind = str(algo.get("orderType") or algo.get("type") or "").upper()
        if kind.startswith("STOP"):
            stop_algo = algo
        elif kind.startswith("TAKE_PROFIT"):
            tp_algo = algo
    if stop_algo:
        stop_price = float(stop_algo.get("triggerPrice") or stop_price)
    if tp_algo:
        tp_price = float(tp_algo.get("triggerPrice") or tp_price)

    entry_fills = [
        trade for trade in trades
        if str(trade["orderId"]) == entry_id and trade["side"] == latest["side"]
    ]
    entry_qty = sum(float(trade["qty"]) for trade in entry_fills)
    entry_price = (
        sum(float(trade["price"]) * float(trade["qty"]) for trade in entry_fills) / entry_qty
        if entry_qty else float(latest.get("avgPrice") or 0)
    )
    existing_day = db.get_slot_for_date(network, db.beijing_today_str())
    count = max(len(entry_ids), int(existing_day["trade_count"]) if existing_day else 0)
    slot = {
        "trade_date": db.beijing_today_str(),
        "network": network,
        "symbol": symbol,
        "side": side,
        "status": "CLOSED",
        "entry_order_id": int(entry_id),
        "sl_order_id": int(stop_algo["algoId"]) if stop_algo and stop_algo.get("algoId") else None,
        "tp_order_id": int(tp_algo["algoId"]) if tp_algo and tp_algo.get("algoId") else None,
        "stop_loss_price": stop_price,
        "take_profit_price": tp_price,
        "quantity": float(latest.get("origQty") or entry_qty or 0),
        "order_price": float(latest.get("price") or 0) or None,
        "entry_price": entry_price or None,
        "filled_at": _timestamp_iso(int(latest.get("updateTime") or entry_time)),
        "trade_count": count,
        "close_reason": reason,
        "created_at": _timestamp_iso(entry_time),
    }
    if db.upsert_slot_from_exchange(slot):
        return db.get_today_slot(network)
    return None


async def _refresh_active_slot_from_binance(network: str, client: BinanceFuturesClient, slot):
    """Refresh SL/TP ids and prices changed by the other app instance."""
    if slot["status"] != "FILLED":
        return slot
    positions = await client.get_position_risk(slot["symbol"])
    position = next((row for row in positions if row["symbol"] == slot["symbol"]), None)
    if position is None or float(position["positionAmt"]) == 0:
        return slot
    expected_sign = 1 if slot["side"] == "LONG" else -1
    if float(position["positionAmt"]) * expected_sign <= 0:
        return slot
    algos = await client.get_algo_open_orders(slot["symbol"])
    stop, take_profit = _find_protective_algos(
        algos, slot["entry_order_id"], slot["side"], slot["sl_order_id"], slot["tp_order_id"]
    )
    updates = {}
    if stop:
        stop_id = int(stop["algoId"])
        stop_price = float(stop.get("triggerPrice") or slot["stop_loss_price"])
        if stop_id != slot["sl_order_id"]:
            updates["sl_order_id"] = stop_id
        if stop_price != slot["stop_loss_price"]:
            updates["stop_loss_price"] = stop_price
    if take_profit:
        tp_id = int(take_profit["algoId"])
        tp_price = float(take_profit.get("triggerPrice") or slot["take_profit_price"])
        if tp_id != slot["tp_order_id"]:
            updates["tp_order_id"] = tp_id
        if tp_price != slot["take_profit_price"]:
            updates["take_profit_price"] = tp_price
    if updates:
        db.update_slot_for_date(network, slot["trade_date"], **updates)
        return db.get_slot_for_date(network, slot["trade_date"])
    return slot


async def reconcile_network_state(network: str):
    """Refresh this instance's active slot from Binance, its shared authority."""
    lock = _reconcile_locks.setdefault(network, asyncio.Lock())
    async with lock:
        active = db.get_latest_active_slot(network)
        now = time.monotonic()
        if now - _reconcile_checked_at.get(network, 0) < 10:
            return active
        _reconcile_checked_at[network] = now
        client = get_binance_client(network)
        if active is not None:
            return await _refresh_active_slot_from_binance(network, client, active)
        settings = get_settings()
        active = await _reconcile_missing_active_slot(network, client, settings.symbol)
        if active is not None:
            return active
        return await _reconcile_closed_today_slot(network, client, settings.symbol)


async def place_entry_order(network: str, side: str, order_type: str, price: float | None,
                             stop_loss_price: float, take_profit_price: float):
    settings = get_settings()
    symbol = settings.symbol
    leverage = settings.get_leverage(network)
    client = get_binance_client(network)

    await reconcile_network_state(network)
    slot = db.get_today_slot(network)
    active_slot = db.get_latest_active_slot(network)
    if active_slot is not None:
        reason = "pending order" if active_slot["status"] == "PENDING" else "open position"
        raise HTTPException(status_code=409, detail=f"An active {reason} from {active_slot['trade_date']} already exists")
    if slot is None:
        if await _already_traded_today(client, symbol, network):
            raise HTTPException(
                status_code=409,
                detail="Already traded today (checked live against Binance, no local record)",
            )
    elif not can_place_new_trade(slot):
        if slot["status"] in ("PENDING", "FILLED"):
            detail = "Today's slot already has an active order/position"
        elif slot["close_reason"] == "TAKE_PROFIT":
            detail = "Today's trade closed via take-profit; no more trades today"
        else:
            detail = "Already used both of today's two trades"
        raise HTTPException(status_code=409, detail=detail)

    if slot is not None and can_place_new_trade(slot) and await _has_live_position_or_orders(client, symbol):
        raise HTTPException(status_code=409, detail="An open position or pending order already exists")

    if side == "LONG":
        if stop_loss_price >= (price or float("inf")) and order_type == "LIMIT":
            raise HTTPException(400, "stop_loss_price must be below entry price for LONG")
        if take_profit_price <= (price or 0) and order_type == "LIMIT":
            raise HTTPException(400, "take_profit_price must be above entry price for LONG")
    else:
        if order_type == "LIMIT" and stop_loss_price <= price:
            raise HTTPException(400, "stop_loss_price must be above entry price for SHORT")
        if order_type == "LIMIT" and take_profit_price >= price:
            raise HTTPException(400, "take_profit_price must be below entry price for SHORT")

    await client.set_position_mode_one_way()
    await client.set_margin_type(symbol, "CROSSED")
    await client.set_leverage(symbol, leverage)

    filters = await client.get_symbol_filters(symbol)
    available = await client.get_available_usdt()
    ref_price = price if order_type == "LIMIT" else await client.get_mark_price(symbol)

    raw_qty = (available * MARGIN_SAFETY_BUFFER * leverage) / ref_price
    quantity = _round_step(raw_qty, filters["stepSize"])
    if quantity < filters["minQty"] or quantity * ref_price < filters["minNotional"]:
        raise HTTPException(400, "Available balance too small to open a position under exchange minimums")

    binance_side = "BUY" if side == "LONG" else "SELL"
    client_order_id = _app_client_order_id(
        side, stop_loss_price, take_profit_price, filters["tickSize"]
    )
    if len(client_order_id) > 36:
        raise HTTPException(400, "Price range is too large to encode for cross-instance order sync")
    order_kwargs = dict(
        symbol=symbol,
        side=binance_side,
        quantity=quantity,
        client_order_id=client_order_id,
    )
    order_price = None
    if order_type == "LIMIT":
        order_price = round(price, filters["pricePrecision"])
        order_kwargs.update(order_type="LIMIT", price=order_price)
    else:
        order_kwargs.update(order_type="MARKET")

    try:
        order = await client.place_order(**order_kwargs)
    except BinanceAPIError as e:
        raise HTTPException(502, f"Binance order rejected: {e.body}")

    db.create_slot(network, symbol, side, order["orderId"], stop_loss_price, take_profit_price, quantity,
                    order_price=order_price)
    return order


async def cancel_pending_entry(network: str):
    slot = db.get_latest_active_slot(network)
    if slot is None or slot["status"] != "PENDING":
        raise HTTPException(400, "No pending order to cancel")
    client = get_binance_client(network)
    try:
        await client.cancel_order(slot["symbol"], slot["entry_order_id"])
    except BinanceAPIError as e:
        if "Unknown order" not in e.body:
            raise HTTPException(502, f"Cancel failed: {e.body}")
    db.abandon_pending_for_date(network, slot["trade_date"])
    return {"status": "cancelled"}


async def _place_protective_orders(client, symbol: str, side: str, stop_loss_price: float,
                                    take_profit_price: float, entry_order_id: int,
                                    tick_size: float) -> tuple[int, int]:
    close_side = "SELL" if side == "LONG" else "BUY"
    open_algos = await client.get_algo_open_orders(symbol)

    async def ensure(kind: str, order_type: str, trigger_price: float) -> dict:
        client_algo_id = _algo_client_id(entry_order_id, kind)
        existing = next((
            algo for algo in open_algos
            if str(algo.get("clientAlgoId", "")).startswith(client_algo_id)
            and str(algo.get("orderType") or algo.get("type") or "").upper() == order_type
        ), None)
        if existing:
            return existing
        legacy_matches = [
            algo for algo in open_algos
            if algo.get("side") == close_side
            and algo.get("closePosition") in (True, "true", "TRUE")
            and str(algo.get("orderType") or algo.get("type") or "").upper() == order_type
        ]
        if legacy_matches:
            return min(
                legacy_matches,
                key=lambda algo: abs(float(algo.get("triggerPrice") or trigger_price) - trigger_price),
            )
        try:
            return await client.place_algo_order(
                symbol=symbol, side=close_side, order_type=order_type,
                trigger_price=trigger_price, close_position=True, client_algo_id=client_algo_id,
            )
        except BinanceAPIError:
            # Two app instances may both notice a fill. Deterministic clientAlgoId
            # makes the second placement idempotent; read back the first instance's
            # order instead of creating duplicate protection.
            existing = await client.get_algo_order(client_algo_id=client_algo_id)
            if str(existing.get("algoStatus", "")).upper() in ("NEW", "WORKING", "0"):
                return existing
            raise

    sl_order = await ensure("S", "STOP_MARKET", _round_price_to_tick(stop_loss_price, tick_size))
    tp_order = await ensure("T", "TAKE_PROFIT_MARKET", _round_price_to_tick(take_profit_price, tick_size))
    return sl_order["algoId"], tp_order["algoId"]


async def modify_stop_loss_take_profit(network: str, stop_loss_price: float | None,
                                        take_profit_price: float | None):
    slot = db.get_latest_active_slot(network)
    if slot is None or slot["status"] != "FILLED":
        raise HTTPException(400, "No open position to modify")

    client = get_binance_client(network)
    filters = await client.get_symbol_filters(slot["symbol"])
    updates = {}

    if stop_loss_price is not None:
        if slot["sl_order_id"]:
            try:
                await client.cancel_algo_order(slot["sl_order_id"])
            except BinanceAPIError:
                pass
        close_side = "SELL" if slot["side"] == "LONG" else "BUY"
        order = await client.place_algo_order(
            symbol=slot["symbol"], side=close_side, order_type="STOP_MARKET",
            trigger_price=_round_price_to_tick(stop_loss_price, filters["tickSize"]), close_position=True,
            client_algo_id=_algo_client_id(slot["entry_order_id"], "S", revision=True),
        )
        updates["sl_order_id"] = order["algoId"]
        updates["stop_loss_price"] = stop_loss_price

    if take_profit_price is not None:
        if slot["tp_order_id"]:
            try:
                await client.cancel_algo_order(slot["tp_order_id"])
            except BinanceAPIError:
                pass
        close_side = "SELL" if slot["side"] == "LONG" else "BUY"
        order = await client.place_algo_order(
            symbol=slot["symbol"], side=close_side, order_type="TAKE_PROFIT_MARKET",
            trigger_price=_round_price_to_tick(take_profit_price, filters["tickSize"]), close_position=True,
            client_algo_id=_algo_client_id(slot["entry_order_id"], "T", revision=True),
        )
        updates["tp_order_id"] = order["algoId"]
        updates["take_profit_price"] = take_profit_price

    if updates:
        db.update_slot_for_date(network, slot["trade_date"], **updates)
    return {"status": "updated", **updates}


async def close_position_at_market(network: str):
    slot = db.get_latest_active_slot(network)
    if slot is None or slot["status"] != "FILLED":
        raise HTTPException(400, "No open position to close")

    client = get_binance_client(network)
    symbol = slot["symbol"]

    for oid in (slot["sl_order_id"], slot["tp_order_id"]):
        if oid:
            try:
                await client.cancel_algo_order(oid)
            except BinanceAPIError:
                pass

    positions = await client.get_position_risk(symbol)
    pos = next((p for p in positions if p["symbol"] == symbol), None)
    amt = float(pos["positionAmt"]) if pos else 0.0
    if amt != 0:
        close_side = "SELL" if amt > 0 else "BUY"
        await client.place_order(
            symbol=symbol, side=close_side, order_type="MARKET",
            quantity=abs(amt), reduce_only=True,
        )

    db.update_slot_for_date(network, slot["trade_date"], status="CLOSED", close_reason="MANUAL")
    return {"status": "closed"}


async def sync_daily_slot():
    """Poll Binance to advance today's slot state machine for every configured
    network (mainnet and testnet are tracked independently):
    PENDING -> FILLED (entry order filled; place SL/TP)
    FILLED -> CLOSED (position flat; SL/TP triggered or externally closed)
    """
    settings = get_settings()
    for network in NETWORKS:
        if not settings.is_configured(network):
            continue
        client = get_binance_client(network)
        try:
            await reconcile_network_state(network)
        except BinanceAPIError:
            continue
        slot = db.get_latest_active_slot(network)
        if slot is None:
            continue
        if slot["status"] not in ("PENDING", "FILLED"):
            continue

        symbol = slot["symbol"]

        if slot["status"] == "PENDING":
            try:
                order = await client.get_order(symbol, slot["entry_order_id"])
            except BinanceAPIError:
                continue
            if order["status"] == "FILLED":
                filters = await client.get_symbol_filters(symbol)
                sl_id, tp_id = await _place_protective_orders(
                    client, symbol, slot["side"], slot["stop_loss_price"], slot["take_profit_price"],
                    slot["entry_order_id"], filters["tickSize"],
                )
                entry_price = float(order.get("avgPrice") or 0) or None
                db.update_slot_for_date(network, slot["trade_date"], status="FILLED", sl_order_id=sl_id, tp_order_id=tp_id,
                                        entry_price=entry_price, filled_at=datetime.now(BEIJING_TZ).isoformat(),
                                        trade_count=slot["trade_count"] + 1)
            elif order["status"] in ("CANCELED", "EXPIRED", "REJECTED"):
                db.abandon_pending_for_date(network, slot["trade_date"])

        elif slot["status"] == "FILLED":
            positions = await client.get_position_risk(symbol)
            pos = next((p for p in positions if p["symbol"] == symbol), None)
            amt = float(pos["positionAmt"]) if pos else 0.0
            if amt == 0:
                close_reason = await _infer_close_reason(client, symbol, slot)
                for oid in (slot["sl_order_id"], slot["tp_order_id"]):
                    if oid:
                        try:
                            await client.cancel_algo_order(oid)
                        except BinanceAPIError:
                            pass
                db.update_slot_for_date(network, slot["trade_date"], status="CLOSED", close_reason=close_reason)
