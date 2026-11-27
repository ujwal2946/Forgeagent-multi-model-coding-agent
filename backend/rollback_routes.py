from __future__ import annotations

import threading
import uuid
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import (
    APIRouter,
    HTTPException,
    status,
)
from pydantic import BaseModel

import backend.project_service as project_service

from agents.coder import (
    validate_file_path,
)
from backend.project_repository import (
    create_project_version,
    get_project,
    list_project_versions,
)
from execution.executor import (
    DockerExecutor,
)
from validation.static_validator import (
    validate_project,
)


router = APIRouter(
    tags=["project rollback"],
)


class ProjectRollbackResponse(BaseModel):
    job_id: str
    root_job_id: str
    restored_version: int
    status: str
    message: str


def _get_version(
    job_id: str,
    version_number: int,
) -> dict[str, Any] | None:
    versions = list_project_versions(
        job_id
    )

    for version in versions:
        if (
            int(
                version.get(
                    "version_number",
                    0,
                )
            )
            == version_number
        ):
            return version

    return None


def _resolve_root_project(
    requested_job_id: str,
) -> tuple[str, dict[str, Any]]:
    requested_project = (
        project_service.get_project_job(
            requested_job_id
        )
    )

    if requested_project is None:
        raise LookupError(
            "Project was not found."
        )

    root_job_id = str(
        requested_project.get(
            "root_job_id"
        )
        or requested_project.get(
            "parent_job_id"
        )
        or requested_job_id
    )

    root_project = get_project(
        root_job_id
    )

    if root_project is None:
        root_project = (
            requested_project
        )

    return (
        root_job_id,
        root_project,
    )


def _create_rollback_directory() -> Path:
    run_id = (
        datetime.now().strftime(
            "%Y%m%d-%H%M%S"
        )
        + "-rollback-"
        + uuid.uuid4().hex[:8]
    )

    directory = Path(
        "generated",
        "runs",
        run_id,
    ).resolve()

    if directory.exists():
        raise ValueError(
            "Rollback directory already exists."
        )

    directory.mkdir(
        parents=True,
        exist_ok=False,
    )

    return directory


def _write_version_files(
    version: dict[str, Any],
    project_directory: Path,
) -> list[dict[str, Any]]:
    raw_files = version.get(
        "files",
        [],
    )

    if not isinstance(
        raw_files,
        list,
    ):
        raise ValueError(
            "The selected version has an "
            "invalid files field."
        )

    if not raw_files:
        raise ValueError(
            "The selected version contains "
            "no files."
        )

    validated_files: list[
        tuple[
            str,
            Path,
            str,
            dict[str, Any],
        ]
    ] = []

    normalized_files: list[
        dict[str, Any]
    ] = []

    seen_paths: set[str] = set()

    for raw_file in raw_files:
        if not isinstance(
            raw_file,
            dict,
        ):
            raise ValueError(
                "A stored version file is invalid."
            )

        safe_path = validate_file_path(
            str(
                raw_file.get(
                    "path",
                    "",
                )
            )
        )

        if safe_path in seen_paths:
            raise ValueError(
                "The selected version contains "
                f"a duplicate file: {safe_path}"
            )

        seen_paths.add(safe_path)

        target = project_directory.joinpath(
            *Path(safe_path).parts
        ).resolve()

        try:
            target.relative_to(
                project_directory
            )

        except ValueError as error:
            raise ValueError(
                "A version file attempted to "
                "escape the project directory: "
                f"{safe_path}"
            ) from error

        content = str(
            raw_file.get(
                "content",
                "",
            )
        )

        language = str(
            raw_file.get(
                "language",
                _language_from_path(
                    safe_path
                ),
            )
        )

        normalized_file = {
            "path": safe_path,
            "content": content,
            "language": language,
        }

        validated_files.append(
            (
                safe_path,
                target,
                content,
                normalized_file,
            )
        )

    for (
        _safe_path,
        target,
        content,
        normalized_file,
    ) in validated_files:
        target.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        target.write_text(
            content,
            encoding="utf-8",
        )

        normalized_files.append(
            normalized_file
        )

    return normalized_files


def _language_from_path(
    file_path: str,
) -> str:
    suffix = Path(
        file_path
    ).suffix.lower()

    languages = {
        ".py": "python",
        ".js": "javascript",
        ".jsx": "javascript",
        ".ts": "typescript",
        ".tsx": "typescript",
        ".html": "html",
        ".css": "css",
        ".json": "json",
        ".md": "markdown",
        ".txt": "text",
        ".yaml": "yaml",
        ".yml": "yaml",
        ".toml": "toml",
    }

    return languages.get(
        suffix,
        "text",
    )


def _format_validation_issues(
    issues: list[object],
) -> str:
    formatted: list[str] = []

    for issue in issues:
        file_name = getattr(
            issue,
            "file",
            getattr(
                issue,
                "file_path",
                "unknown",
            ),
        )

        line = getattr(
            issue,
            "line",
            0,
        )

        column = getattr(
            issue,
            "column",
            0,
        )

        message = getattr(
            issue,
            "message",
            str(issue),
        )

        formatted.append(
            f"{file_name}:"
            f"{line}:"
            f"{column}: "
            f"{message}"
        )

    return "\n".join(
        formatted
    )


