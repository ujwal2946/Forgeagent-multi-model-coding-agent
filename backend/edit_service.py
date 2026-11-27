from __future__ import annotations

import threading
import uuid
from copy import deepcopy
from pathlib import Path
from typing import Any

import backend.project_service as project_service

from backend.file_service import (
    read_generated_files,
)
from backend.project_repository import (
    create_project_version,
)
from edit_orchestrator import (
    ProjectEditOrchestrator,
)
from models.registry import (
    get_testing_model,
    list_models,
)


_edit_creation_lock = threading.Lock()


def _display_name_for_model(
    model_id: str,
) -> str:
    for model in list_models():
        if model.model_id == model_id:
            return model.display_name

    return model_id


def create_project_edit_job(
    parent_job_id: str,
    instruction: str,
    model_id: str | None = None,
    max_debug_attempts: int = 2,
    max_test_repair_attempts: int = 2,
) -> dict[str, Any]:
    clean_parent_job_id = (
        parent_job_id.strip()
    )

    clean_instruction = (
        instruction.strip()
    )

    if not clean_parent_job_id:
        raise ValueError(
            "The parent project ID is required."
        )

    if not clean_instruction:
        raise ValueError(
            "The edit instruction cannot be empty."
        )

    if max_debug_attempts < 0:
        raise ValueError(
            "max_debug_attempts cannot "
            "be negative."
        )

    if max_test_repair_attempts < 0:
        raise ValueError(
            "max_test_repair_attempts cannot "
            "be negative."
        )

    parent_job = (
        project_service.get_project_job(
            clean_parent_job_id
        )
    )

    if parent_job is None:
        raise LookupError(
            "The project to edit was not found."
        )

    if (
        parent_job.get("status")
        != "completed"
        or not parent_job.get("success")
    ):
        raise ValueError(
            "Only successfully completed "
            "projects can be edited."
        )

    parent_project_directory = (
        parent_job.get(
            "project_directory"
        )
    )

    if not parent_project_directory:
        raise ValueError(
            "The project does not have a "
            "generated directory."
        )

    resolved_parent_directory = Path(
        str(parent_project_directory)
    ).resolve()

    if not resolved_parent_directory.is_dir():
        raise ValueError(
            "The generated project directory "
            "could not be found."
        )

    selected_model = (
        str(model_id).strip()
        if model_id
        else ""
    )

    if not selected_model:
        selected_model = str(
            parent_job.get(
                "selected_model"
            )
            or ""
        ).strip()

    if not selected_model:
        selected_model = (
            get_testing_model().model_id
        )

    selected_model_name = (
        _display_name_for_model(
            selected_model
        )
    )

    edit_job_id = uuid.uuid4().hex

    original_prompt = str(
        parent_job.get(
            "prompt",
            "",
        )
    ).strip()

    job: dict[str, Any] = {
        "job_id": edit_job_id,
        "prompt": original_prompt,
        "status": "queued",
        "current_stage": "edit_queued",
        "current_message": (
            "Project update is waiting to start."
        ),
        "success": None,
        "requested_execution_mode": "custom",
        "requested_models": [
            selected_model
        ],
        "execution_mode": "custom",
        "selected_model": selected_model,
        "selected_model_name": (
            selected_model_name
        ),
        "routing_reason": (
            "The editing model was selected "
            "for an existing project update."
        ),
        "selection_reason": None,
        "participating_models": [
            selected_model
        ],
        "model_candidates": [],
        "project_directory": None,
        "debugger_attempts": 0,
        "test_repair_attempts": 0,
        "implementation_steps": [],
        "files": [],
        "events": [
            {
                "stage": "edit_queued",
                "message": (
                    "Project update is waiting "
                    "to start."
                ),
            }
        ],
        "execution_stdout": "",
        "execution_stderr": "",
        "download_available": False,
        "download_url": None,
        "error": None,
        "parent_job_id": (
            clean_parent_job_id
        ),
        "root_job_id": str(
            parent_job.get(
                "root_job_id"
            )
            or clean_parent_job_id
        ),
        "edit_instruction": (
            clean_instruction
        ),
        "job_type": "project_edit",
    }

    with _edit_creation_lock:
        with project_service._jobs_lock:
            project_service._jobs[
                edit_job_id
            ] = job

        project_service._persist_job(
            deepcopy(job)
        )

    worker = threading.Thread(
        target=_run_project_edit_job,
        args=(
            edit_job_id,
            clean_parent_job_id,
            original_prompt,
            clean_instruction,
            str(
                resolved_parent_directory
            ),
            selected_model,
            selected_model_name,
            max_debug_attempts,
            max_test_repair_attempts,
        ),
        daemon=True,
        name=(
            "project-edit-job-"
            f"{edit_job_id[:8]}"
        ),
    )

    worker.start()

    return deepcopy(job)


