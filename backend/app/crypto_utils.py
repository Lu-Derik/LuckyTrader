"""Encryption for secrets-at-rest and signature verification for client auth."""
import base64
import os

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.exceptions import InvalidSignature

MASTER_KEY_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "master.key")


def load_or_create_master_key() -> bytes:
    """The master key encrypts the Binance API secrets stored in .env.

    It lives in its own file (master.key), deliberately kept out of .env so a leak
    of one doesn't automatically leak the other. Never commit master.key.
    """
    if os.path.exists(MASTER_KEY_PATH):
        with open(MASTER_KEY_PATH, "rb") as f:
            return f.read().strip()
    key = Fernet.generate_key()
    with open(MASTER_KEY_PATH, "wb") as f:
        f.write(key)
    os.chmod(MASTER_KEY_PATH, 0o600)
    return key


def encrypt_secret(plaintext: str, master_key: bytes) -> str:
    return Fernet(master_key).encrypt(plaintext.encode()).decode()


def decrypt_secret(token: str, master_key: bytes) -> str:
    return Fernet(master_key).decrypt(token.encode()).decode()


def verify_ecdsa_signature(public_key_pem: str, message: bytes, signature_b64: str) -> bool:
    """Client public keys are P-256 ECDSA (WebCrypto-compatible).

    Browsers' SubtleCrypto.sign() emits the raw IEEE P1363 (r||s, 64 bytes for P-256)
    signature format, not DER, so we convert before handing it to `cryptography`'s verify.
    """
    try:
        pub = serialization.load_pem_public_key(public_key_pem.encode())
        raw = base64.b64decode(signature_b64)
        if len(raw) == 64:
            r = int.from_bytes(raw[:32], "big")
            s = int.from_bytes(raw[32:], "big")
            signature = encode_dss_signature(r, s)
        else:
            signature = raw  # already DER-encoded
        pub.verify(signature, message, ec.ECDSA(hashes.SHA256()))
        return True
    except (InvalidSignature, Exception):
        return False
