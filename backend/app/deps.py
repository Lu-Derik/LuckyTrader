from fastapi import HTTPException, Query

from .config import NETWORKS, get_settings


async def get_network(network: str = Query(..., description="mainnet or testnet")) -> str:
    if network not in NETWORKS:
        raise HTTPException(400, f"network must be one of {NETWORKS}")
    if not get_settings().is_configured(network):
        raise HTTPException(400, f"No API credentials configured for {network}")
    return network