def _create_rollback_job(
    requested_job_id: str,
    version_number: int,
) -> dict[str, Any]:
    if version_number < 1:
        raise ValueError(
            "Version number must be "
            "greater than zero."
        )

    (
        root_job_id,
        root_project,
    ) = _resolve_root_project(
        requested_job_id
    )

    version = _get_version(
        root_job_id,
        version_number,
    )

    if version is None:
        raise LookupError(
            f"Project version "
            f"{version_number} was not found."
        )

    rollback_job_id = (
        uuid.uuid4().hex
    )

    prompt = str(
        root_project.get(
            "prompt",
            "",
        )
    )

    selected_model = (
        root_project.get(
            "selected_model"
        )
    )

    selected_model_name = (
        root_project.get(
            "selected_model_name"
        )
    )

    job: dict[str, Any] = {
        "job_id": rollback_job_id,
        "prompt": prompt,
        "status": "queued",
        "current_stage": (
            "rollback_queued"
        ),
        "current_message": (
            f"Rollback to version "
            f"{version_number} is waiting "
            "to start."
        ),
        "success": None,
        "requested_execution_mode": (
            root_project.get(
                "requested_execution_mode",
                "auto",
            )
        ),
        "requested_models": list(
            root_project.get(
                "requested_models",
                [],
            )
            or []
        ),
        "execution_mode": (
            root_project.get(
                "execution_mode"
            )
        ),
        "selected_model": (
            selected_model
        ),
        "selected_model_name": (
            selected_model_name
        ),
        "routing_reason": (
            "The project was restored from "
            f"version {version_number}."
        ),
        "selection_reason": (
            "Rollback does not generate new "
            "code with an AI model."
        ),
        "participating_models": [],
        "model_candidates": [],
        "project_directory": None,
        "debugger_attempts": 0,
        "test_repair_attempts": 0,
        "implementation_steps": [
            (
                f"Restore version "
                f"{version_number}."
            ),
            (
                "Validate restored source "
                "files."
            ),
            (
                "Run restored tests inside "
                "Docker."
            ),
        ],
        "files": [],
        "events": [
            {
                "stage": (
                    "rollback_queued"
                ),
                "message": (
                    f"Rollback to version "
                    f"{version_number} is "
                    "waiting to start."
                ),
            }
        ],
        "execution_stdout": "",
        "execution_stderr": "",
        "download_available": False,
        "download_url": None,
        "error": None,
        "job_type": (
            "project_rollback"
        ),
        "parent_job_id": (
            requested_job_id
        ),
        "root_job_id": (
            root_job_id
        ),
        "restored_version": (
            version_number
        ),
        "edit_instruction": None,
    }

    with project_service._jobs_lock:
        project_service._jobs[
            rollback_job_id
        ] = job

    project_service._persist_job(
        deepcopy(job)
    )

    worker = threading.Thread(
        target=_run_rollback_job,
        args=(
            rollback_job_id,
            root_job_id,
            version_number,
            version,
        ),
        daemon=True,
        name=(
            "project-rollback-"
            f"{rollback_job_id[:8]}"
        ),
    )

    worker.start()

    return deepcopy(job)


