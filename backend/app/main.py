import logging
from contextlib import asynccontextmanager

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import db, trading
from .binance_client import BinanceAPIError
from .config import NETWORKS, get_settings
from .routers import orders, positions, history, market

logging.basicConfig(level=logging.INFO)
# HTTPX logs request URLs at INFO, including Binance's signed query strings.
# Keep application/scheduler logs but suppress those credential-adjacent URLs.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logger = logging.getLogger("lucky_trading")

scheduler = AsyncIOScheduler()


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    scheduler.add_job(trading.sync_daily_slot, "interval", seconds=20, id="sync_slot")
    scheduler.start()
    logger.info("LuckyTrading backend started")
    yield
    scheduler.shutdown(wait=False)


app = FastAPI(title="LuckyTrading", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_allowed_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(orders.router)
app.include_router(positions.router)
app.include_router(history.router)
app.include_router(market.router)


@app.exception_handler(BinanceAPIError)
async def binance_error_handler(request: Request, exc: BinanceAPIError):
    return JSONResponse(status_code=502, content={"detail": f"Binance API error: {exc.body}"})


@app.get("/api/health")
async def health():
    settings = get_settings()
    return {
        "status": "ok",
        "symbol": settings.symbol,
        "leverage": settings.leverage,
        # Which networks have API credentials configured -- not the credentials
        # themselves -- so the frontend can grey out an unconfigured network
        # instead of letting the user pick it and fail later.
        "networks": {n: settings.is_configured(n) for n in NETWORKS},
    }
