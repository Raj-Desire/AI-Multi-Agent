import asyncio
import logging
from fastapi import APIRouter, HTTPException, Depends, Request, status
from pydantic import BaseModel, EmailStr, Field
from typing import Dict, Any, Optional
from app.repositories.user_repository import UserRepository
import time
from fastapi.security import HTTPAuthorizationCredentials
from app.core.security import verify_password_constant_time, is_legacy_hash, create_access_token, decode_access_token, MAX_SESSION_DAYS, ACCESS_TOKEN_EXPIRE_DAYS
from app.core.dependencies import get_current_user, security_scheme
from app.core.permissions import resolve_user_permissions
from app.core.rate_limit import login_limiter, FailureLimiter
from app.core.password_policy import password_problem

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["Authentication"])

class LoginRequest(BaseModel):
    email: str
    password: str

class UserResponse(BaseModel):
    id: str
    username: str
    email: str
    role: str
    organization_id: Optional[str] = None
    org_name: Optional[str] = None
    permissions: Dict[str, Any] = {}

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse

def _issue_token(user: Dict[str, Any], auth_time: Optional[int] = None) -> str:
    """`auth_time` is when the password was last entered; refreshes keep it so a session has an absolute end."""
    return create_access_token(data={
        "auth_time": int(auth_time if auth_time is not None else time.time()),
        "sub": user["id"],
        "email": user["email"],
        "role": user.get("role", "user"),
        "organization_id": user.get("organization_id", user["id"]),
        "org_name": user.get("org_name"),
        "tv": int(user.get("token_version", 0)),
    })

class RefreshResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"

@router.post("/refresh", response_model=RefreshResponse)
async def refresh(
    current_user: Dict[str, Any] = Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials = Depends(security_scheme),
):
    """Extends the session by one token lifetime, but never past MAX_SESSION_DAYS since the password was entered."""
    claims = decode_access_token(credentials.credentials) or {}
    # Tokens issued before this claim existed: treat their own issue time (exp - lifetime) as the start.
    legacy_start = int(claims.get("exp", time.time())) - int(ACCESS_TOKEN_EXPIRE_DAYS * 86400)
    auth_time = int(claims.get("auth_time", legacy_start))
    if time.time() - auth_time > MAX_SESSION_DAYS * 86400:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired. Please sign in again.",
                            headers={"WWW-Authenticate": "Bearer"})
    return RefreshResponse(access_token=_issue_token(current_user, auth_time))

@router.post("/login", response_model=TokenResponse)
async def login(req: LoginRequest, request: Request):
    identifier = req.email.strip()

    # Use the socket peer, never X-Forwarded-For (client-controlled). Behind a proxy run uvicorn with
    # --proxy-headers --forwarded-allow-ips=<proxy> so request.client reflects the real client.
    client_ip = request.client.host if request.client else "unknown"
    wait = login_limiter.retry_after(client_ip, identifier)
    if wait:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed sign-in attempts. Please try again later.",
            headers={"Retry-After": str(wait)},
        )

    # One lookup (email partition, or a single filtered username query). The record includes the password hash,
    # which is why it is used only here and never cached or returned.
    user = await UserRepository.get_auth_record(identifier)

    # Same work whether or not the account exists, so response time does not reveal valid accounts.
    password_ok = await asyncio.to_thread(
        verify_password_constant_time, req.password, user.get("hashed_password") if user else None
    )
    if not user or not password_ok:
        login_limiter.record_failure(client_ip, identifier)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email/username or password."
        )

    if not user.get("is_active", True):
        login_limiter.record_failure(client_ip, identifier)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated."
        )

    login_limiter.reset(client_ip, identifier)

    if is_legacy_hash(user.get("hashed_password", "")):
        # Retire old SHA-256 hashes: the password was just proven correct, so store it with bcrypt.
        try:
            await UserRepository.upgrade_password_hash(user, req.password)
        except Exception as e:
            logger.warning("Password hash upgrade skipped: %s", e)

    access_token = _issue_token(user)

    from app.services.activity_log_service import log_login
    await log_login(request, user)

    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        user=UserResponse(
            id=user["id"],
            username=user.get("username", "User"),
            email=user["email"],
            role=user.get("role", "user"),
            organization_id=user.get("organization_id", user["id"]),
            org_name=user.get("org_name"),
            permissions=resolve_user_permissions(user),
        )
    )

@router.post("/logout")
async def logout(current_user: Dict[str, Any] = Depends(get_current_user)):
    """Server-side sign-out: a token copied before logout stops working."""
    try:
        await UserRepository.revoke_tokens(current_user)
    except Exception as e:
        logger.warning("Token revocation on logout failed: %s", e)
    return {"success": True}

@router.get("/me", response_model=UserResponse)
async def get_me(current_user: Dict[str, Any] = Depends(get_current_user)):
    return UserResponse(
        id=current_user["id"],
        username=current_user.get("username", "User"),
        email=current_user["email"],
        role=current_user.get("role", "user"),
        organization_id=current_user.get("organization_id", current_user["id"]),
        org_name=current_user.get("org_name"),
        permissions=resolve_user_permissions(current_user),
    )



# ---------------------------------------------------------------------------------------------------------------------
# Password change (signed in) and recovery (forgot password)
# ---------------------------------------------------------------------------------------------------------------------

