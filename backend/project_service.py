from __future__ import annotations

import threading
import uuid
from copy import deepcopy
from dataclasses import (
    asdict,
    is_dataclass,
)
from pathlib import Path
from typing import Any

from backend.file_service import (
    has_static_preview,
    read_generated_files,
)
from backend.project_repository import (
    create_project_version,
    get_project,
    list_projects,
    save_project,
)
from models.registry import (
    list_models,
)
from ollama_client import (
    list_installed_models,
)
from orchestrator import (
    CodingAgentOrchestrator,
)


VALID_EXECUTION_MODES = {
    "auto",
    "instant",
    "quick",
    "balanced",
    "full",
    "custom",
}

MAXIMUM_SELECTED_MODELS = 4

_jobs: dict[
    str,
    dict[str, Any],
] = {}

_jobs_lock = threading.Lock()

# Only one complete project pipeline runs at a time.
# Models inside that project can still run concurrently.
_generation_lock = threading.Lock()


def normalize_model_ids(
    selected_models: (
        list[str]
        | tuple[str, ...]
        | None
    ),
) -> list[str]:
    normalized: list[str] = []

    for model_id in (
        selected_models or []
    ):
        value = str(
            model_id
        ).strip()

        if (
            value
            and value not in normalized
        ):
            normalized.append(
                value
            )

    if (
        len(normalized)
        > MAXIMUM_SELECTED_MODELS
    ):
        raise ValueError(
            "A maximum of four models "
            "can be selected."
        )

    return normalized


def get_available_models() -> dict[
    str,
    Any,
]:
    installed_models = set(
        list_installed_models()
    )

    models: list[
        dict[str, Any]
    ] = []

    for model in list_models():
        installed = (
            model.model_id
            in installed_models
        )

        if (
            not installed
            and ":"
            not in model.model_id
        ):
            installed = (
                f"{model.model_id}:latest"
                in installed_models
            )

        models.append(
            {
                "model_id": (
                    model.model_id
                ),
                "display_name": (
                    model.display_name
                ),
                "provider": (
                    model.provider
                ),
                "tier": (
                    model.tier
                ),
                "primary_role": (
                    model.primary_role
                ),
                "installed": installed,
                "priority": (
                    model.priority
                ),
            }
        )

    return {
        "models": models,
        "maximum_selected_models": (
            MAXIMUM_SELECTED_MODELS
        ),
    }


def _persist_job(
    job: dict[str, Any],
) -> None:
    try:
        save_project(
            project=job,
            prompt=str(
                job.get(
                    "prompt",
                    "",
                )
            ),
        )

    except Exception as error:
        print(
            "[history_warning] "
            "Could not save project history: "
            f"{error}",
            flush=True,
        )


def _restore_persisted_jobs() -> None:
    try:
        saved_jobs = list_projects(
            limit=500,
        )

    except Exception as error:
        print(
            "[history_warning] "
            "Could not restore project history: "
            f"{error}",
            flush=True,
        )

        return

    for saved_job in saved_jobs:
        job_id = str(
            saved_job.get(
                "job_id",
                "",
            )
        )

        if not job_id:
            continue

        status = str(
            saved_job.get(
                "status",
                "failed",
            )
        )

        if status in {
            "queued",
            "running",
        }:
            project_directory = saved_job.get("project_directory")
            has_saved_code = bool(
                project_directory
                and Path(str(project_directory)).is_dir()
            )
            saved_job.update(
                {
                    "status": "interrupted",
                    "success": False,
                    "current_stage": (
                        "interrupted"
                    ),
                    "current_message": (
                        "The backend restarted "
                        "before this job completed."
                    ),
                    "error": (
                        "Project generation was "
                        "interrupted by a backend "
                        "restart."
                    ),
                    "download_available": has_saved_code,
                    "download_url": (
                        f"/api/projects/{job_id}/download"
                        if has_saved_code else None
                    ),
                }
            )

            _persist_job(
                saved_job
            )

        _jobs[job_id] = saved_job


