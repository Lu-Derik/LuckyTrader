import math
from datetime import datetime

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
    trades_today = await client.get_user_trades(symbol, limit=100, start_time_ms=start_ms)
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

    avg_exit_price = sum(float(t["price"]) * float(t["qty"]) for t in exit_trades) / total_qty
    dist_to_tp = abs(avg_exit_price - slot["take_profit_price"])
    dist_to_sl = abs(avg_exit_price - slot["stop_loss_price"])
    return "TAKE_PROFIT" if dist_to_tp < dist_to_sl else "STOP_LOSS"


async def _entry_order_ids_for_day(client: BinanceFuturesClient, symbol: str, network: str,
                                   start_time_ms: int, trades: list[dict]) -> set[str]:
    """Return today's opening order IDs, excluding closes of older positions.

    Reduce-only closes made by this app can be identified from Binance orders.
    Triggered TP/SL closes are identified by their algo order's actualOrderId.
    realizedPnl is a fallback for closes that have aged out of order history.
    """
    close_order_ids: set[str] = set()
    prior_slot = db.get_latest_slot_before_today(network)
    try:
        now_ms = int(datetime.now().timestamp() * 1000)
        algo_orders = await client.get_algo_orders(
            symbol, start_time_ms=now_ms - 6 * 24 * 60 * 60 * 1000, end_time_ms=now_ms
        )
        close_order_ids.update(
            str(order["actualOrderId"])
            for order in algo_orders
            if order.get("actualOrderId")
        )
    except BinanceAPIError:
        pass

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

    try:
        orders = await client.get_all_orders(symbol, start_time_ms=start_time_ms)
        close_order_ids.update(
            str(order["orderId"])
            for order in orders
            if order.get("reduceOnly") in (True, "true", "TRUE")
        )
    except BinanceAPIError:
        pass

    entry_order_ids = set()
    for trade in trades:
        order_id = str(trade["orderId"])
        if order_id in close_order_ids:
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


async def place_entry_order(network: str, side: str, order_type: str, price: float | None,
                             stop_loss_price: float, take_profit_price: float):
    settings = get_settings()
    symbol = settings.symbol
    leverage = settings.get_leverage(network)
    client = get_binance_client(network)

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
    order_kwargs = dict(symbol=symbol, side=binance_side, quantity=quantity)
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
                                    take_profit_price: float, price_precision: int) -> tuple[int, int]:
    close_side = "SELL" if side == "LONG" else "BUY"
    sl_order = await client.place_algo_order(
        symbol=symbol, side=close_side, order_type="STOP_MARKET",
        trigger_price=round(stop_loss_price, price_precision), close_position=True,
    )
    tp_order = await client.place_algo_order(
        symbol=symbol, side=close_side, order_type="TAKE_PROFIT_MARKET",
        trigger_price=round(take_profit_price, price_precision), close_position=True,
    )
    return sl_order["algoId"], tp_order["algoId"]


async def modify_stop_loss_take_profit(network: str, stop_loss_price: float | None,
                                        take_profit_price: float | None):
    slot = db.get_latest_active_slot(network)
    if slot is None or slot["status"] != "FILLED":
        raise HTTPException(400, "No open position to modify")

    client = get_binance_client(network)
    filters = await client.get_symbol_filters(slot["symbol"])
    updates = {}

    if stop_loss_price is not None and slot["sl_order_id"]:
        try:
            await client.cancel_algo_order(slot["sl_order_id"])
        except BinanceAPIError:
            pass
        close_side = "SELL" if slot["side"] == "LONG" else "BUY"
        order = await client.place_algo_order(
            symbol=slot["symbol"], side=close_side, order_type="STOP_MARKET",
            trigger_price=round(stop_loss_price, filters["pricePrecision"]), close_position=True,
        )
        updates["sl_order_id"] = order["algoId"]
        updates["stop_loss_price"] = stop_loss_price

    if take_profit_price is not None and slot["tp_order_id"]:
        try:
            await client.cancel_algo_order(slot["tp_order_id"])
        except BinanceAPIError:
            pass
        close_side = "SELL" if slot["side"] == "LONG" else "BUY"
        order = await client.place_algo_order(
            symbol=slot["symbol"], side=close_side, order_type="TAKE_PROFIT_MARKET",
            trigger_price=round(take_profit_price, filters["pricePrecision"]), close_position=True,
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
        slot = db.get_latest_active_slot(network)
        if slot is None:
            continue
        if slot["status"] not in ("PENDING", "FILLED"):
            continue

        client = get_binance_client(network)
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
                    filters["pricePrecision"],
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
