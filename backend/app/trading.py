import math
from datetime import datetime

from fastapi import HTTPException

from . import db
from .binance_client import BinanceFuturesClient, get_binance_client, BinanceAPIError
from .config import NETWORKS, get_settings
from .db import BEIJING_TZ


def _round_step(value: float, step: float) -> float:
    precision = max(0, -int(round(math.log10(step)))) if step < 1 else 0
    return round(math.floor(value / step) * step, precision)


# Sizing off 100% of available balance leaves no room for taker fees and market-order
# slippage between the price used to size the order and the actual fill price, which
# can make the exchange reject the order as under-margined. Keep a small buffer instead.
MARGIN_SAFETY_BUFFER = 0.98


async def _already_traded_today(client: BinanceFuturesClient, symbol: str) -> bool:
    """Whether the day's single-trade slot is used, checked against Binance itself
    rather than our local SQLite bookkeeping -- the local db is just a convenience
    cache for order ids and can drift (wiped, out of sync across instances hitting
    the same account, etc). This is the actual safety gate for the daily limit.

    Covers three ways today's slot could already be used: an open position (from
    today or still open from before), a pending entry/SL/TP order, or a trade that
    already executed today and was fully closed out (so no position/orders remain,
    but it still counts).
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
    trades_today = await client.get_user_trades(symbol, limit=50, start_time_ms=start_ms)
    return len(trades_today) > 0


async def place_entry_order(network: str, side: str, order_type: str, price: float | None,
                             stop_loss_price: float, take_profit_price: float):
    settings = get_settings()
    symbol = settings.symbol
    leverage = settings.get_leverage(network)
    client = get_binance_client(network)

    if await _already_traded_today(client, symbol):
        raise HTTPException(
            status_code=409,
            detail="Already traded today (checked live against Binance positions/orders/trades)",
        )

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
    if order_type == "LIMIT":
        order_kwargs.update(order_type="LIMIT", price=round(price, filters["pricePrecision"]))
    else:
        order_kwargs.update(order_type="MARKET")

    try:
        order = await client.place_order(**order_kwargs)
    except BinanceAPIError as e:
        raise HTTPException(502, f"Binance order rejected: {e.body}")

    db.create_slot(network, symbol, side, order["orderId"], stop_loss_price, take_profit_price, quantity)
    return order


async def cancel_pending_entry(network: str):
    slot = db.get_today_slot(network)
    if slot is None or slot["status"] != "PENDING":
        raise HTTPException(400, "No pending order to cancel")
    client = get_binance_client(network)
    try:
        await client.cancel_order(slot["symbol"], slot["entry_order_id"])
    except BinanceAPIError as e:
        if "Unknown order" not in e.body:
            raise HTTPException(502, f"Cancel failed: {e.body}")
    db.clear_slot_for_retry(network)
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
    slot = db.get_today_slot(network)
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
        db.update_slot(network, **updates)
    return {"status": "updated", **updates}


async def close_position_at_market(network: str):
    slot = db.get_today_slot(network)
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

    db.update_slot(network, status="CLOSED")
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
        slot = db.get_today_slot(network)
        if slot is None or slot["status"] not in ("PENDING", "FILLED"):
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
                db.update_slot(network, status="FILLED", sl_order_id=sl_id, tp_order_id=tp_id,
                                entry_price=entry_price)
            elif order["status"] in ("CANCELED", "EXPIRED", "REJECTED"):
                db.update_slot(network, status="CANCELLED")

        elif slot["status"] == "FILLED":
            positions = await client.get_position_risk(symbol)
            pos = next((p for p in positions if p["symbol"] == symbol), None)
            amt = float(pos["positionAmt"]) if pos else 0.0
            if amt == 0:
                for oid in (slot["sl_order_id"], slot["tp_order_id"]):
                    if oid:
                        try:
                            await client.cancel_algo_order(oid)
                        except BinanceAPIError:
                            pass
                db.update_slot(network, status="CLOSED")
