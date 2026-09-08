"""Generate a keypair for a new terminal and register its public key in clients.json.

Usage:
    python scripts/add_client.py <client_id> [allowed_ip ...]

With no IPs given, the client is whitelisted from any IP ("*") -- appropriate for
mobile terminals with dynamic/carrier-NAT IPs, where signature auth is the real
security boundary anyway. Pass one or more IPs to lock it down further.

Examples:
    python scripts/add_client.py my-ipad
    python scripts/add_client.py office-pc 203.0.113.10
"""
import json
import os
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

BASE_DIR = os.path.join(os.path.dirname(__file__), "..")
CLIENTS_PATH = os.path.join(BASE_DIR, "clients.json")


def main():
    if len(sys.argv) < 2:
        print("Usage: python scripts/add_client.py <client_id> [allowed_ip ...]")
        sys.exit(1)

    client_id = sys.argv[1]
    allowed_ips = sys.argv[2:] or ["*"]

    if os.path.exists(CLIENTS_PATH):
        with open(CLIENTS_PATH) as f:
            data = json.load(f)
    else:
        data = {"clients": []}

    if any(c["id"] == client_id for c in data["clients"]):
        print(f"Error: a client with id '{client_id}' already exists in {CLIENTS_PATH}")
        print("Pick a different id, or edit clients.json by hand to remove/rename it first.")
        sys.exit(1)

    private_key = ec.generate_private_key(ec.SECP256R1())
    public_key = private_key.public_key()

    priv_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()
    pub_pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode()

    data["clients"].append({
        "id": client_id,
        "public_key_pem": pub_pem,
        "allowed_ips": allowed_ips,
    })

    with open(CLIENTS_PATH, "w") as f:
        json.dump(data, f, indent=2)
        f.write("\n")

    priv_path = os.path.join(BASE_DIR, f"{client_id}_private_key.pem")
    with open(priv_path, "w") as f:
        f.write(priv_pem)
    os.chmod(priv_path, 0o600)

    print(f"Added '{client_id}' to {CLIENTS_PATH} (allowed_ips: {allowed_ips})")
    print(f"Private key saved to {priv_path}")
    print("-> Get that file onto the new terminal, paste its contents into the")
    print("   frontend's Settings page there, then delete the local copy.")


if __name__ == "__main__":
    main()
