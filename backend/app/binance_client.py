import hashlib
import hmac
import re
import time
from urllib.parse import urlencode

import httpx

_BAN_MSG_RE = re.compile(r"banned until (\d+)")


class BinanceFuturesClient:
    def __init__(self, api_key: str, secret_key: str, base_url: str):
        self.api_key = api_key
        self.secret_key = secret_key
        self.base_url = base_url
        self._exchange_info_cache: dict | None = None
        self._exchange_info_ts: float = 0
        # Circuit breaker: once Binance rate-limits or bans this IP (418/429/-1003),
        # stop sending requests until the ban clears instead of hammering it further.
        self._blocked_until: float = 0

    def _sign(self, params: dict) -> dict:
        params = {**params, "timestamp": int(time.time() * 1000), "recvWindow": 5000}
        query = urlencode(params, doseq=True)
        signature = hmac.new(self.secret_key.encode(), query.encode(), hashlib.sha256).hexdigest()
        params["signature"] = signature
        return params

    def _note_rate_limit(self, status_code: int, body: str, headers: httpx.Headers):
        if status_code not in (418, 429):
            return
        match = _BAN_MSG_RE.search(body)
        if match:
            self._blocked_until = int(match.group(1)) / 1000
            return
        retry_after = headers.get("Retry-After")
        if retry_after:
            self._blocked_until = time.time() + float(retry_after)
        else:
            self._blocked_until = time.time() + 30  # conservative fallback cooldown

    async def _request(self, method: str, path: str, params: dict | None = None, signed: bool = True):
        now = time.time()
        if now < self._blocked_until:
            wait = round(self._blocked_until - now)
            raise BinanceAPIError(429, f"Local cooldown active: rate-limited by Binance, retry in {wait}s")

        params = params or {}
        headers = {"X-MBX-APIKEY": self.api_key}
        if signed:
            params = self._sign(params)
        url = f"{self.base_url}{path}"
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.request(method, url, params=params, headers=headers)
            if resp.status_code >= 400:
                self._note_rate_limit(resp.status_code, resp.text, resp.headers)
                raise BinanceAPIError(resp.status_code, resp.text)
            return resp.json()

    # ---- Account ----
    async def get_balance(self) -> list[dict]:
        return await self._request("GET", "/fapi/v2/balance")

    async def get_available_usdt(self) -> float:
        balances = await self.get_balance()
        for b in balances:
            if b["asset"] == "USDT":
                return float(b["availableBalance"])
        return 0.0

    async def get_position_risk(self, symbol: str) -> list[dict]:
        return await self._request("GET", "/fapi/v2/positionRisk", {"symbol": symbol})

    async def set_leverage(self, symbol: str, leverage: int):
        return await self._request("POST", "/fapi/v1/leverage", {"symbol": symbol, "leverage": leverage})

    async def set_margin_type(self, symbol: str, margin_type: str = "CROSSED"):
        try:
            return await self._request("POST", "/fapi/v1/marginType", {"symbol": symbol, "marginType": margin_type})
        except BinanceAPIError as e:
            if "No need to change margin type" in str(e):
                return {"msg": "already set"}
            raise

    async def set_position_mode_one_way(self):
        """This app only ever holds one position at a time per symbol, so it always
        forces the account into One-way mode (account-wide setting, not per-symbol).
        Without this, an account left in Hedge mode rejects every order with -4061
        ("Order's position side does not match user's setting") because orders would
        need an explicit positionSide we never send."""
        try:
            return await self._request("POST", "/fapi/v1/positionSide/dual", {"dualSidePosition": "false"})
        except BinanceAPIError as e:
            if "No need to change position side" in str(e):
                return {"msg": "already set"}
            raise

    # ---- Market data ----
    async def get_mark_price(self, symbol: str) -> float:
        data = await self._request("GET", "/fapi/v1/premiumIndex", {"symbol": symbol}, signed=False)
        return float(data["markPrice"])

    async def get_klines(self, symbol: str, interval: str, limit: int = 2) -> list[list]:
        """Public endpoint, no signing needed. Each row is
        [openTime, open, high, low, close, volume, closeTime, ...]. The last row is
        the currently-forming (not yet closed) candle, which updates live."""
        return await self._request(
            "GET", "/fapi/v1/klines", {"symbol": symbol, "interval": interval, "limit": limit}, signed=False
        )

    async def get_exchange_info(self) -> dict:
        now = time.time()
        if self._exchange_info_cache and now - self._exchange_info_ts < 3600:
            return self._exchange_info_cache
        data = await self._request("GET", "/fapi/v1/exchangeInfo", signed=False)
        self._exchange_info_cache = data
        self._exchange_info_ts = now
        return data

    async def get_symbol_filters(self, symbol: str) -> dict:
        info = await self.get_exchange_info()
        for s in info["symbols"]:
            if s["symbol"] == symbol:
                filters = {f["filterType"]: f for f in s["filters"]}
                return {
                    "quantityPrecision": s["quantityPrecision"],
                    "pricePrecision": s["pricePrecision"],
                    "stepSize": float(filters["LOT_SIZE"]["stepSize"]),
                    "tickSize": float(filters["PRICE_FILTER"]["tickSize"]),
                    "minQty": float(filters["LOT_SIZE"]["minQty"]),
                    "minNotional": float(filters.get("MIN_NOTIONAL", {}).get("notional", 5)),
                }
        raise ValueError(f"symbol {symbol} not found")

    # ---- Orders ----
    async def place_order(self, symbol: str, side: str, order_type: str, quantity: float | None = None,
                           price: float | None = None, stop_price: float | None = None,
                           reduce_only: bool = False, close_position: bool = False,
                           time_in_force: str = "GTC", client_order_id: str | None = None) -> dict:
        params = {"symbol": symbol, "side": side, "type": order_type}
        if quantity is not None:
            params["quantity"] = quantity
        if price is not None:
            params["price"] = price
            params["timeInForce"] = time_in_force
        if stop_price is not None:
            params["stopPrice"] = stop_price
        if client_order_id:
            params["newClientOrderId"] = client_order_id
        if close_position:
            params["closePosition"] = "true"
        elif reduce_only:
            params["reduceOnly"] = "true"
        return await self._request("POST", "/fapi/v1/order", params)

    async def cancel_order(self, symbol: str, order_id: int) -> dict:
        return await self._request("DELETE", "/fapi/v1/order", {"symbol": symbol, "orderId": order_id})

    async def cancel_all_open_orders(self, symbol: str) -> dict:
        return await self._request("DELETE", "/fapi/v1/allOpenOrders", {"symbol": symbol})

    async def get_order(self, symbol: str, order_id: int) -> dict:
        return await self._request("GET", "/fapi/v1/order", {"symbol": symbol, "orderId": order_id})

    async def get_open_orders(self, symbol: str | None = None) -> list[dict]:
        params = {"symbol": symbol} if symbol else {}
        return await self._request("GET", "/fapi/v1/openOrders", params)

    async def get_all_orders(self, symbol: str, start_time_ms: int | None = None,
                             end_time_ms: int | None = None, limit: int = 1000) -> list[dict]:
        params = {"symbol": symbol, "limit": limit}
        if start_time_ms is not None:
            params["startTime"] = start_time_ms
        if end_time_ms is not None:
            params["endTime"] = end_time_ms
        return await self._request("GET", "/fapi/v1/allOrders", params)

    # ---- Algo (conditional) orders ----
    # Since 2025-12-09, Binance moved conditional order types (STOP_MARKET,
    # TAKE_PROFIT_MARKET, STOP, TAKE_PROFIT, TRAILING_STOP_MARKET) off the classic
    # /fapi/v1/order endpoint onto a dedicated Algo Order API; the classic endpoint
    # now rejects them with -4120. Entry orders (MARKET/LIMIT) are unaffected and
    # still go through place_order()/cancel_order()/get_order() above.
    async def place_algo_order(self, symbol: str, side: str, order_type: str, trigger_price: float,
                                close_position: bool = True, client_algo_id: str | None = None) -> dict:
        params = {
            "algoType": "CONDITIONAL",
            "symbol": symbol,
            "side": side,
            "type": order_type,
            "triggerPrice": trigger_price,
        }
        if close_position:
            params["closePosition"] = "true"
        if client_algo_id:
            params["clientAlgoId"] = client_algo_id
        return await self._request("POST", "/fapi/v1/algoOrder", params)

    async def cancel_algo_order(self, algo_id: int) -> dict:
        return await self._request("DELETE", "/fapi/v1/algoOrder", {"algoId": algo_id})

    async def get_algo_open_orders(self, symbol: str) -> list[dict]:
        data = await self._request("GET", "/fapi/v1/openAlgoOrders", {"symbol": symbol})
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            for key in ("orders", "algoOrders", "data"):
                if key in data:
                    return data[key]
        return []

    async def get_algo_orders(self, symbol: str, start_time_ms: int | None = None,
                              end_time_ms: int | None = None, limit: int = 1000) -> list[dict]:
        params = {"symbol": symbol, "limit": limit}
        if start_time_ms is not None:
            params["startTime"] = start_time_ms
        if end_time_ms is not None:
            params["endTime"] = end_time_ms
        data = await self._request("GET", "/fapi/v1/allAlgoOrders", params)
        return data if isinstance(data, list) else []

    async def get_algo_order(self, algo_id: int | None = None,
                             client_algo_id: str | None = None) -> dict:
        params = {}
        if algo_id is not None:
            params["algoId"] = algo_id
        if client_algo_id is not None:
            params["clientAlgoId"] = client_algo_id
        return await self._request("GET", "/fapi/v1/algoOrder", params)

    async def get_user_trades(self, symbol: str, limit: int = 100, start_time_ms: int | None = None,
                              end_time_ms: int | None = None) -> list[dict]:
        params = {"symbol": symbol, "limit": limit}
        if start_time_ms is not None:
            params["startTime"] = start_time_ms
        if end_time_ms is not None:
            params["endTime"] = end_time_ms
        return await self._request("GET", "/fapi/v1/userTrades", params)

    async def get_income_history(self, symbol: str, limit: int = 200) -> list[dict]:
        return await self._request("GET", "/fapi/v1/income", {"symbol": symbol, "limit": limit})


class BinanceAPIError(Exception):
    def __init__(self, status_code: int, body: str):
        self.status_code = status_code
        self.body = body
        super().__init__(f"Binance API error {status_code}: {body}")


_clients: dict[str, BinanceFuturesClient] = {}


def get_binance_client(network: str) -> BinanceFuturesClient:
    """One client instance per network, so each keeps its own rate-limit circuit
    breaker and exchangeInfo cache instead of sharing state across mainnet/testnet."""
    from .config import get_settings  # deferred to avoid a circular import

    if network not in _clients:
        settings = get_settings()
        api_key, secret_key, base_url = settings.get_credentials(network)
        if not api_key or not secret_key:
            raise BinanceAPIError(400, f"No API credentials configured for {network}")
        _clients[network] = BinanceFuturesClient(api_key, secret_key, base_url)
    return _clients[network]
