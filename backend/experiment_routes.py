from __future__ import annotations

from typing import Any, Literal

from fastapi import (
    APIRouter,
    HTTPException,
    Query,
    status,
)
from pydantic import BaseModel, Field

from backend.experiment_service import (
    create_experiment_job,
    get_experiment_job,
    list_experiment_jobs,
)


class ExperimentCreateRequest(
    BaseModel
):
    prompt: str = Field(
        min_length=5,
        max_length=20_000,
    )

    baseline_model: str = Field(
        default="qwen2.5-coder:3b",
        min_length=1,
        max_length=100,
    )

    proposed_mode: Literal[
        "auto",
        "quick",
        "balanced",
        "full",
    ] = "auto"

    max_debug_attempts: int = Field(
        default=2,
        ge=0,
        le=5,
    )

    max_test_repair_attempts: int = (
        Field(
            default=3,
            ge=0,
            le=5,
        )
    )


router = APIRouter(
    prefix="/api",
    tags=["research experiments"],
)


@router.post(
    "/experiments",
    status_code=(
        status.HTTP_202_ACCEPTED
    ),
)
def create_experiment(
    request: ExperimentCreateRequest,
) -> dict[str, Any]:
    try:
        experiment = (
            create_experiment_job(
                prompt=request.prompt,
                baseline_model=(
                    request.baseline_model
                ),
                proposed_mode=(
                    request.proposed_mode
                ),
                max_debug_attempts=(
                    request
                    .max_debug_attempts
                ),
                max_test_repair_attempts=(
                    request
                    .max_test_repair_attempts
                ),
            )
        )

    except ValueError as error:
        raise HTTPException(
            status_code=(
                status.HTTP_400_BAD_REQUEST
            ),
            detail=str(error),
        ) from error

    except Exception as error:
        raise HTTPException(
            status_code=(
                status
                .HTTP_500_INTERNAL_SERVER_ERROR
            ),
            detail=(
                "Could not create experiment: "
                f"{error}"
            ),
        ) from error

    return {
        "experiment_id": experiment[
            "experiment_id"
        ],
        "status": experiment["status"],
        "message": (
            "Baseline-versus-multi-model "
            "experiment created."
        ),
    }


@router.get(
    "/experiments"
)
def list_experiments(
    limit: int = Query(
        default=100,
        ge=1,
        le=500,
    ),
) -> list[dict[str, Any]]:
    return list_experiment_jobs()[
        :limit
    ]


@router.get(
    "/experiments/{experiment_id}"
)
def get_experiment(
    experiment_id: str,
) -> dict[str, Any]:
    clean_experiment_id = (
        experiment_id.strip()
    )

    if not clean_experiment_id:
        raise HTTPException(
            status_code=(
                status.HTTP_400_BAD_REQUEST
            ),
            detail=(
                "Experiment ID cannot be empty."
            ),
        )

    experiment = get_experiment_job(
        clean_experiment_id
    )

    if experiment is None:
        raise HTTPException(
            status_code=(
                status.HTTP_404_NOT_FOUND
            ),
            detail=(
                "Experiment was not found."
            ),
        )

    return experiment