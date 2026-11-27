from __future__ import annotations

from typing import Any

from fastapi import (
    APIRouter,
    HTTPException,
    status,
)
from pydantic import (
    BaseModel,
    Field,
    field_validator,
)

from backend.edit_service import (
    create_project_edit_job,
)
from backend.project_repository import (
    get_project,
    list_projects,
)


router = APIRouter(
    tags=["project conversation"],
)


class ProjectMessageRequest(BaseModel):
    content: str = Field(
        min_length=3,
        max_length=20_000,
    )

    model_id: str | None = Field(
        default=None,
        max_length=200,
    )

    max_debug_attempts: int = Field(
        default=2,
        ge=0,
        le=5,
    )

    max_test_repair_attempts: int = Field(
        default=2,
        ge=0,
        le=5,
    )

    @field_validator("content")
    @classmethod
    def normalize_content(
        cls,
        value: str,
    ) -> str:
        normalized = value.strip()

        if not normalized:
            raise ValueError(
                "Message content cannot "
                "be empty."
            )

        return normalized

    @field_validator("model_id")
    @classmethod
    def normalize_model_id(
        cls,
        value: str | None,
    ) -> str | None:
        if value is None:
            return None

        normalized = value.strip()

        return normalized or None


class ProjectMessageResponse(BaseModel):
    job_id: str
    parent_job_id: str
    root_job_id: str
    status: str
    message: str


def _get_project_or_404(
    job_id: str,
) -> dict[str, Any]:
    project = get_project(
        job_id
    )

    if project is None:
        raise HTTPException(
            status_code=(
                status.HTTP_404_NOT_FOUND
            ),
            detail="Project was not found.",
        )

    return project


def _resolve_root_job_id(
    project: dict[str, Any],
) -> str:
    return str(
        project.get("root_job_id")
        or project.get("parent_job_id")
        or project.get("job_id")
    )


def _project_belongs_to_root(
    project: dict[str, Any],
    root_job_id: str,
) -> bool:
    project_job_id = str(
        project.get(
            "job_id",
            "",
        )
    )

    project_root_job_id = str(
        project.get(
            "root_job_id",
            "",
        )
    )

    return (
        project_job_id == root_job_id
        or project_root_job_id
        == root_job_id
    )


def _assistant_message(
    project: dict[str, Any],
) -> str:
    status_value = str(
        project.get(
            "status",
            "unknown",
        )
    )

    if (
        status_value == "completed"
        and project.get("success")
        is True
    ):
        if (
            project.get("job_type")
            == "project_rollback"
        ):
            return (
                "The requested version was "
                "restored and verified successfully."
            )

        if (
            project.get("job_type")
            == "project_edit"
        ):
            return (
                "The requested project changes "
                "were applied and all tests passed."
            )

        return (
            "The project was generated and "
            "verified successfully."
        )

    if status_value in {
        "queued",
        "running",
    }:
        return str(
            project.get(
                "current_message",
                "The project is still processing.",
            )
        )

    return str(
        project.get("error")
        or project.get(
            "current_message",
            "The project did not complete.",
        )
    )


def _build_conversation(
    root_job_id: str,
) -> list[dict[str, Any]]:
    projects = list_projects(
        limit=500
    )

    related_projects = [
        project
        for project in projects
        if _project_belongs_to_root(
            project,
            root_job_id,
        )
    ]

    related_projects.sort(
        key=lambda project: str(
            project.get(
                "created_at",
                "",
            )
        )
    )

    messages: list[
        dict[str, Any]
    ] = []

    for project in related_projects:
        job_id = str(
            project.get(
                "job_id",
                "",
            )
        )

        job_type = str(
            project.get(
                "job_type",
                "project_generation",
            )
        )

        created_at = project.get(
            "created_at"
        )

        if job_type == "project_generation":
            prompt = str(
                project.get(
                    "prompt",
                    "",
                )
            ).strip()

            if prompt:
                messages.append(
                    {
                        "message_id": (
                            f"{job_id}-user"
                        ),
                        "role": "user",
                        "type": (
                            "project_generation"
                        ),
                        "content": prompt,
                        "job_id": job_id,
                        "status": (
                            project.get(
                                "status"
                            )
                        ),
                        "created_at": (
                            created_at
                        ),
                    }
                )

        elif job_type == "project_edit":
            instruction = str(
                project.get(
                    "edit_instruction",
                    "",
                )
            ).strip()

            if instruction:
                messages.append(
                    {
                        "message_id": (
                            f"{job_id}-user"
                        ),
                        "role": "user",
                        "type": "project_edit",
                        "content": instruction,
                        "job_id": job_id,
                        "status": (
                            project.get(
                                "status"
                            )
                        ),
                        "created_at": (
                            created_at
                        ),
                    }
                )

        elif job_type == "project_rollback":
            restored_version = (
                project.get(
                    "restored_version"
                )
            )

            messages.append(
                {
                    "message_id": (
                        f"{job_id}-user"
                    ),
                    "role": "user",
                    "type": (
                        "project_rollback"
                    ),
                    "content": (
                        "Restore project "
                        f"version "
                        f"{restored_version}."
                    ),
                    "job_id": job_id,
                    "status": (
                        project.get(
                            "status"
                        )
                    ),
                    "created_at": (
                        created_at
                    ),
                }
            )

        messages.append(
            {
                "message_id": (
                    f"{job_id}-assistant"
                ),
                "role": "assistant",
                "type": job_type,
                "content": (
                    _assistant_message(
                        project
                    )
                ),
                "job_id": job_id,
                "status": (
                    project.get(
                        "status"
                    )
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
                "file_count": len(
                    project.get(
                        "files",
                        [],
                    )
                    or []
                ),
                "download_available": (
                    project.get(
                        "download_available",
                        False,
                    )
                ),
                "created_at": (
                    project.get(
                        "updated_at"
                    )
                    or created_at
                ),
            }
        )

    return messages


@router.get(
    "/projects/{job_id}/conversation"
)
def get_project_conversation(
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

    project = _get_project_or_404(
        clean_job_id
    )

    root_job_id = (
        _resolve_root_job_id(
            project
        )
    )

    messages = _build_conversation(
        root_job_id
    )

    return {
        "requested_job_id": (
            clean_job_id
        ),
        "root_job_id": (
            root_job_id
        ),
        "message_count": len(
            messages
        ),
        "messages": messages,
    }


@router.post(
    "/projects/{job_id}/messages",
    response_model=(
        ProjectMessageResponse
    ),
    status_code=(
        status.HTTP_202_ACCEPTED
    ),
)
def send_project_message(
    job_id: str,
    request: ProjectMessageRequest,
) -> ProjectMessageResponse:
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

    parent_project = (
        _get_project_or_404(
            clean_job_id
        )
    )

    root_job_id = (
        _resolve_root_job_id(
            parent_project
        )
    )

    try:
        job = create_project_edit_job(
            parent_job_id=clean_job_id,
            instruction=request.content,
            model_id=request.model_id,
            max_debug_attempts=(
                request.max_debug_attempts
            ),
            max_test_repair_attempts=(
                request
                .max_test_repair_attempts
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

    return ProjectMessageResponse(
        job_id=str(job["job_id"]),
        parent_job_id=clean_job_id,
        root_job_id=root_job_id,
        status=str(job["status"]),
        message=str(
            job["current_message"]
        ),
    )