def create_project_job(
    prompt: str,
    max_debug_attempts: int,
    max_test_repair_attempts: int = 3,
    execution_mode: str = "auto",
    selected_models: (
        list[str]
        | tuple[str, ...]
        | None
    ) = None,
) -> dict[str, Any]:
    normalized_mode = (
        execution_mode
        .strip()
        .lower()
    )

    if (
        normalized_mode
        not in VALID_EXECUTION_MODES
    ):
        raise ValueError(
            "Execution mode must be auto, "
            "instant, quick, balanced, "
            "full or custom."
        )

    normalized_models = (
        normalize_model_ids(
            selected_models
        )
    )

    if (
        normalized_mode == "custom"
        and not normalized_models
    ):
        raise ValueError(
            "Custom mode requires at least "
            "one selected model."
        )

    clean_prompt = prompt.strip()

    if not clean_prompt:
        raise ValueError(
            "Project prompt cannot be empty."
        )

    job_id = uuid.uuid4().hex

    job: dict[str, Any] = {
        "job_id": job_id,
        "prompt": clean_prompt,
        "status": "queued",
        "current_stage": "queued",
        "current_message": (
            "Project generation is waiting "
            "to start."
        ),
        "success": None,
        "requested_execution_mode": (
            normalized_mode
        ),
        "requested_models": list(
            normalized_models
        ),
        "execution_mode": None,
        "selected_model": None,
        "selected_model_name": None,
        "routing_reason": None,
        "selection_reason": None,
        "participating_models": [],
        "model_candidates": [],
        "project_directory": None,
        "preview_available": False,
        "debugger_attempts": 0,
        "test_repair_attempts": 0,
        "implementation_steps": [],
        "files": [],
        "events": [],
        "execution_stdout": "",
        "execution_stderr": "",
        "original_execution_stdout": "",
        "original_execution_stderr": "",
        "verification_level": None,
        "verification_message": None,
        "download_available": False,
        "download_url": None,
        "error": None,
    }

    with _jobs_lock:
        _jobs[job_id] = job

    _persist_job(
        deepcopy(job)
    )

    worker = threading.Thread(
        target=_run_project_job,
        args=(
            job_id,
            clean_prompt,
            max_debug_attempts,
            max_test_repair_attempts,
            normalized_mode,
            normalized_models,
        ),
        daemon=True,
        name=(
            f"project-job-"
            f"{job_id[:8]}"
        ),
    )

    worker.start()

    return deepcopy(job)


def get_project_job(
    job_id: str,
) -> dict[str, Any] | None:
    with _jobs_lock:
        job = _jobs.get(
            job_id
        )

        if job is not None:
            result = deepcopy(job)
            result["preview_available"] = has_static_preview(
                result.get("project_directory")
            )
            return result

    stored = get_project(
        job_id
    )

    if stored is None:
        return None

    with _jobs_lock:
        _jobs[job_id] = stored

    result = deepcopy(stored)
    result["preview_available"] = has_static_preview(
        result.get("project_directory")
    )
    return result


def list_project_jobs() -> list[
    dict[str, Any]
]:
    try:
        jobs = list_projects(
            limit=500,
        )

    except Exception:
        with _jobs_lock:
            jobs = [
                deepcopy(job)
                for job
                in _jobs.values()
            ]

        jobs.reverse()

    for job in jobs:
        job["preview_available"] = has_static_preview(
            job.get("project_directory")
        )

    return jobs


def _update_job(
    job_id: str,
    **updates: Any,
) -> None:
    snapshot: (
        dict[str, Any] | None
    ) = None

    with _jobs_lock:
        job = _jobs.get(
            job_id
        )

        if job is None:
            return

        job.update(
            updates
        )

        snapshot = deepcopy(
            job
        )

    if snapshot is not None:
        _persist_job(
            snapshot
        )


def _append_event(
    job_id: str,
    stage: str,
    message: str,
) -> None:
    snapshot: (
        dict[str, Any] | None
    ) = None

    with _jobs_lock:
        job = _jobs.get(
            job_id
        )

        if job is None:
            return

        job["current_stage"] = stage
        job["current_message"] = message

        job["events"].append(
            {
                "stage": stage,
                "message": message,
            }
        )

        if (
            stage
            == "execution_mode_selected"
        ):
            normalized_message = (
                message.lower()
            )

            for mode in (
                "instant",
                "quick",
                "balanced",
                "full",
                "custom",
            ):
                marker = (
                    f"execution mode: "
                    f"{mode}"
                )

                if (
                    marker
                    in normalized_message
                ):
                    job[
                        "execution_mode"
                    ] = mode

                    break

        if stage == "model_roster":
            for prefix in (
                "Participating model team:",
                "Participating model:",
                "Parallel model team:",
                "Active model team:",
                "Active model:",
            ):
                if not message.startswith(
                    prefix
                ):
                    continue

                text = message[
                    len(prefix):
                ].strip()

                job[
                    "participating_models"
                ] = [
                    item.strip()
                    for item
                    in text.split(",")
                    if item.strip()
                ]

                break

        snapshot = deepcopy(
            job
        )

    if snapshot is not None:
        _persist_job(
            snapshot
        )


