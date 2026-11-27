from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import (
    APIRouter,
    HTTPException,
    status,
)
from fastapi.responses import FileResponse

from backend.documentation_service import (
    DocumentationArtifact,
    generate_project_documentation,
    save_documentation_file,
)
from backend.project_service import (
    get_project_job,
)
from validation.quality_analyzer import (
    analyze_project_quality,
)


router = APIRouter(
    prefix="/api",
    tags=["project documentation"],
)


def _get_project(
    job_id: str,
) -> tuple[
    str,
    dict[str, Any],
    Path,
]:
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

    project_directory = project.get(
        "project_directory"
    )

    if not project_directory:
        raise HTTPException(
            status_code=(
                status.HTTP_409_CONFLICT
            ),
            detail=(
                "Project files are not available "
                "for documentation generation."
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

    return (
        clean_job_id,
        project,
        resolved_directory,
    )


def _generate_artifact(
    project: dict[str, Any],
    project_directory: Path,
) -> DocumentationArtifact:
    quality_data: (
        dict[str, Any] | None
    ) = None

    try:
        quality_report = (
            analyze_project_quality(
                project_directory
            )
        )

        quality_data = (
            quality_report.to_dict()
        )

    except (ValueError, OSError):
        quality_data = None

    try:
        return generate_project_documentation(
            project=project,
            project_directory=(
                project_directory
            ),
            quality_report=quality_data,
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
                "Could not generate project "
                f"documentation: {error}"
            ),
        ) from error


@router.get(
    "/projects/{job_id}/documentation"
)
def get_project_documentation(
    job_id: str,
) -> dict[str, Any]:
    (
        clean_job_id,
        project,
        project_directory,
    ) = _get_project(
        job_id
    )

    artifact = _generate_artifact(
        project=project,
        project_directory=(
            project_directory
        ),
    )

    return {
        "job_id": clean_job_id,
        "status": project.get(
            "status"
        ),
        "success": project.get(
            "success"
        ),
        "download_url": (
            f"/api/projects/{clean_job_id}/"
            "documentation/download"
        ),
        **artifact.to_dict(),
    }


@router.get(
    "/projects/{job_id}/documentation/download"
)
def download_project_documentation(
    job_id: str,
) -> FileResponse:
    (
        clean_job_id,
        project,
        project_directory,
    ) = _get_project(
        job_id
    )

    artifact = _generate_artifact(
        project=project,
        project_directory=(
            project_directory
        ),
    )

    try:
        output_path = (
            save_documentation_file(
                job_id=clean_job_id,
                artifact=artifact,
            )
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
                "Could not save project "
                f"documentation: {error}"
            ),
        ) from error

    return FileResponse(
        path=output_path,
        media_type="text/markdown",
        filename=artifact.filename,
    )