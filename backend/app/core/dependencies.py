from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from typing import Dict, Any, Optional
from app.core.security import decode_access_token
from app.repositories.user_repository import UserRepository

security_scheme = HTTPBearer(auto_error=False)

class TenantContext(BaseModel):
    organization_id: str
    user_id: str
    email: str
    role: str
    org_name: Optional[str] = None
    # Set for users limited to "Own Only": data readers then return only calls this user placed.
    restrict_calls_to_user: Optional[str] = None

async def authenticate_token(token: Optional[str]) -> Dict[str, Any]:
    """Verifies a bearer token and returns the active user; shared by REST dependencies and the preview WebSocket."""
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated. Bearer token missing.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_access_token(token)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload.",
        )

    # The signed token carries the email, which is the users container's partition key: this makes the lookup a point read.
    user = await UserRepository.get_by_id(user_id, email_hint=payload.get("email"))
    if not user or not user.get("is_active", True):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found or deactivated.",
        )

    # token_version is bumped on password change and deactivation, which revokes every token issued before it.
    if int(payload.get("tv", 0)) != int(user.get("token_version", 0)):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user

async def get_current_user(credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme)) -> Dict[str, Any]:
    return await authenticate_token(credentials.credentials if credentials else None)

def tenant_context_from_user(current_user: Dict[str, Any]) -> TenantContext:
    user_id = current_user.get("id", "")
    org_id = current_user.get("organization_id") or user_id
    return TenantContext(
        organization_id=org_id,
        user_id=user_id,
        email=current_user.get("email", ""),
        role=current_user.get("role", "user"),
        org_name=current_user.get("org_name")
    )

async def get_tenant_context(current_user: Dict[str, Any] = Depends(get_current_user)) -> TenantContext:
    return tenant_context_from_user(current_user)

async def require_admin(current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    role = current_user.get("role", "user")
    if role not in ["admin", "superadmin"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required to perform this action.",
        )
    return current_user

async def require_superadmin(current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    role = current_user.get("role", "user")
    if role != "superadmin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Superadmin privileges required to access this resource.",
        )
    return current_user

