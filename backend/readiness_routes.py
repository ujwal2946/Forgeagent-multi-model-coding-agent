from __future__ import annotations

from typing import Any

from fastapi import (
    APIRouter,
    HTTPException,
    status,
)

from backend.readiness_service import (
    check_system_readiness,
)


router = APIRouter(
    prefix="/api",
    tags=["system readiness"],
)


@router.get(
    "/system/readiness"
)
def get_system_readiness() -> dict[
    str,
    Any,
]:
    try:
        return check_system_readiness()

    except Exception as error:
        raise HTTPException(
            status_code=(
                status
                .HTTP_500_INTERNAL_SERVER_ERROR
            ),
            detail=(
                "System readiness inspection "
                f"failed: {error}"
            ),
        ) from error