def _runs_root() -> Path:
    return Path(
        "generated",
        "runs",
    ).resolve()


def _publish_code_preview(
    job_id: str,
    project_directory: str | Path,
) -> bool:
    """
    Publish source files immediately after the orchestrator
    reports that selected code has been saved.

    Testing and Docker execution continue in the background.
    """
    root = _runs_root()
    project_path = Path(project_directory).resolve()
    try:
        project_path.relative_to(root)
    except ValueError:
        return False

    try:
        files = read_generated_files(
            project_path
        )

    except Exception as error:
        _append_event(
            job_id=job_id,
            stage=(
                "code_preview_warning"
            ),
            message=(
                "Generated code was saved, "
                "but preview loading failed: "
                f"{error}"
            ),
        )

        return False

    if not files:
        return False

    _update_job(
        job_id,
        project_directory=str(
            project_path
        ),
        preview_available=has_static_preview(project_path),
        files=files,
        download_available=False,
        download_url=None,
    )

    _append_event(
        job_id=job_id,
        stage="code_preview_ready",
        message=(
            "Code preview is ready with "
            f"{len(files)} file(s). "
            "Tests and verification are "
            "continuing in the background."
        ),
    )

    return True


def _normalize_execution_mode(
    value: Any,
) -> str | None:
    if value is None:
        return None

    normalized = str(
        getattr(
            value,
            "value",
            value,
        )
    ).strip().lower()

    if normalized in {
        "instant",
        "quick",
        "balanced",
        "full",
        "custom",
    }:
        return normalized

    return None


def _safe_result_value(
    result: Any,
    name: str,
    default: Any,
) -> Any:
    return getattr(
        result,
        name,
        default,
    )


def _candidate_value(
    candidate: Any,
    data: dict[str, Any],
    key: str,
    default: Any,
) -> Any:
    if key in data:
        return data[key]

    return getattr(
        candidate,
        key,
        default,
    )


def _language_from_path(
    file_path: str,
) -> str:
    normalized = (
        file_path
        .replace(
            "\\",
            "/",
        )
        .lower()
    )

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
        ".txt": "plaintext",
        ".toml": "toml",
        ".yaml": "yaml",
        ".yml": "yaml",
    }

    for extension, language in (
        languages.items()
    ):
        if normalized.endswith(
            extension
        ):
            return language

    return "plaintext"


def _candidate_files(
    candidate: Any,
) -> list[
    dict[str, str]
]:
    artifact = getattr(
        candidate,
        "artifact",
        None,
    )

    raw_files = getattr(
        artifact,
        "files",
        [],
    ) or []

    files: list[
        dict[str, str]
    ] = []

    for generated_file in raw_files:
        path = str(
            getattr(
                generated_file,
                "path",
                "unknown.txt",
            )
        )

        content = str(
            getattr(
                generated_file,
                "content",
                "",
            )
        )

        files.append(
            {
                "path": path,
                "content": content,
                "language": (
                    _language_from_path(
                        path
                    )
                ),
            }
        )

    return files


