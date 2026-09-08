import json
import os
from functools import lru_cache
from typing import Literal

from dotenv import load_dotenv

from .crypto_utils import decrypt_secret, load_or_create_master_key

BASE_DIR = os.path.dirname(os.path.dirname(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

Network = Literal["mainnet", "testnet"]
NETWORKS: tuple[Network, ...] = ("mainnet", "testnet")

NETWORK_BASE_URLS: dict[Network, str] = {
    "mainnet": "https://fapi.binance.com",
    "testnet": "https://testnet.binancefuture.com",
}


class Settings:
    def __init__(self):
        master_key = load_or_create_master_key()

        def decrypt(env_var: str) -> str:
            enc = os.getenv(env_var, "")
            return decrypt_secret(enc, master_key) if enc else ""

        # Mainnet and testnet are entirely separate Binance accounts with their own
        # API key/secret; both can be configured at once and selected per-request
        # from the frontend, so testing on testnet never risks touching mainnet funds.
        self.binance_credentials: dict[Network, tuple[str, str]] = {
            "mainnet": (decrypt("BINANCE_MAINNET_API_KEY_ENC"), decrypt("BINANCE_MAINNET_SECRET_KEY_ENC")),
            "testnet": (decrypt("BINANCE_TESTNET_API_KEY_ENC"), decrypt("BINANCE_TESTNET_SECRET_KEY_ENC")),
        }

        self.symbol = os.getenv("SYMBOL", "ETHUSDT")
        # Leverage is per-network: Binance caps some accounts (e.g. sub-accounts) to
        # lower max leverage than a master account, so mainnet and testnet may need
        # different values even though they trade the same symbol. LEVERAGE (no
        # suffix) is the fallback for whichever of the two isn't set explicitly.
        default_leverage = os.getenv("LEVERAGE", "10")
        self.leverage: dict[Network, int] = {
            "mainnet": int(os.getenv("LEVERAGE_MAINNET", default_leverage)),
            "testnet": int(os.getenv("LEVERAGE_TESTNET", default_leverage)),
        }

        self.host = os.getenv("HOST", "0.0.0.0")
        self.port = int(os.getenv("PORT", "8000"))

        self.clients_file = os.path.join(BASE_DIR, os.getenv("CLIENTS_FILE", "clients.json"))
        self.auth_timestamp_window = int(os.getenv("AUTH_TIMESTAMP_WINDOW", "60"))

        # Comma-separated list of origins allowed to call the API cross-origin.
        # Defaults to "*" for local dev (Vite's dev server calls across ports);
        # set to the real deployed origin(s) in production for defense in depth --
        # request auth doesn't depend on CORS, but there's no reason to leave it open.
        raw_origins = os.getenv("CORS_ALLOWED_ORIGINS", "*")
        self.cors_allowed_origins = [o.strip() for o in raw_origins.split(",") if o.strip()]

        self.db_path = os.path.join(BASE_DIR, "data", "trading.db")

    def get_credentials(self, network: Network) -> tuple[str, str, str]:
        api_key, secret_key = self.binance_credentials[network]
        return api_key, secret_key, NETWORK_BASE_URLS[network]

    def get_leverage(self, network: Network) -> int:
        return self.leverage[network]

    def is_configured(self, network: Network) -> bool:
        api_key, secret_key = self.binance_credentials[network]
        return bool(api_key and secret_key)

    def load_clients(self) -> list[dict]:
        if not os.path.exists(self.clients_file):
            return []
        with open(self.clients_file, "r") as f:
            return json.load(f).get("clients", [])


@lru_cache
def get_settings() -> Settings:
    return Settings()
