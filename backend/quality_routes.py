from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import (
    APIRouter,
    HTTPException,
    status,
)

from backend.project_service import (
    get_project_job,
)
from validation.quality_analyzer import (
    analyze_project_quality,
)


router = APIRouter(
    prefix="/api",
    tags=["project quality"],
)


@router.get(
    "/projects/{job_id}/quality"
)
def get_project_quality(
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

    project_directory = (
        project.get(
            "project_directory"
        )
    )

    if not project_directory:
        raise HTTPException(
            status_code=(
                status.HTTP_409_CONFLICT
            ),
            detail=(
                "Project files are not available "
                "for quality analysis."
            ),
        )

    resolved_directory = Path(
        str(project_directory)
    ).resolve()

    if not resolved_directory.is_dir():
        raise HTTPException(
            status_code=(
                status.HTTP_404_NOT_FOUND
            ),
            detail=(
                "Generated project directory "
                "was not found."
            ),
        )

    try:
        report = analyze_project_quality(
            resolved_directory
        )

    except ValueError as error:
        raise HTTPException(
            status_code=(
                status.HTTP_400_BAD_REQUEST
            ),
            detail=str(error),
        ) from error

    except OSError as error:
        raise HTTPException(
            status_code=(
                status
                .HTTP_500_INTERNAL_SERVER_ERROR
            ),
            detail=(
                "Could not analyze project "
                f"files: {error}"
            ),
        ) from error

    report_data = report.to_dict()

    return {
        "job_id": clean_job_id,
        "status": project.get(
            "status"
        ),
        "selected_model": (
            project.get(
                "selected_model"
            )
        ),
        "selected_model_name": (
            project.get(
                "selected_model_name"
            )
        ),
        **report_data,
    }