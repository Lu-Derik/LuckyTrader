from fastapi import APIRouter, Depends, Query

from ..auth import verify_request
from ..binance_client import get_binance_client
from ..config import get_settings
from ..deps import get_network

router = APIRouter(prefix="/api/market", tags=["market"])

ALLOWED_INTERVALS = {"1m", "3m", "5m", "15m", "30m", "1h", "4h", "1d"}


@router.get("/klines", dependencies=[Depends(verify_request)])
async def get_klines(
    interval: str = Query("5m"),
    limit: int = Query(2, ge=1, le=10),
    network: str = Depends(get_network),
):
    if interval not in ALLOWED_INTERVALS:
        interval = "5m"
    settings = get_settings()
    client = get_binance_client(network)
    rows = await client.get_klines(settings.symbol, interval, limit)
    # Trim each row down to the named fields the frontend actually needs, instead
    # of Binance's raw positional array (open/high/low/close/volume plus a bunch
    # of fields no one here uses).
    return [
        {
            "open_time": r[0],
            "open": float(r[1]),
            "high": float(r[2]),
            "low": float(r[3]),
            "close": float(r[4]),
            "close_time": r[6],
        }
        for r in rows
    ]