def _run_project_edit_job(
    edit_job_id: str,
    parent_job_id: str,
    original_prompt: str,
    edit_instruction: str,
    parent_project_directory: str,
    model_id: str,
    model_name: str,
    max_debug_attempts: int,
    max_test_repair_attempts: int,
) -> None:
    def progress_callback(
        stage: str,
        message: str,
    ) -> None:
        project_service._append_event(
            job_id=edit_job_id,
            stage=stage,
            message=message,
        )

        project_service._update_job(
            edit_job_id,
            current_stage=stage,
            current_message=message,
        )

    try:
        project_service._update_job(
            edit_job_id,
            status="running",
            current_stage="edit_starting",
            current_message=(
                "Starting the project-editing "
                "pipeline."
            ),
            error=None,
        )

        with project_service._generation_lock:
            orchestrator = (
                ProjectEditOrchestrator(
                    model_id=model_id,
                    max_debug_attempts=(
                        max_debug_attempts
                    ),
                    max_test_repair_attempts=(
                        max_test_repair_attempts
                    ),
                    progress_callback=(
                        progress_callback
                    ),
                )
            )

            result = orchestrator.run(
                original_requirement=(
                    original_prompt
                ),
                edit_instruction=(
                    edit_instruction
                ),
                source_project_directory=(
                    parent_project_directory
                ),
            )

        project_directory = (
            result.project_directory
        )

        files: list[
            dict[str, str]
        ] = []

        if project_directory:
            files = read_generated_files(
                project_directory
            )

        result_success = bool(
            result.success
        )

        final_status = (
            "completed"
            if result_success
            else "failed"
        )

        download_available = bool(
            result_success
            and project_directory
            and files
        )

        download_url = (
            (
                f"/api/projects/"
                f"{edit_job_id}/download"
            )
            if download_available
            else None
        )

        project_service._update_job(
            edit_job_id,
            status=final_status,
            current_stage=(
                result.status
            ),
            current_message=(
                "Project update completed "
                "and verified."
                if result_success
                else (
                    "Project update did "
                    "not complete."
                )
            ),
            success=result_success,
            execution_mode="custom",
            selected_model=model_id,
            selected_model_name=model_name,
            participating_models=[
                model_id
            ],
            selection_reason=(
                "The selected editing model "
                "updated the existing project."
            ),
            project_directory=(
                project_directory
            ),
            debugger_attempts=(
                result.debugger_attempts
            ),
            test_repair_attempts=(
                result.test_repair_attempts
            ),
            implementation_steps=list(
                result.edit_summary
            ),
            files=files,
            execution_stdout=(
                result.execution_stdout
            ),
            execution_stderr=(
                result.execution_stderr
            ),
            download_available=(
                download_available
            ),
            download_url=download_url,
            error=result.error,
        )

        if result_success and files:
            root_job = (
                project_service
                .get_project_job(
                    parent_job_id
                )
            )

            version_owner_job_id = str(
                (
                    root_job or {}
                ).get(
                    "root_job_id"
                )
                or parent_job_id
            )

            create_project_version(
                job_id=(
                    version_owner_job_id
                ),
                files=files,
                instruction=(
                    edit_instruction
                ),
                result={
                    "status": result.status,
                    "edit_job_id": (
                        edit_job_id
                    ),
                    "parent_job_id": (
                        parent_job_id
                    ),
                    "model_id": model_id,
                    "debugger_attempts": (
                        result
                        .debugger_attempts
                    ),
                    "test_repair_attempts": (
                        result
                        .test_repair_attempts
                    ),
                    "updated_files": list(
                        result.updated_files
                    ),
                    "deleted_files": list(
                        result.deleted_files
                    ),
                },
            )

            project_service._append_event(
                job_id=parent_job_id,
                stage="project_edited",
                message=(
                    "A verified project update "
                    f"was created as job "
                    f"{edit_job_id}."
                ),
            )

    except Exception as error:
        error_message = str(error)

        project_service._append_event(
            job_id=edit_job_id,
            stage="edit_backend_error",
            message=error_message,
        )

        project_service._update_job(
            edit_job_id,
            status="failed",
            success=False,
            current_stage=(
                "edit_backend_error"
            ),
            current_message=(
                "The project-editing backend "
                "failed."
            ),
            download_available=False,
            download_url=None,
            error=error_message,
        )