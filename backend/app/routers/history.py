import asyncio
import csv
import io
import json
import os
import zipfile
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query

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


@router.get("/trade-report", dependencies=[Depends(verify_request)])
async def get_trade_report(
    year: int = Query(ge=2020, le=2100),
    month: int = Query(ge=1, le=12),
    network: str = Depends(get_network),
):
    """Fetch a full month of Binance Futures fills via its async trade-history report API.

    Binance limits this report to five generations per month, so persist the
    downloaded result locally and reuse it on subsequent page loads.
    """
    settings = get_settings()
    client = get_binance_client(network)
    tz = ZoneInfo("Asia/Shanghai")
    start = datetime(year, month, 1, tzinfo=tz)
    end = datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=tz)
    start_ms = int(start.timestamp() * 1000)
    end_ms = int(end.timestamp() * 1000) - 1

    data_dir = os.path.dirname(settings.db_path)
    os.makedirs(data_dir, exist_ok=True)
    cache_path = os.path.join(data_dir, f"trade_report_{network}_{year}-{month:02d}.json")
    if os.path.exists(cache_path):
        with open(cache_path, "r", encoding="utf-8") as cache_file:
            cached_result = json.load(cache_file)
        cached_result["cached"] = True
        return cached_result

    try:
        report_request = await client._request(
            "GET", "/fapi/v1/trade/asyn", {"startTime": start_ms, "endTime": end_ms}
        )
        download_id = report_request["downloadId"]

        report_status = None
        for _ in range(60):
            report_status = await client._request(
                "GET", "/fapi/v1/trade/asyn/id", {"downloadId": download_id}
            )
            if report_status.get("status") == "completed" and report_status.get("url"):
                break
            if report_status.get("status") != "processing":
                raise HTTPException(502, f"Binance report status: {report_status.get('status', 'unknown')}")
            await asyncio.sleep(2)
        else:
            raise HTTPException(504, "Binance transaction report is still processing; retry shortly")

        async with httpx.AsyncClient(timeout=60, follow_redirects=True) as http:
            response = await http.get(report_status["url"])
            response.raise_for_status()
        if len(response.content) > 20 * 1024 * 1024:
            raise HTTPException(502, "Binance transaction report exceeded the 20 MB limit")

        records = []
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            csv_files = [name for name in archive.namelist() if name.lower().endswith(".csv")]
            for name in csv_files:
                text = archive.read(name).decode("utf-8-sig")
                for row in csv.DictReader(io.StringIO(text)):
                    fee_parts = (row.get("Fee") or "").strip().split()
                    records.append({
                        "time_utc": row.get("Time(UTC)") or row.get("Date(UTC)", ""),
                        "symbol": row.get("Symbol", ""),
                        "side": row.get("Side", ""),
                        "price": row.get("Price", "0"),
                        "qty": row.get("Quantity", "0"),
                        "quote_qty": row.get("Amount", "0"),
                        "fee": fee_parts[0] if fee_parts else "0",
                        "fee_asset": fee_parts[1] if len(fee_parts) > 1 else row.get("Fee Coin", "USDT"),
                        "realized_pnl": row.get("Realized Profit", "0"),
                        "trade_id": row.get("Trade Id", ""),
                        "order_id": row.get("Order Id", ""),
                    })
        records.sort(key=lambda record: record["time_utc"], reverse=True)
        result = {
            "network": network,
            "year": year,
            "month": month,
            "records": records,
            "cached": False,
        }
        temp_path = f"{cache_path}.{os.getpid()}.tmp"
        with open(temp_path, "w", encoding="utf-8") as cache_file:
            json.dump(result, cache_file, ensure_ascii=False)
        os.replace(temp_path, cache_path)
        return result
    except HTTPException:
        raise
    except (httpx.HTTPError, KeyError, ValueError, zipfile.BadZipFile) as exc:
        raise HTTPException(502, f"Could not fetch Binance transaction report: {exc}") from exc
