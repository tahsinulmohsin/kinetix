from __future__ import annotations

import hashlib
import os
import secrets
import time
from typing import Any, Optional

import aiosqlite
from fastapi import Request, WebSocket

from .config import settings

COOKIE_NAME = "netmon_session"


def hash_password(password: str, salt: Optional[bytes] = None) -> str:
    if salt is None:
        salt = os.urandom(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, salt_hex, hash_hex = stored_hash.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
        dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
        return secrets.compare_digest(dk, expected)
    except Exception:
        return False


def hash_agent_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_agent_token(token: str, token_hash: str) -> bool:
    if not token or not token_hash:
        return False
    return secrets.compare_digest(hash_agent_token(token), token_hash)


def _sign(payload: str) -> str:
    import hmac

    return hmac.new(settings.session_secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def create_session_token(username: str) -> str:
    exp = int(time.time()) + settings.session_ttl_sec
    payload = f"{username}:{exp}"
    sig = _sign(payload)
    return f"{payload}:{sig}"


def verify_session_token(token: Optional[str]) -> Optional[dict[str, Any]]:
    if not token:
        return None
    parts = token.split(":")
    if len(parts) != 3:
        return None
    username, exp_str, sig = parts
    try:
        exp = int(exp_str)
    except ValueError:
        return None
    if exp < int(time.time()):
        return None
    payload = f"{username}:{exp_str}"
    expected = _sign(payload)
    if not secrets.compare_digest(sig, expected):
        return None
    return {"username": username, "exp": exp}


def extract_session_from_request(request: Request) -> Optional[dict[str, Any]]:
    cookie_tok = request.cookies.get(COOKIE_NAME)
    if cookie_tok:
        session = verify_session_token(cookie_tok)
        if session:
            return session
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return verify_session_token(auth[7:].strip())
    return None


def extract_session_from_ws(ws: WebSocket) -> Optional[dict[str, Any]]:
    cookie_tok = ws.cookies.get(COOKIE_NAME)
    if cookie_tok:
        session = verify_session_token(cookie_tok)
        if session:
            return session
    token_q = ws.query_params.get("session")
    if token_q:
        return verify_session_token(token_q)
    return None


def is_private_or_loopback(ip_str: str) -> bool:
    import ipaddress

    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if addr.is_loopback or addr.is_private or addr.is_link_local:
        return True
    # WireGuard / CGNAT range 100.64.0.0/10
    if isinstance(addr, ipaddress.IPv4Address) and addr in ipaddress.ip_network("100.64.0.0/10"):
        return True
    return False


def is_cloudflare_proxied_headers(headers: Any) -> bool:
    return bool(headers.get("cf-connecting-ip") or headers.get("cf-ray"))


async def get_current_user(request: Request) -> dict[str, Any]:
    from fastapi import HTTPException

    session = extract_session_from_request(request)
    if not session:
        raise HTTPException(status_code=401, detail="Authentication required")
    return session


async def verify_user_credentials(db: aiosqlite.Connection, username: str, password: str) -> bool:
    async with db.execute("SELECT password_hash FROM users WHERE username = ?", (username,)) as cur:
        row = await cur.fetchone()
    if not row:
        return False
    return verify_password(password, row["password_hash"])