def _candidate_to_dict(
    candidate: Any,
) -> dict[str, Any]:
    data: dict[
        str,
        Any,
    ] = {}

    if is_dataclass(
        candidate
    ):
        try:
            data = asdict(
                candidate
            )

        except TypeError:
            data = {}

    model_id = _candidate_value(
        candidate,
        data,
        "model_id",
        "unknown",
    )

    display_name = _candidate_value(
        candidate,
        data,
        "display_name",
        str(model_id),
    )

    provider = _candidate_value(
        candidate,
        data,
        "provider",
        "Local",
    )

    role = _candidate_value(
        candidate,
        data,
        "role",
        "Candidate",
    )

    success = _candidate_value(
        candidate,
        data,
        "success",
        False,
    )

    duration = _candidate_value(
        candidate,
        data,
        "duration_seconds",
        0.0,
    )

    score = _candidate_value(
        candidate,
        data,
        "validation_score",
        0,
    )

    issues = _candidate_value(
        candidate,
        data,
        "validation_issues",
        [],
    )

    error = _candidate_value(
        candidate,
        data,
        "error",
        None,
    )
    failure_type = _candidate_value(candidate, data, "failure_type", None)
    recovery_model_id = _candidate_value(candidate, data, "recovery_model_id", None)
    recovery_attempts = _candidate_value(candidate, data, "recovery_attempts", 0)

    return {
        "model_id": str(
            model_id
        ),
        "display_name": str(
            display_name
        ),
        "provider": str(
            provider
        ),
        "role": str(
            role
        ),
        "success": bool(
            success
        ),
        "duration_seconds": round(
            float(
                duration or 0
            ),
            2,
        ),
        "validation_score": int(
            score or 0
        ),
        "validation_issues": [
            str(issue)
            for issue in (
                issues or []
            )
        ],
        "files": (
            _candidate_files(
                candidate
            )
        ),
        "error": (
            str(error)
            if error is not None
            else None
        ),
        "failure_type": failure_type,
        "recovery_model_id": recovery_model_id,
        "recovery_attempts": int(recovery_attempts or 0),
    }


def retry_verification_job(job_id: str) -> dict[str, Any]:
    """Queue verification for saved code without creating a new application."""
    job = get_project_job(job_id)
    if job is None:
        raise ValueError("Project job was not found.")
    if job.get("status") in {"queued", "running"}:
        raise ValueError("Project verification is already running.")

    project_directory = job.get("project_directory")
    if not project_directory:
        raise ValueError("This project has no saved application to verify.")
    directory = Path(str(project_directory)).resolve()
    try:
        directory.relative_to(_runs_root())
    except ValueError as error:
        raise ValueError("Saved project is outside the generated runs directory.") from error
    if not directory.is_dir():
        raise ValueError("Saved project files could not be found.")

    _update_job(
        job_id,
        status="queued",
        success=None,
        error=None,
        verification_level=None,
        verification_message=None,
        current_stage="verification_queued",
        current_message="Verification retry is waiting to start; application source will not be regenerated.",
    )
    _append_event(
        job_id,
        "verification_queued",
        "Queued verification retry for the saved application; source generation is skipped.",
    )
    worker = threading.Thread(
        target=_run_verification_retry_job,
        args=(job_id,),
        daemon=True,
        name=f"verification-retry-{job_id[:8]}",
    )
    worker.start()
    return get_project_job(job_id) or job


def _run_verification_retry_job(job_id: str) -> None:
    job = get_project_job(job_id)
    if job is None:
        return
    project_directory = str(job.get("project_directory") or "")

    def progress_callback(stage: str, message: str, _payload: dict[str, object]) -> None:
        _append_event(job_id, stage, message)

    _update_job(
        job_id,
        status="running",
        current_stage="verification_starting",
        current_message="Retrying verification for saved application files.",
    )
    try:
        with _generation_lock:
            orchestrator = CodingAgentOrchestrator(
                progress_callback=progress_callback,
                requested_execution_mode=str(
                    job.get("execution_mode") or job.get("requested_execution_mode") or "auto"
                ),
            )
            result = orchestrator.verify_saved_project(
                requirement=str(job.get("prompt") or ""),
                project_directory=project_directory,
                execution_mode=str(
                    job.get("execution_mode") or job.get("requested_execution_mode") or "auto"
                ),
            )

        files = read_generated_files(project_directory)
        final_status = (
            "completed"
            if result.success
            else (
                "execution_unsupported"
                if result.status == "execution_unsupported"
                else "verification_failed"
            )
        )
        _update_job(
            job_id,
            status=final_status,
            success=result.success,
            current_stage=result.status,
            current_message=(
                result.verification_message
                if result.verification_message
                else (result.error or "Saved application verification did not pass.")
            ),
            files=files,
            execution_stdout=result.execution_stdout,
            execution_stderr=result.execution_stderr,
            verification_level=result.verification_level,
            verification_message=result.verification_message,
            original_execution_stdout=(
                job.get("original_execution_stdout") or result.execution_stdout
            ),
            original_execution_stderr=(
                job.get("original_execution_stderr") or result.execution_stderr
            ),
            download_available=bool(files),
            download_url=f"/api/projects/{job_id}/download" if files else None,
            error=result.error,
        )
    except Exception as error:
        _update_job(
            job_id,
            status="verification_failed",
            success=False,
            current_stage="verification_failed",
            current_message="Saved application verification could not run.",
            error=str(error),
        )


