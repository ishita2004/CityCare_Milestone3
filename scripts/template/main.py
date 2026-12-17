"""__TITLE__ - created from scripts/template."""
from fastapi import APIRouter, Depends

from common.auth import ROLES, User, require_role
from common.service import create_app

router = APIRouter(prefix="/v1", tags=["__NAME__"])


@router.get("/__NAME__/ping")
async def ping(user: User = Depends(require_role(*ROLES))):
    return {"service": "__NAME__-service", "role": user.role}


app = create_app("__NAME__-service", "__TITLE__", routers=[router])
