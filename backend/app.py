from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import Any

from fastapi import (
    FastAPI,
    HTTPException,
    status,
)
from fastapi.middleware.cors import (
    CORSMiddleware,
)
from fastapi.responses import FileResponse

from backend.analytics_routes import (
    router as analytics_router,
)
from backend.chat_routes import (
    router as chat_router,
)
from backend.documentation_routes import (
    router as documentation_router,
)
from backend.edit_routes import (
    router as edit_router,
)
from backend.experiment_routes import (
    router as experiment_router,
)
from backend.export_routes import (
    router as export_router,
)
from backend.file_service import (
    create_project_archive,
    has_static_preview,
    resolve_preview_file,
)
from backend.project_service import (
    create_project_job,
    get_available_models,
    get_project_job,
    list_project_jobs,
    retry_verification_job,
)
from backend.quality_routes import (
    router as quality_router,
)
from backend.readiness_routes import (
    router as readiness_router,
)
from backend.rollback_routes import (
    router as rollback_router,
)
from backend.schemas import (
    ModelListResponse,
    ProjectCreateRequest,
    ProjectCreateResponse,
    ProjectStatusResponse,
)
from backend.version_routes import (
    router as version_router,
)


app = FastAPI(
    title="Multi-Model Coding Agent API",
    description=(
        "Local multi-model agentic coding platform "
        "with generation, testing, debugging, editing, "
        "version history, quality analysis, controlled "
        "experiments, research exports and downloads."
    ),
    version="2.8.0",
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(edit_router)
app.include_router(version_router)
app.include_router(quality_router)
app.include_router(documentation_router)
app.include_router(analytics_router)
app.include_router(readiness_router)
app.include_router(experiment_router)
app.include_router(export_router)

app.include_router(
    chat_router,
    prefix="/api",
)

app.include_router(
    rollback_router,
    prefix="/api",
)


def _require_project(
    job_id: str,
) -> tuple[
    str,
    dict[str, Any],
]:
    clean_job_id = job_id.strip()

    if not clean_job_id:
        raise HTTPException(
            status_code=400,
            detail=(
                "Project job ID cannot be empty."
            ),
        )

    job = get_project_job(
        clean_job_id
    )

    if job is None:
        raise HTTPException(
            status_code=404,
            detail=(
                "Project job was not found."
            ),
        )

    return clean_job_id, job


@app.get("/")
def root() -> dict[str, str]:
    return {
        "message": (
            "Multi-Model Coding Agent API"
        ),
        "documentation": "/docs",
        "health": "/api/health",
        "system_readiness": (
            "/api/system/readiness"
        ),
        "models": "/api/models",
        "projects": "/api/projects",
        "experiments": "/api/experiments",
        "research_analytics": (
            "/api/analytics/summary"
        ),
        "project_export": (
            "/api/exports/projects.csv"
        ),
        "experiment_export": (
            "/api/exports/experiments.csv"
        ),
        "model_export": (
            "/api/exports/models.csv"
        ),
        "research_json_export": (
            "/api/exports/research-data.json"
        ),
        "project_quality": (
            "/api/projects/{job_id}/quality"
        ),
        "project_documentation": (
            "/api/projects/{job_id}/documentation"
        ),
        "project_metrics": (
            "/api/projects/{job_id}/metrics"
        ),
        "project_versions": (
            "/api/projects/{job_id}/versions"
        ),
        "project_edit": (
            "/api/projects/{job_id}/edit"
        ),
    }


@app.get("/api/health")
def health_check() -> dict[str, str]:
    return {
        "status": "healthy",
        "service": (
            "multi-model-coding-agent"
        ),
        "api_version": "2.8.0",
    }


@app.get(
    "/api/models",
    response_model=ModelListResponse,
)
def list_available_models() -> ModelListResponse:
    try:
        return ModelListResponse(
            **get_available_models()
        )

    except Exception as error:
        raise HTTPException(
            status_code=503,
            detail=(
                "Could not read available "
                f"models: {error}"
            ),
        ) from error


@app.post(
    "/api/projects",
    response_model=ProjectCreateResponse,
    status_code=202,
)
def create_project(
    request: ProjectCreateRequest,
) -> ProjectCreateResponse:
    try:
        request.validate_model_selection()

        job = create_project_job(
            prompt=request.prompt,
            max_debug_attempts=(
                request.max_debug_attempts
            ),
            max_test_repair_attempts=(
                request
                .max_test_repair_attempts
            ),
            execution_mode=(
                request.execution_mode
            ),
            selected_models=(
                request.selected_models
            ),
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        ) from error

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=(
                "Could not create project "
                f"job: {error}"
            ),
        ) from error

    return ProjectCreateResponse(
        job_id=str(job["job_id"]),
        status=job["status"],
        message=(
            "Project generation job created."
        ),
    )