def _run_project_job(
    job_id: str,
    prompt: str,
    max_debug_attempts: int,
    max_test_repair_attempts: int,
    execution_mode: str,
    selected_models: list[str],
) -> None:
    preview_published = False

    def progress_callback(
        stage: str,
        message: str,
        payload: dict[str, object],
    ) -> None:
        nonlocal preview_published

        _append_event(
            job_id=job_id,
            stage=stage,
            message=message,
        )

        model_candidate = payload.get("model_candidate")
        if isinstance(model_candidate, dict):
            current = get_project_job(job_id) or {}
            candidates = list(current.get("model_candidates", []))
            model_id = str(model_candidate.get("model_id", ""))
            candidates = [
                item for item in candidates
                if str(item.get("model_id", "")) != model_id
            ]
            candidates.append(model_candidate)
            _update_job(job_id, model_candidates=candidates)
        counter_updates = {
            key: payload[key]
            for key in ("test_repair_attempts", "debugger_attempts")
            if isinstance(payload.get(key), int)
        }
        if counter_updates:
            _update_job(job_id, **counter_updates)

        if stage in {"code_saved", "tests_saved", "correction_applied"}:
            artifact_directory = payload.get("project_directory")
            if not isinstance(artifact_directory, str):
                return
            preview_published = (
                _publish_code_preview(
                    job_id=job_id,
                    project_directory=artifact_directory,
                )
            ) or preview_published

    try:
        _update_job(
            job_id,
            status="running",
            current_stage="starting",
            current_message=(
                "Starting the coding-agent "
                "pipeline."
            ),
            error=None,
        )

        with _generation_lock:
            orchestrator = (
                CodingAgentOrchestrator(
                    max_debug_attempts=(
                        max_debug_attempts
                    ),
                    max_test_repair_attempts=(
                        max_test_repair_attempts
                    ),
                    progress_callback=(
                        progress_callback
                    ),
                    requested_execution_mode=(
                        execution_mode
                    ),
                    selected_model_ids=(
                        selected_models
                    ),
                )
            )

            result = orchestrator.run(
                requirement=prompt,
                execution_mode=(
                    execution_mode
                ),
                selected_model_ids=(
                    selected_models
                ),
            )

        project_directory = (
            _safe_result_value(
                result,
                "project_directory",
                None,
            )
        )

        files: list[
            dict[str, str]
        ] = []

        if project_directory:
            files = (
                read_generated_files(
                    project_directory
                )
            )

        raw_candidates = (
            _safe_result_value(
                result,
                "model_candidates",
                [],
            )
            or []
        )

        candidate_data = [
            _candidate_to_dict(
                candidate
            )
            for candidate
            in raw_candidates
        ]

        result_success = bool(
            _safe_result_value(
                result,
                "success",
                False,
            )
        )

        result_status = str(
            _safe_result_value(
                result,
                "status",
                "generation_failed",
            )
        )
        if result_success:
            final_status = "completed"
        elif result_status == "execution_unsupported":
            final_status = "execution_unsupported"
        elif project_directory:
            final_status = "verification_failed"
        else:
            final_status = "generation_failed"

        actual_mode = (
            _normalize_execution_mode(
                _safe_result_value(
                    result,
                    "execution_mode",
                    None,
                )
            )
        )

        current_job = (
            get_project_job(
                job_id
            )
        )

        if (
            actual_mode is None
            and current_job is not None
        ):
            actual_mode = (
                current_job.get(
                    "execution_mode"
                )
            )

        download_available = bool(project_directory and files)

        download_url = (
            (
                f"/api/projects/"
                f"{job_id}/download"
            )
            if download_available
            else None
        )

        verification_level = _safe_result_value(
            result,
            "verification_level",
            None,
        )
        raw_verification_message = _safe_result_value(
            result,
            "verification_message",
            None,
        )
        verification_message = (
            raw_verification_message
            if isinstance(raw_verification_message, str)
            else None
        )

        if result_success:
            current_message = (
                verification_message
                or "Project generated and verified."
            )
        elif (
            verification_level == "static_browser_smoke"
            and verification_message
        ):
            current_message = verification_message
        elif result_status == "verification_incomplete":
            current_message = str(
                _safe_result_value(
                    result,
                    "error",
                    "Code generated; verification incomplete.",
                )
            )
        elif result_status == "execution_unsupported":
            current_message = str(
                _safe_result_value(
                    result,
                    "error",
                    "No configured verification runtime supports this project.",
                )
            )
        elif project_directory:
            current_message = (
                "Code is saved, but verification did not pass."
            )
        else:
            current_message = "Project generation did not complete."

        final_updates = {
            "status": final_status,
            "current_stage": (
                result_status
            ),
            "current_message": current_message,
            "success": result_success,
            "requested_execution_mode": (
                execution_mode
            ),
            "requested_models": list(
                selected_models
            ),
            "execution_mode": (
                actual_mode
            ),
            "selected_model": (
                _safe_result_value(
                    result,
                    "selected_model",
                    None,
                )
            ),
            "selected_model_name": (
                _safe_result_value(
                    result,
                    "selected_model_name",
                    None,
                )
            ),
            "routing_reason": (
                _safe_result_value(
                    result,
                    "routing_reason",
                    None,
                )
            ),
            "selection_reason": (
                _safe_result_value(
                    result,
                    "selection_reason",
                    None,
                )
            ),
            "participating_models": list(
                _safe_result_value(
                    result,
                    "participating_models",
                    [],
                )
                or []
            ),
            "model_candidates": (
                candidate_data
            ),
            "project_directory": (
                project_directory
            ),
            "preview_available": has_static_preview(
                project_directory
            ),
            "debugger_attempts": int(
                _safe_result_value(
                    result,
                    "debugger_attempts",
                    0,
                )
                or 0
            ),
            "test_repair_attempts": int(
                _safe_result_value(
                    result,
                    "test_repair_attempts",
                    0,
                )
                or 0
            ),
            "implementation_steps": [
                str(step)
                for step in (
                    _safe_result_value(
                        result,
                        "implementation_steps",
                        [],
                    )
                    or []
                )
            ],
            "files": files,
            "execution_stdout": str(
                _safe_result_value(
                    result,
                    "execution_stdout",
                    "",
                )
                or ""
            ),
            "execution_stderr": str(
                _safe_result_value(
                    result,
                    "execution_stderr",
                    "",
                )
                or ""
            ),
            "original_execution_stdout": str(
                _safe_result_value(
                    result,
                    "original_execution_stdout",
                    "",
                )
                or ""
            ),
            "original_execution_stderr": str(
                _safe_result_value(
                    result,
                    "original_execution_stderr",
                    "",
                )
                or ""
            ),
            "verification_level": verification_level,
            "verification_message": verification_message,
            "download_available": (
                download_available
            ),
            "download_url": (
                download_url
            ),
            "error": (
                _safe_result_value(
                    result,
                    "error",
                    None,
                )
            ),
        }

        _update_job(
            job_id,
            **final_updates,
        )

        if (
            result_success
            and files
        ):
            try:
                create_project_version(
                    job_id=job_id,
                    files=files,
                    instruction=(
                        "Initial project "
                        "generation"
                    ),
                    result={
                        "status": (
                            result_status
                        ),
                        "selected_model": (
                            final_updates[
                                "selected_model"
                            ]
                        ),
                        "execution_mode": (
                            actual_mode
                        ),
                        "debugger_attempts": (
                            final_updates[
                                "debugger_attempts"
                            ]
                        ),
                        "test_repair_attempts": (
                            final_updates[
                                "test_repair_attempts"
                            ]
                        ),
                    },
                )

            except Exception as error:
                _append_event(
                    job_id=job_id,
                    stage=(
                        "version_save_warning"
                    ),
                    message=(
                        "Project completed, but "
                        "the initial version could "
                        "not be saved: "
                        f"{error}"
                    ),
                )

    except Exception as error:
        message = str(
            error
        )

        _append_event(
            job_id=job_id,
            stage="backend_error",
            message=message,
        )

        _update_job(
            job_id,
            status="generation_failed",
            success=False,
            current_stage=(
                "backend_error"
            ),
            current_message=(
                "Backend execution failed."
            ),
            download_available=False,
            download_url=None,
            error=message,
        )


_restore_persisted_jobs()
