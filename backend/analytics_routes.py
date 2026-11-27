from __future__ import annotations

from typing import Any

from fastapi import (
    APIRouter,
    HTTPException,
    Query,
    status,
)

from backend.analytics_service import (
    build_analytics_summary,
    build_project_metrics,
)
from backend.project_repository import (
    list_projects,
)
from backend.project_service import (
    get_project_job,
)


router = APIRouter(
    prefix="/api",
    tags=["research analytics"],
)


@router.get(
    "/analytics/summary"
)
def get_analytics_summary(
    limit: int = Query(
        default=500,
        ge=1,
        le=500,
    ),
) -> dict[str, Any]:
    try:
        projects = list_projects(
            limit=limit,
            offset=0,
        )

        return build_analytics_summary(
            projects
        )

    except Exception as error:
        raise HTTPException(
            status_code=(
                status
                .HTTP_500_INTERNAL_SERVER_ERROR
            ),
            detail=(
                "Could not calculate research "
                f"analytics: {error}"
            ),
        ) from error


@router.get(
    "/analytics/models"
)
def get_model_analytics(
    limit: int = Query(
        default=500,
        ge=1,
        le=500,
    ),
) -> dict[str, Any]:
    try:
        projects = list_projects(
            limit=limit,
            offset=0,
        )

        summary = (
            build_analytics_summary(
                projects
            )
        )

        return {
            "generated_at": summary[
                "generated_at"
            ],
            "total_projects": summary[
                "total_projects"
            ],
            "models": summary[
                "model_performance"
            ],
        }

    except Exception as error:
        raise HTTPException(
            status_code=(
                status
                .HTTP_500_INTERNAL_SERVER_ERROR
            ),
            detail=(
                "Could not calculate model "
                f"analytics: {error}"
            ),
        ) from error


@router.get(
    "/projects/{job_id}/metrics"
)
def get_project_research_metrics(
    job_id: str,
) -> dict[str, Any]:
    clean_job_id = job_id.strip()

    if not clean_job_id:
        raise HTTPException(
            status_code=(
                status.HTTP_400_BAD_REQUEST
            ),
            detail=(
                "Project job ID cannot be empty."
            ),
        )

    project = get_project_job(
        clean_job_id
    )

    if project is None:
        raise HTTPException(
            status_code=(
                status.HTTP_404_NOT_FOUND
            ),
            detail="Project was not found.",
        )

    return build_project_metrics(
        project
    )