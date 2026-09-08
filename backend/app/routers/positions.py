from fastapi import APIRouter, Depends

from ..auth import verify_request
from ..binance_client import get_binance_client
from ..config import get_settings
from ..deps import get_network

router = APIRouter(prefix="/api/positions", tags=["positions"])


@router.get("", dependencies=[Depends(verify_request)])
async def get_positions(network: str = Depends(get_network)):
    settings = get_settings()
    client = get_binance_client(network)
    positions = await client.get_position_risk(settings.symbol)
    return [p for p in positions if float(p["positionAmt"]) != 0]


def _normalize_algo_order(o: dict) -> dict:
    """Adapt an /fapi/v1/openAlgoOrders entry to the same shape the classic
    /fapi/v1/openOrders entries use, so the frontend can render both uniformly."""
    return {
        "orderId": o.get("algoId"),
        "symbol": o.get("symbol"),
        "side": o.get("side"),
        "type": o.get("orderType", o.get("type")),
        "price": o.get("price", "0"),
        "stopPrice": o.get("triggerPrice", "0"),
        "origQty": o.get("quantity") or ("closePosition" if o.get("closePosition") else "0"),
        "status": o.get("algoStatus", "NEW"),
        "time": o.get("createTime", 0),
    }


@router.get("/open-orders", dependencies=[Depends(verify_request)])
async def get_open_orders(network: str = Depends(get_network)):
    settings = get_settings()
    client = get_binance_client(network)
    classic = await client.get_open_orders(settings.symbol)
    algo = await client.get_algo_open_orders(settings.symbol)
    return classic + [_normalize_algo_order(o) for o in algo]


@router.get("/account", dependencies=[Depends(verify_request)])
async def get_account(network: str = Depends(get_network)):
    client = get_binance_client(network)
    settings = get_settings()
    balance = await client.get_available_usdt()
    mark_price = await client.get_mark_price(settings.symbol)
    return {"available_usdt": balance, "symbol": settings.symbol, "mark_price": mark_price,
            "leverage": settings.get_leverage(network)}
