from fastapi import APIRouter, Depends

from .. import db, trading
from ..auth import verify_request
from ..binance_client import get_binance_client
from ..config import get_settings
from ..deps import get_network
from ..schemas import PlaceOrderRequest, ModifyStopLossTakeProfitRequest

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.get("/slot", dependencies=[Depends(verify_request)])
async def get_slot(network: str = Depends(get_network)):
    await trading.reconcile_network_state(network)
    slot = db.get_latest_active_slot(network) or db.get_today_slot(network)
    data = None
    if slot is not None:
        data = dict(slot)
        # Backfills entry_price for slots filled before this field existed.
        if data["status"] == "FILLED" and not data.get("entry_price"):
            client = get_binance_client(network)
            positions = await client.get_position_risk(data["symbol"])
            pos = next((p for p in positions if p["symbol"] == data["symbol"]), None)
            if pos and float(pos["positionAmt"]) != 0:
                data["entry_price"] = float(pos["entryPrice"])
                db.update_slot_for_date(network, data["trade_date"], entry_price=data["entry_price"])
        # Same backfill for order_price on orders that were already PENDING when that
        # field was added -- their row predates it, so it's stuck NULL until the order
        # fills/cancels. A LIMIT order still resting on the book has a real price on
        # Binance; a MARKET order has none (price == "0"), which is the correct display.
        if data["status"] == "PENDING" and data.get("order_price") is None and data.get("entry_order_id"):
            client = get_binance_client(network)
            order = await client.get_order(data["symbol"], data["entry_order_id"])
            order_price = float(order.get("price") or 0)
            if order_price > 0:
                data["order_price"] = order_price
                db.update_slot_for_date(network, data["trade_date"], order_price=order_price)

    # A local row's trade_count/close_reason are trustworthy (we set them ourselves
    # from live Binance state as things happen), so the two-trades-a-day gate can be
    # computed from it directly. Only a *missing* row needs the extra live check --
    # that's the "local db is wiped/stale" case -- so the frontend doesn't show the
    # order form as available when a trade already happened today by some other route.
    if data is None:
        settings = get_settings()
        client = get_binance_client(network)
        can_place_new_trade = not await trading._already_traded_today(client, settings.symbol, network)
    else:
        can_place_new_trade = trading.can_place_new_trade(data)
        if can_place_new_trade:
            client = get_binance_client(network)
            can_place_new_trade = not await trading._has_live_position_or_orders(client, data["symbol"])

    return {"slot": data, "can_place_new_trade": can_place_new_trade}


@router.post("", dependencies=[Depends(verify_request)])
async def place_order(body: PlaceOrderRequest, network: str = Depends(get_network)):
    return await trading.place_entry_order(
        network, body.side, body.order_type, body.price, body.stop_loss_price, body.take_profit_price
    )


@router.post("/cancel", dependencies=[Depends(verify_request)])
async def cancel_order(network: str = Depends(get_network)):
    return await trading.cancel_pending_entry(network)


@router.post("/modify-sl-tp", dependencies=[Depends(verify_request)])
async def modify_sl_tp(body: ModifyStopLossTakeProfitRequest, network: str = Depends(get_network)):
    return await trading.modify_stop_loss_take_profit(network, body.stop_loss_price, body.take_profit_price)


@router.post("/close", dependencies=[Depends(verify_request)])
async def close_position(network: str = Depends(get_network)):
    return await trading.close_position_at_market(network)
