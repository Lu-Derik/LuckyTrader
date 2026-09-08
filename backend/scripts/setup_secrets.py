"""Interactively encrypt a Binance API key/secret into backend/.env for one network.

Usage:
    python scripts/setup_secrets.py mainnet
    python scripts/setup_secrets.py testnet

Run it once per network you want to trade -- both can be configured at once and
the frontend picks which one to use per-request.
"""
import getpass
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.crypto_utils import encrypt_secret, load_or_create_master_key  # noqa: E402

BASE_DIR = os.path.join(os.path.dirname(__file__), "..")
ENV_PATH = os.path.join(BASE_DIR, ".env")
ENV_EXAMPLE_PATH = os.path.join(BASE_DIR, ".env.example")


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ("mainnet", "testnet"):
        print("Usage: python scripts/setup_secrets.py <mainnet|testnet>")
        sys.exit(1)
    network = sys.argv[1]
    prefix = "BINANCE_MAINNET" if network == "mainnet" else "BINANCE_TESTNET"

    master_key = load_or_create_master_key()

    api_key = getpass.getpass(f"Binance {network} API Key: ").strip()
    secret_key = getpass.getpass(f"Binance {network} Secret Key: ").strip()

    api_key_enc = encrypt_secret(api_key, master_key)
    secret_key_enc = encrypt_secret(secret_key, master_key)

    if not os.path.exists(ENV_PATH):
        with open(ENV_EXAMPLE_PATH) as f:
            lines = f.readlines()
    else:
        with open(ENV_PATH) as f:
            lines = f.readlines()

    def set_line(lines, key, value):
        found = False
        out = []
        for line in lines:
            if line.startswith(f"{key}="):
                out.append(f"{key}={value}\n")
                found = True
            else:
                out.append(line)
        if not found:
            out.append(f"{key}={value}\n")
        return out

    lines = set_line(lines, f"{prefix}_API_KEY_ENC", api_key_enc)
    lines = set_line(lines, f"{prefix}_SECRET_KEY_ENC", secret_key_enc)

    with open(ENV_PATH, "w") as f:
        f.writelines(lines)
    os.chmod(ENV_PATH, 0o600)

    print(f"Encrypted {network} secrets written to {ENV_PATH}")
    print("Keep master.key safe and never commit it or .env to version control.")


if __name__ == "__main__":
    main()