_forgot_ip_limiter = FailureLimiter(max_failures=20, window_seconds=900.0)
_forgot_email_limiter = FailureLimiter(max_failures=3, window_seconds=900.0)
_reset_ip_limiter = FailureLimiter(max_failures=10, window_seconds=900.0)

FORGOT_GENERIC_MESSAGE = "If an account exists for that email, a password reset link has been sent."


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _check_new_password(new_password: str) -> None:
    problem = password_problem(new_password)
    if problem:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=problem)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=200, repr=False)
    new_password: str = Field(..., min_length=1, max_length=200, repr=False)


@router.post("/change-password", response_model=RefreshResponse)
async def change_password(req: ChangePasswordRequest, request: Request, current_user: Dict[str, Any] = Depends(get_current_user)):
    """A signed-in user changes their own password. Every other session is signed out; this one gets a fresh token."""
    ip = _client_ip(request)
    identifier = current_user["email"]
    wait = login_limiter.retry_after(ip, identifier)
    if wait:
        raise HTTPException(status_code=429, detail="Too many failed attempts. Please try again later.", headers={"Retry-After": str(wait)})

    record = await UserRepository.get_auth_record(identifier)
    ok = bool(record) and record["id"] == current_user["id"] and await asyncio.to_thread(
        verify_password_constant_time, req.current_password, record.get("hashed_password"))
    if not ok:
        login_limiter.record_failure(ip, identifier)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Your current password is incorrect.")
    if req.new_password == req.current_password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The new password must be different from the current one.")
    _check_new_password(req.new_password)

    if not await UserRepository.update_password(current_user["id"], req.new_password):
        raise HTTPException(status_code=500, detail="Could not update the password. Please try again.")
    login_limiter.reset(ip, identifier)
    fresh = await UserRepository.get_by_id(current_user["id"], email_hint=current_user["email"])
    return RefreshResponse(access_token=_issue_token(fresh or current_user))


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


async def _send_reset_email(record: Dict[str, Any]) -> None:
    import os
    from app.core.security import create_reset_token
    from app.services.graph_email_service import GraphEmailService
    base = (os.getenv("FRONTEND_BASE_URL") or "").strip().rstrip("/")
    if not base:
        logger.error("FRONTEND_BASE_URL is not set; cannot build a password reset link.")
        return
    mailer = GraphEmailService()
    if not mailer.is_configured():
        logger.error("Email (Microsoft 365) is not configured; password reset email not sent.")
        return
    token = create_reset_token(record["id"], record["email"], record.get("hashed_password", ""))
    link = f"{base}/?reset_token={token}"
    import html as _html
    name = _html.escape(record.get("username") or "there")
    html = (
        f"<p>Hello {name},</p>"
        "<p>We received a request to reset the password for your account. This link works once and expires in 30 minutes:</p>"
        f'<p><a href="{link}">Reset my password</a></p>'
        "<p>If you did not ask for this, you can ignore this email; your password stays the same.</p>"
        "<p>AI Voice Platform</p>"
    )
    result = await mailer.send_email([record["email"]], "Reset your password", html)
    if not result.get("success"):
        logger.error("Password reset email failed to send.")


@router.post("/forgot-password")
async def forgot_password(req: ForgotPasswordRequest, request: Request):
    """Always answers the same way, whether or not the account exists, so it cannot be used to discover accounts."""
    ip = _client_ip(request)
    email = req.email.strip().lower()
    if _forgot_ip_limiter.retry_after(ip) or _forgot_email_limiter.retry_after(email):
        return {"message": FORGOT_GENERIC_MESSAGE}
    _forgot_ip_limiter.record_failure(ip)
    _forgot_email_limiter.record_failure(email)

    record = await UserRepository.get_auth_record(email)
    if record and record.get("is_active", True) and "@" in email:
        # Sent in the background so response time does not reveal whether the account exists.
        asyncio.create_task(_send_reset_email(record))
    return {"message": FORGOT_GENERIC_MESSAGE}


class ResetPasswordWithTokenRequest(BaseModel):
    token: str = Field(..., min_length=10, max_length=2000, repr=False)
    new_password: str = Field(..., min_length=1, max_length=200, repr=False)


@router.post("/reset-password")
async def reset_password_with_token(req: ResetPasswordWithTokenRequest, request: Request):
    """Sets a new password from the emailed link. The link is single-use and expires in 30 minutes."""
    from app.core.security import decode_reset_token, reset_token_matches_password
    ip = _client_ip(request)
    wait = _reset_ip_limiter.retry_after(ip)
    if wait:
        raise HTTPException(status_code=429, detail="Too many attempts. Please try again later.", headers={"Retry-After": str(wait)})

    invalid = HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This reset link is invalid or has expired. Please request a new one.")
    payload = decode_reset_token(req.token)
    if not payload:
        _reset_ip_limiter.record_failure(ip)
        raise invalid
    record = await UserRepository.get_auth_record(payload.get("email", ""))
    if (not record or record["id"] != payload.get("sub") or not record.get("is_active", True)
            or not reset_token_matches_password(payload, record.get("hashed_password", ""))):
        _reset_ip_limiter.record_failure(ip)
        raise invalid
    _check_new_password(req.new_password)

    if not await UserRepository.update_password(record["id"], req.new_password):
        raise HTTPException(status_code=500, detail="Could not update the password. Please try again.")
    login_limiter.reset(ip, record["email"])
    return {"message": "Your password has been updated. You can now sign in."}