def _run_rollback_job(
    rollback_job_id: str,
    root_job_id: str,
    version_number: int,
    version: dict[str, Any],
) -> None:
    project_directory: (
        Path | None
    ) = None

    try:
        project_service._update_job(
            rollback_job_id,
            status="running",
            current_stage=(
                "rollback_starting"
            ),
            current_message=(
                f"Restoring project "
                f"version {version_number}."
            ),
            error=None,
        )

        project_service._append_event(
            job_id=rollback_job_id,
            stage="rollback_starting",
            message=(
                f"Restoring version "
                f"{version_number} into a "
                "new project directory."
            ),
        )

        with project_service._generation_lock:
            project_directory = (
                _create_rollback_directory()
            )

            files = _write_version_files(
                version=version,
                project_directory=(
                    project_directory
                ),
            )

            project_service._update_job(
                rollback_job_id,
                project_directory=str(
                    project_directory
                ),
                files=files,
            )

            project_service._append_event(
                job_id=rollback_job_id,
                stage=(
                    "rollback_files_restored"
                ),
                message=(
                    f"Restored {len(files)} "
                    "file(s)."
                ),
            )

            validation = validate_project(
                project_directory
            )

            if validation.issues:
                issue_text = (
                    _format_validation_issues(
                        validation.issues
                    )
                )

                project_service._append_event(
                    job_id=rollback_job_id,
                    stage=(
                        "rollback_validation_failed"
                    ),
                    message=issue_text,
                )

                project_service._update_job(
                    rollback_job_id,
                    status="failed",
                    success=False,
                    current_stage=(
                        "rollback_validation_failed"
                    ),
                    current_message=(
                        "The restored version has "
                        "invalid Python syntax."
                    ),
                    execution_stdout="",
                    execution_stderr="",
                    download_available=False,
                    download_url=None,
                    error=issue_text,
                )

                return

            project_service._append_event(
                job_id=rollback_job_id,
                stage=(
                    "rollback_validation_passed"
                ),
                message=(
                    "Restored files passed "
                    "static validation."
                ),
            )

            project_service._append_event(
                job_id=rollback_job_id,
                stage=(
                    "rollback_docker_execution"
                ),
                message=(
                    "Running restored project "
                    "tests inside Docker."
                ),
            )

            executor = DockerExecutor()

            execution = executor.execute(
                project_directory
            )

        if execution.infrastructure_failed:
            error_message = (
                execution.stderr.strip()
                or execution.stdout.strip()
                or (
                    "Docker execution "
                    "infrastructure failed."
                )
            )

            project_service._append_event(
                job_id=rollback_job_id,
                stage=(
                    "rollback_execution_error"
                ),
                message=error_message,
            )

            project_service._update_job(
                rollback_job_id,
                status="failed",
                success=False,
                current_stage=(
                    "rollback_execution_error"
                ),
                current_message=(
                    "Could not verify the "
                    "restored project."
                ),
                execution_stdout=(
                    execution.stdout
                ),
                execution_stderr=(
                    execution.stderr
                ),
                download_available=False,
                download_url=None,
                error=error_message,
            )

            return

        if not execution.tests_passed:
            error_message = (
                execution.stdout.strip()
                or execution.stderr.strip()
                or (
                    "Restored project tests failed."
                )
            )

            project_service._append_event(
                job_id=rollback_job_id,
                stage=(
                    "rollback_tests_failed"
                ),
                message=(
                    "The restored files were "
                    "preserved, but their tests "
                    "did not pass."
                ),
            )

            project_service._update_job(
                rollback_job_id,
                status="failed",
                success=False,
                current_stage=(
                    "rollback_tests_failed"
                ),
                current_message=(
                    "Restored project tests failed."
                ),
                execution_stdout=(
                    execution.stdout
                ),
                execution_stderr=(
                    execution.stderr
                ),
                download_available=False,
                download_url=None,
                error=error_message,
            )

            return

        project_service._append_event(
            job_id=rollback_job_id,
            stage="rollback_completed",
            message=(
                f"Version {version_number} "
                "was restored and verified."
            ),
        )

        project_service._update_job(
            rollback_job_id,
            status="completed",
            success=True,
            current_stage=(
                "rollback_completed"
            ),
            current_message=(
                f"Version {version_number} "
                "was restored successfully."
            ),
            execution_stdout=(
                execution.stdout
            ),
            execution_stderr=(
                execution.stderr
            ),
            download_available=True,
            download_url=(
                f"/api/projects/"
                f"{rollback_job_id}/download"
            ),
            error=None,
        )

        create_project_version(
            job_id=root_job_id,
            files=files,
            instruction=(
                f"Rollback to version "
                f"{version_number}"
            ),
            result={
                "status": (
                    "rollback_completed"
                ),
                "rollback_job_id": (
                    rollback_job_id
                ),
                "restored_version": (
                    version_number
                ),
                "tests_passed": True,
            },
        )

        project_service._append_event(
            job_id=root_job_id,
            stage=(
                "project_version_restored"
            ),
            message=(
                f"Version {version_number} "
                "was restored as job "
                f"{rollback_job_id}."
            ),
        )

    except Exception as error:
        error_message = str(error)

        project_service._append_event(
            job_id=rollback_job_id,
            stage=(
                "rollback_backend_error"
            ),
            message=error_message,
        )

        project_service._update_job(
            rollback_job_id,
            status="failed",
            success=False,
            current_stage=(
                "rollback_backend_error"
            ),
            current_message=(
                "Project rollback failed."
            ),
            project_directory=(
                str(project_directory)
                if project_directory
                else None
            ),
            download_available=False,
            download_url=None,
            error=error_message,
        )


@router.post(
    "/projects/{job_id}/versions/"
    "{version_number}/rollback",
    response_model=(
        ProjectRollbackResponse
    ),
    status_code=(
        status.HTTP_202_ACCEPTED
    ),
)
def rollback_project_version(
    job_id: str,
    version_number: int,
) -> ProjectRollbackResponse:
    try:
        job = _create_rollback_job(
            requested_job_id=job_id,
            version_number=(
                version_number
            ),
        )

    except LookupError as error:
        raise HTTPException(
            status_code=(
                status.HTTP_404_NOT_FOUND
            ),
            detail=str(error),
        ) from error

    except ValueError as error:
        raise HTTPException(
            status_code=(
                status.HTTP_400_BAD_REQUEST
            ),
            detail=str(error),
        ) from error

    return ProjectRollbackResponse(
        job_id=str(job["job_id"]),
        root_job_id=str(
            job["root_job_id"]
        ),
        restored_version=int(
            job["restored_version"]
        ),
        status=str(job["status"]),
        message=str(
            job["current_message"]
        ),
    )