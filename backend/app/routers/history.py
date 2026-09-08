from fastapi import APIRouter, Depends

from ..auth import verify_request
from ..binance_client import get_binance_client
from ..config import get_settings
from ..deps import get_network

router = APIRouter(prefix="/api/history", tags=["history"])


@router.get("/trades", dependencies=[Depends(verify_request)])
async def get_trades(limit: int = 100, network: str = Depends(get_network)):
    settings = get_settings()
    client = get_binance_client(network)
    trades = await client.get_user_trades(settings.symbol, limit=limit)
    return sorted(trades, key=lambda t: t["time"], reverse=True)


@router.get("/income", dependencies=[Depends(verify_request)])
async def get_income(limit: int = 200, network: str = Depends(get_network)):
    settings = get_settings()
    client = get_binance_client(network)
    income = await client.get_income_history(settings.symbol, limit=limit)
    return sorted(income, key=lambda i: i["time"], reverse=True)
