from typing import Dict, List, Tuple

from app.core.display_name import build_user_directory, build_user_name_index
from app.repositories.user_repository import UserRepository


async def _org_users(organization_id: str) -> List[dict]:
    if not organization_id:
        return []
    try:
        users = await UserRepository.list_users(organization_id=organization_id)
    except Exception:
        return []
    # Never another organization's users, even if a lookup returned too much
    return [u for u in users if u.get("organization_id") == organization_id]


async def org_user_name_index(organization_id: str) -> Dict[str, str]:
    """User id / email -> display name for the users of ONE organization."""
    return build_user_name_index(await _org_users(organization_id))


async def org_user_directory(organization_id: str) -> Tuple[Dict[str, str], Dict[str, str]]:
    """(id_by_key, name_by_id) for the users of ONE organization."""
    return build_user_directory(await _org_users(organization_id))
