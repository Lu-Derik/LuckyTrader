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
    slot = db.get_today_slot(network)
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
                db.update_slot(network, entry_price=data["entry_price"])

    # The local db row is just a cache and can be missing/stale (wiped, another
    # instance traded this account, etc). PENDING/FILLED already implies the slot
    # is used; for anything else (no row, or CLOSED/CANCELLED) double-check live
    # against Binance so the frontend doesn't show the order form as available
    # when a trade already happened today by some other route.
    if data is not None and data["status"] in ("PENDING", "FILLED"):
        already_traded_today = True
    else:
        settings = get_settings()
        client = get_binance_client(network)
        already_traded_today = await trading._already_traded_today(client, settings.symbol)

    return {"slot": data, "already_traded_today": already_traded_today}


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
