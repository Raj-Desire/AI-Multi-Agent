from typing import Dict

from app.core.display_name import build_user_name_index
from app.repositories.user_repository import UserRepository


async def org_user_name_index(organization_id: str) -> Dict[str, str]:
    """User id / email -> display name for the users of ONE organization (never other organizations' users)."""
    if not organization_id:
        return {}
    try:
        users = await UserRepository.list_users(organization_id=organization_id)
    except Exception:
        return {}
    return build_user_name_index([u for u in users if u.get("organization_id") == organization_id])
