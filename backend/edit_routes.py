from __future__ import annotations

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


router = APIRouter(
    prefix="/api",
    tags=["project editing"],
)


class ProjectEditRequest(BaseModel):
    instruction: str = Field(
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

    @field_validator("instruction")
    @classmethod
    def normalize_instruction(
        cls,
        value: str,
    ) -> str:
        normalized = value.strip()

        if not normalized:
            raise ValueError(
                "Edit instruction cannot "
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


class ProjectEditResponse(BaseModel):
    job_id: str
    parent_job_id: str
    status: str
    message: str


@router.post(
    "/projects/{job_id}/edit",
    response_model=ProjectEditResponse,
    status_code=(
        status.HTTP_202_ACCEPTED
    ),
)
def edit_project(
    job_id: str,
    request: ProjectEditRequest,
) -> ProjectEditResponse:
    try:
        job = create_project_edit_job(
            parent_job_id=job_id,
            instruction=(
                request.instruction
            ),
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

    return ProjectEditResponse(
        job_id=str(job["job_id"]),
        parent_job_id=job_id,
        status=str(job["status"]),
        message=str(
            job["current_message"]
        ),
    )