@app.get(
    "/api/projects",
    response_model=list[
        ProjectStatusResponse
    ],
)
def get_projects() -> list[
    ProjectStatusResponse
]:
    return [
        ProjectStatusResponse(
            **job
        )
        for job in list_project_jobs()
    ]


@app.get(
    "/api/projects/{job_id}",
    response_model=ProjectStatusResponse,
)
def get_project(
    job_id: str,
) -> ProjectStatusResponse:
    _, job = _require_project(
        job_id
    )

    return ProjectStatusResponse(
        **job
    )


@app.get(
    "/api/projects/{job_id}/preview/{file_path:path}"
)
def preview_project_file(
    job_id: str,
    file_path: str,
) -> FileResponse:
    _, job = _require_project(job_id)
    project_directory = job.get("project_directory")

    if not has_static_preview(project_directory):
        raise HTTPException(
            status_code=404,
            detail="Preview is unavailable for this project.",
        )

    try:
        preview_file = resolve_preview_file(
            str(project_directory),
            file_path,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        ) from error
    except FileNotFoundError as error:
        raise HTTPException(
            status_code=404,
            detail=str(error),
        ) from error

    media_type = (
        mimetypes.guess_type(preview_file.name)[0]
        or "application/octet-stream"
    )
    return FileResponse(
        path=preview_file,
        media_type=media_type,
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.post(
    "/api/projects/{job_id}/verify",
    response_model=ProjectCreateResponse,
    status_code=202,
)
def retry_project_verification(
    job_id: str,
) -> ProjectCreateResponse:
    clean_job_id, _ = _require_project(job_id)
    try:
        job = retry_verification_job(clean_job_id)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error

    return ProjectCreateResponse(
        job_id=clean_job_id,
        status=job["status"],
        message="Saved-project verification retry queued; source generation was skipped.",
    )


@app.get(
    "/api/projects/{job_id}/download"
)
def download_project(
    job_id: str,
) -> FileResponse:
    clean_job_id, job = (
        _require_project(
            job_id
        )
    )

    if not job.get("download_available"):
        raise HTTPException(
            status_code=409,
            detail=(
                "No saved project files are available for download."
            ),
        )

    project_directory = job.get(
        "project_directory"
    )

    if not project_directory:
        raise HTTPException(
            status_code=404,
            detail=(
                "Generated project directory "
                "is missing."
            ),
        )

    resolved_directory = Path(
        str(project_directory)
    ).resolve()

    if not resolved_directory.is_dir():
        raise HTTPException(
            status_code=404,
            detail=(
                "Generated project files "
                "could not be found."
            ),
        )

    try:
        archive_path = (
            create_project_archive(
                job_id=clean_job_id,
                project_directory=(
                    resolved_directory
                ),
            )
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        ) from error

    except OSError as error:
        raise HTTPException(
            status_code=500,
            detail=(
                "Could not create project "
                f"archive: {error}"
            ),
        ) from error

    return FileResponse(
        path=archive_path,
        media_type="application/zip",
        filename=(
            "forge-agent-project-"
            f"{clean_job_id[:8]}.zip"
        ),
    )


@app.get(
    "/api/projects/{job_id}/details"
)
def get_project_details(
    job_id: str,
) -> dict[str, Any]:
    clean_job_id, job = (
        _require_project(
            job_id
        )
    )

    return {
        "job_id": clean_job_id,
        "job_type": job.get(
            "job_type",
            "project_generation",
        ),
        "parent_job_id": job.get(
            "parent_job_id"
        ),
        "root_job_id": job.get(
            "root_job_id",
            clean_job_id,
        ),
        "status": job.get(
            "status"
        ),
        "success": job.get(
            "success"
        ),
        "project_directory": job.get(
            "project_directory"
        ),
        "download_available": job.get(
            "download_available",
            False,
        ),
        "documentation_url": (
            f"/api/projects/{clean_job_id}/"
            "documentation"
        ),
        "quality_url": (
            f"/api/projects/{clean_job_id}/quality"
        ),
        "metrics_url": (
            f"/api/projects/{clean_job_id}/metrics"
        ),
    }
