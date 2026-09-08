import time
from threading import Lock

from fastapi import Request, HTTPException, status

from .config import get_settings
from .crypto_utils import verify_ecdsa_signature

# In-memory nonce cache for replay protection: {(client_id, nonce): expiry_ts}
_seen_nonces: dict[tuple[str, str], float] = {}
_nonce_lock = Lock()


def _cleanup_nonces(window: int):
    now = time.time()
    expired = [k for k, exp in _seen_nonces.items() if exp < now - window]
    for k in expired:
        _seen_nonces.pop(k, None)


def _client_ip(request: Request) -> str:
    # Trust X-Forwarded-For only if you terminate TLS behind a trusted reverse proxy;
    # otherwise request.client.host is the real peer address.
    return request.client.host if request.client else ""


async def verify_request(request: Request):
    """Dependency enforcing: IP whitelist + ECDSA public-key signature auth.

    Required headers:
      X-Client-Id, X-Timestamp (unix seconds), X-Nonce (random string), X-Signature (base64)
    Signed message = f"{METHOD}\n{PATH}\n{TIMESTAMP}\n{NONCE}\n{BODY}"
    """
    settings = get_settings()
    clients = settings.load_clients()
    if not clients:
        raise HTTPException(status_code=500, detail="No clients configured in clients.json")

    client_id = request.headers.get("X-Client-Id")
    timestamp = request.headers.get("X-Timestamp")
    nonce = request.headers.get("X-Nonce")
    signature = request.headers.get("X-Signature")

    if not all([client_id, timestamp, nonce, signature]):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing auth headers")

    client = next((c for c in clients if c["id"] == client_id), None)
    if client is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Unknown client")

    # IP whitelist
    ip = _client_ip(request)
    allowed_ips = client.get("allowed_ips", [])
    if "*" not in allowed_ips and ip not in allowed_ips:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"IP {ip} not whitelisted")

    # Timestamp window (replay protection)
    try:
        ts = float(timestamp)
    except ValueError:
        raise HTTPException(status_code=401, detail="Bad timestamp")
    if abs(time.time() - ts) > settings.auth_timestamp_window:
        raise HTTPException(status_code=401, detail="Timestamp outside allowed window")

    # Nonce replay protection
    with _nonce_lock:
        _cleanup_nonces(settings.auth_timestamp_window)
        key = (client_id, nonce)
        if key in _seen_nonces:
            raise HTTPException(status_code=401, detail="Replayed request")
        _seen_nonces[key] = time.time()

    # Signature verification. The frontend signs the full path including the query
    # string (e.g. "/api/history/trades?limit=100"), so it must be reconstructed the
    # same way here -- request.url.path alone drops the query string and would make
    # every request with query params fail verification.
    path_with_query = request.url.path
    if request.url.query:
        path_with_query += f"?{request.url.query}"
    body = await request.body()
    message = f"{request.method}\n{path_with_query}\n{timestamp}\n{nonce}\n{body.decode() if body else ''}"
    if not verify_ecdsa_signature(client["public_key_pem"], message.encode(), signature):
        raise HTTPException(status_code=401, detail="Invalid signature")

    return client_id
