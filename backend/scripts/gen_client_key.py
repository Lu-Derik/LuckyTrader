"""Generate an ECDSA P-256 keypair for a client terminal.

Prints the PEM public key to paste into clients.json, and saves the private
key locally for the client to import into the frontend (localStorage).

Usage: python scripts/gen_client_key.py my-phone
"""
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


def main():
    client_id = sys.argv[1] if len(sys.argv) > 1 else "client"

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

    priv_path = f"{client_id}_private_key.pem"
    pub_path = f"{client_id}_public_key.pem"

    with open(priv_path, "w") as f:
        f.write(priv_pem)
    with open(pub_path, "w") as f:
        f.write(pub_pem)

    print(f"Private key saved to {priv_path} -- import this into the client app, keep secret.")
    print(f"Public key saved to {pub_path} -- add this to clients.json on the server:\n")
    print(pub_pem)


if __name__ == "__main__":
    main()
