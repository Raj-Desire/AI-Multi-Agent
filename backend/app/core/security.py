import base64
import hashlib
import hmac
import logging
import os
import secrets
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import bcrypt
import jwt
from cryptography.fernet import Fernet, InvalidToken, MultiFernet

logger = logging.getLogger(__name__)

# A value that used to be the built-in fallback in this file. It is public in the repository history,
# so it must be rotated.
_LEAKED_DEFAULT_SECRETS = {"d7e4a92c81f34b9e05267104b2a8f89c67d13b45e90a218f34c219087e5b61cd"}

_DEV_ENVIRONMENTS = {"dev", "development", "local", "test", "testing"}


def _is_dev_environment() -> bool:
    """Ephemeral secrets are only tolerated on a developer machine or under pytest."""
    app_env = (os.getenv("APP_ENV") or os.getenv("ENVIRONMENT") or "").strip().lower()
    return app_env in _DEV_ENVIRONMENTS or "pytest" in sys.modules


def _resolve_jwt_secret() -> str:
    secret = (os.getenv("JWT_SECRET") or "").strip()
    # Strict by default: a missing or publicly known secret lets anyone forge any user's token. Only an explicit
    # STRICT_SECRETS=false (a temporary migration switch) allows the legacy fallback.
    strict = (os.getenv("STRICT_SECRETS") or "true").strip().lower() not in ("0", "false", "no")

    if secret and secret not in _LEAKED_DEFAULT_SECRETS:
        if strict and len(secret) < 32 and not _is_dev_environment():
            raise RuntimeError("JWT_SECRET is too short. Use at least 32 random characters "
                               "(python -c \"import secrets; print(secrets.token_hex(32))\").")
        return secret

    if not secret and _is_dev_environment():
        logger.warning(
            "JWT_SECRET is missing; using a random per-process secret. "
            "Sessions will be invalidated on every restart. Set JWT_SECRET for a stable value."
        )
        return secrets.token_hex(32)

    # Here the secret is either missing in a deployed environment or is the publicly known legacy value. Older
    # deployments encrypted stored credentials with a key derived from it: before upgrading, set a real JWT_SECRET and
    # ENCRYPTION_KEY and run scripts/reencrypt_credentials.py (see docs/DATABASE_HARDENING_REPORT.md). STRICT_SECRETS=false
    # keeps the legacy fallback with a loud warning while that migration is pending.
    if strict:
        raise RuntimeError(
            "JWT_SECRET is missing or a publicly known value. Set a unique random secret "
            "(python -c \"import secrets; print(secrets.token_hex(32))\") and rotate per docs/DATABASE_HARDENING_REPORT.md."
        )
    logger.critical("JWT_SECRET is missing or a publicly known value. Rotate it (see docs/DATABASE_HARDENING_REPORT.md).")
    return secret or next(iter(_LEAKED_DEFAULT_SECRETS))


# JWT configuration
JWT_SECRET = _resolve_jwt_secret()
JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_DAYS = float(os.getenv("ACCESS_TOKEN_EXPIRE_DAYS", "1"))


# ---------------------------------------------------------------------------
# Field-level encryption (third-party credentials stored in the database)
# ---------------------------------------------------------------------------

_FERNET_PREFIX = "gAAAA"  # every Fernet token starts with the version byte + timestamp, base64-encoded


def _derived_key_from_jwt_secret() -> bytes:
    raw_key = hashlib.sha256(JWT_SECRET.encode()).digest()
    return base64.urlsafe_b64encode(raw_key)


def _build_cipher() -> MultiFernet:
    """Encrypts with ENCRYPTION_KEY when set, and can still read data written with the JWT-derived key.

    Older deployments never set ENCRYPTION_KEY, so their stored credentials were encrypted with a key derived
    from JWT_SECRET. Keeping that key as a secondary lets those rows keep decrypting while new writes use the
    dedicated key, so ENCRYPTION_KEY can be introduced without a flag-day migration.
    """
    keys = []
    configured = (os.getenv("ENCRYPTION_KEY") or "").strip()
    if configured:
        keys.append(Fernet(configured.encode()))
    else:
        logger.warning(
            "ENCRYPTION_KEY is not set; credentials are encrypted with a key derived from JWT_SECRET. "
            "Set a dedicated ENCRYPTION_KEY (Fernet.generate_key()) so the two secrets can be rotated independently."
        )
    keys.append(Fernet(_derived_key_from_jwt_secret()))
    return MultiFernet(keys)


_cipher: Optional[MultiFernet] = None


def get_fernet() -> MultiFernet:
    global _cipher
    if _cipher is None:
        _cipher = _build_cipher()
    return _cipher


def encrypt_token(plain_text: str) -> str:
    if not plain_text:
        return ""
    return get_fernet().encrypt(plain_text.encode()).decode()


