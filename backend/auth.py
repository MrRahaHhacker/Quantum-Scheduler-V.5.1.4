import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from .db import AdminAccount, get_db

# Session signing secret comes from env var or ephemeral cryptographic fallback (never hardcoded)
_EPHEMERAL_SECRET = secrets.token_bytes(32)
TOKEN_TTL_SECONDS = 60 * 60 * 24  # 24 hours


def _get_signing_key() -> bytes:
    env_secret = os.environ.get("SESSION_SECRET", "").strip()
    if env_secret:
        return env_secret.encode("utf-8")
    return _EPHEMERAL_SECRET


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, salt_b64, dk_b64 = stored_hash.split("$", 2)
        if algo != "scrypt":
            return False
        salt = base64.b64decode(salt_b64.encode())
        expected = base64.b64decode(dk_b64.encode())
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=len(expected))
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def create_session_token(username: str) -> str:
    payload = {
        "sub": username,
        "iat": int(time.time()),
        "exp": int(time.time()) + TOKEN_TTL_SECONDS,
        "jti": secrets.token_hex(8),
    }
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).rstrip(b"=")
    sig = hmac.new(_get_signing_key(), raw, hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).rstrip(b"=")
    return f"{raw.decode('ascii')}.{sig_b64.decode('ascii')}"


def verify_session_token(token: str) -> Optional[dict]:
    if not token or "." not in token:
        return None
    try:
        raw_str, sig_str = token.split(".", 1)
        expected_sig = hmac.new(_get_signing_key(), raw_str.encode("ascii"), hashlib.sha256).digest()
        expected_b64 = base64.urlsafe_b64encode(expected_sig).rstrip(b"=").decode("ascii")
        if not hmac.compare_digest(sig_str, expected_b64):
            return None
        padded = raw_str + "=" * (-len(raw_str) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        if payload.get("exp", 0) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


def is_auth_enabled() -> bool:
    """Toggle authentication via AUTH_ENABLED env var (defaults to false for testing)."""
    val = os.environ.get("AUTH_ENABLED", "false").strip().lower()
    return val in ("1", "true", "yes", "on")


def get_env_admin_password() -> str:
    return os.environ.get("ADMIN_PASSWORD", "").strip()


def is_admin_configured(db: Session) -> bool:
    if get_env_admin_password():
        return True
    return db.query(AdminAccount).filter(AdminAccount.id == 1).first() is not None


def verify_admin_credentials(db: Session, password: str) -> bool:
    # Configured env passcode always overrides any first-run claimed hash
    env_pw = get_env_admin_password()
    if env_pw:
        return hmac.compare_digest(password.encode("utf-8"), env_pw.encode("utf-8"))
    account = db.query(AdminAccount).filter(AdminAccount.id == 1).first()
    if not account:
        return False
    return verify_password(password, account.password_hash)


def extract_bearer_token(request: Request) -> Optional[str]:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[7:].strip()
    # Allow token query param strictly for SSE EventSource and download links where headers aren't supported
    qp_token = request.query_params.get("token", "").strip()
    if qp_token:
        return qp_token
    return None


def require_admin(request: Request) -> dict:
    if not is_auth_enabled():
        return {"sub": "admin", "testing_mode": True}
    token = extract_bearer_token(request)
    payload = verify_session_token(token or "")
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Admin authentication required.",
        )
    return payload