def decrypt_token(cipher_text: str) -> str:
    """Returns the plaintext of a stored credential.

    A value that is not a Fernet token at all is a legacy un-encrypted row and is returned unchanged.
    A value that *is* a Fernet token but cannot be decrypted means the key is wrong; that is raised, not
    hidden, because passing ciphertext on as if it were the credential only fails later and confusingly.
    """
    if not cipher_text:
        return ""
    if not cipher_text.startswith(_FERNET_PREFIX):
        return cipher_text
    try:
        return get_fernet().decrypt(cipher_text.encode()).decode()
    except InvalidToken as exc:
        raise ValueError(
            "Stored credential could not be decrypted with the configured encryption key. "
            "Make sure ENCRYPTION_KEY in this environment matches the one used when the credential was saved."
        ) from exc


def mask_auth_token(token: str) -> str:
    if not token or len(token) < 4:
        return "************"
    return "*" * (len(token) - 4) + token[-4:]


# ---------------------------------------------------------------------------
# Password hashing
# ---------------------------------------------------------------------------

_BCRYPT_PREFIXES = ("$2a$", "$2b$", "$2y$")
_BCRYPT_MAX_BYTES = 72  # bcrypt ignores everything past 72 bytes; made explicit so hash and verify agree


def hash_password(password: str) -> str:
    pwd_bytes = password.encode("utf-8")[:_BCRYPT_MAX_BYTES]
    return bcrypt.hashpw(pwd_bytes, bcrypt.gensalt()).decode("utf-8")


def _legacy_sha256(plain_password: str) -> str:
    salt = JWT_SECRET[:16]
    return hashlib.sha256((plain_password + salt).encode()).hexdigest()


def is_legacy_hash(hashed_password: str) -> bool:
    return bool(hashed_password) and not hashed_password.startswith(_BCRYPT_PREFIXES)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Checks a password. Legacy SHA-256 rows are still accepted so users are not locked out,
    and the caller is expected to upgrade them with `hash_password` after a successful login."""
    if not hashed_password:
        return False
    try:
        if hashed_password.startswith(_BCRYPT_PREFIXES):
            pwd_bytes = plain_password.encode("utf-8")[:_BCRYPT_MAX_BYTES]
            return bcrypt.checkpw(pwd_bytes, hashed_password.encode("utf-8"))
        return hmac.compare_digest(_legacy_sha256(plain_password), hashed_password)
    except Exception as e:
        logger.error("verify_password error: %s", e)
        return False


# Verified against when the account does not exist, so a missing user and a wrong password take the same time.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def verify_password_constant_time(plain_password: str, hashed_password: Optional[str]) -> bool:
    if not hashed_password:
        verify_password(plain_password, _DUMMY_HASH)
        return False
    return verify_password(plain_password, hashed_password)


def derive_key(purpose: str) -> bytes:
    """A separate HMAC key per purpose, so a token minted for one use is never valid for another."""
    return hashlib.sha256(f"{purpose}:".encode() + JWT_SECRET.encode()).digest()


# ---------------------------------------------------------------------------
# Access tokens
# ---------------------------------------------------------------------------

MAX_SESSION_DAYS = float(os.getenv("MAX_SESSION_DAYS", "7"))  # absolute limit across refreshes

def create_access_token(data: Dict[str, Any], expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    lifetime = expires_delta if expires_delta else timedelta(days=ACCESS_TOKEN_EXPIRE_DAYS)
    to_encode.update({"exp": datetime.now(timezone.utc) + lifetime})
    return jwt.encode(to_encode, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> Optional[Dict[str, Any]]:
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM], options={"require": ["exp"]})
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Password-reset tokens (emailed link)
# ---------------------------------------------------------------------------

RESET_TOKEN_MINUTES = 30


def _password_fingerprint(hashed_password: str) -> str:
    return hashlib.sha256((hashed_password or "").encode()).hexdigest()[:16]


def create_reset_token(user_id: str, email: str, hashed_password: str) -> str:
    """Signed, 30-minute token. It embeds a fingerprint of the current password hash, so it stops working the moment the
    password changes: a reset link can be used exactly once, and an older link dies when a newer password is set."""
    payload = {
        "purpose": "pwd-reset",
        "sub": user_id,
        "email": email,
        "fp": _password_fingerprint(hashed_password),
        "exp": datetime.now(timezone.utc) + timedelta(minutes=RESET_TOKEN_MINUTES),
    }
    return jwt.encode(payload, derive_key("password-reset-v1"), algorithm="HS256")


def decode_reset_token(token: str) -> Optional[Dict[str, Any]]:
    try:
        payload = jwt.decode(token, derive_key("password-reset-v1"), algorithms=["HS256"], options={"require": ["exp"]})
    except Exception:
        return None
    return payload if payload.get("purpose") == "pwd-reset" else None


def reset_token_matches_password(payload: Dict[str, Any], hashed_password: str) -> bool:
    return hmac.compare_digest(str(payload.get("fp", "")), _password_fingerprint(hashed_password))
