from __future__ import annotations

from typing import Literal

from pydantic import (
    BaseModel,
    Field,
    field_validator,
)


JobStatus = Literal[
    "queued",
    "running",
    "completed",
    "verification_failed",
    "execution_unsupported",
    "generation_failed",
    "interrupted",
    "failed",  # Backward-compatible value for existing persisted jobs.
]

RequestedExecutionMode = Literal[
    "auto",
    "instant",
    "quick",
    "balanced",
    "full",
    "custom",
]

ExecutionMode = Literal[
    "instant",
    "quick",
    "balanced",
    "full",
    "custom",
]

VerificationLevel = Literal[
    "automated_tests",
    "static_browser_smoke",
]


class ProjectCreateRequest(BaseModel):
    prompt: str = Field(
        min_length=5,
        max_length=20_000,
    )

    execution_mode: RequestedExecutionMode = "auto"

    selected_models: list[str] = Field(
        default_factory=list,
        max_length=4,
    )

    max_debug_attempts: int = Field(
        default=2,
        ge=0,
        le=5,
    )

    max_test_repair_attempts: int = Field(
        default=3,
        ge=0,
        le=5,
    )

    @field_validator("prompt")
    @classmethod
    def normalize_prompt(
        cls,
        value: str,
    ) -> str:
        normalized = value.strip()

        if not normalized:
            raise ValueError(
                "Prompt cannot be empty."
            )

        return normalized

    @field_validator("selected_models")
    @classmethod
    def normalize_selected_models(
        cls,
        value: list[str],
    ) -> list[str]:
        unique_models: list[str] = []

        for model_id in value:
            normalized = model_id.strip()

            if (
                normalized
                and normalized
                not in unique_models
            ):
                unique_models.append(
                    normalized
                )

        if len(unique_models) > 4:
            raise ValueError(
                "A maximum of four models "
                "can be selected."
            )

        return unique_models

    def validate_model_selection(
        self,
    ) -> None:
        if (
            self.execution_mode == "custom"
            and not self.selected_models
        ):
            raise ValueError(
                "Custom mode requires at "
                "least one selected model."
            )


class ProjectCreateResponse(BaseModel):
    job_id: str
    status: JobStatus
    message: str


class AgentEventResponse(BaseModel):
    stage: str
    message: str


class GeneratedFileResponse(BaseModel):
    path: str
    content: str
    language: str


class ModelCandidateResponse(BaseModel):
    model_id: str
    display_name: str
    provider: str
    role: str
    success: bool
    duration_seconds: float
    validation_score: int

    validation_issues: list[str] = Field(
        default_factory=list,
    )

    files: list[
        GeneratedFileResponse
    ] = Field(
        default_factory=list,
    )

    error: str | None = None
    failure_type: str | None = None
    recovery_model_id: str | None = None
    recovery_attempts: int = 0


class AvailableModelResponse(BaseModel):
    model_id: str
    display_name: str
    provider: str
    tier: str
    primary_role: str
    installed: bool
    priority: int


class ModelListResponse(BaseModel):
    models: list[
        AvailableModelResponse
    ] = Field(
        default_factory=list,
    )

    maximum_selected_models: int = 4


class ProjectStatusResponse(BaseModel):
    job_id: str
    prompt: str = ""

    status: JobStatus

    current_stage: str
    current_message: str

    created_at: str | None = None
    updated_at: str | None = None

    success: bool | None = None

    requested_execution_mode: (
        RequestedExecutionMode
    ) = "auto"

    requested_models: list[str] = Field(
        default_factory=list,
    )

    execution_mode: (
        ExecutionMode | None
    ) = None

    selected_model: str | None = None
    selected_model_name: str | None = None

    routing_reason: str | None = None
    selection_reason: str | None = None

    participating_models: list[str] = Field(
        default_factory=list,
    )

    model_candidates: list[
        ModelCandidateResponse
    ] = Field(
        default_factory=list,
    )

    project_directory: str | None = None
    preview_available: bool = False

    debugger_attempts: int = 0
    test_repair_attempts: int = 0

    implementation_steps: list[str] = Field(
        default_factory=list,
    )

    files: list[
        GeneratedFileResponse
    ] = Field(
        default_factory=list,
    )

    events: list[
        AgentEventResponse
    ] = Field(
        default_factory=list,
    )

    execution_stdout: str = ""
    execution_stderr: str = ""
    original_execution_stdout: str = ""
    original_execution_stderr: str = ""
    verification_level: VerificationLevel | None = None
    verification_message: str | None = None

    download_available: bool = False
    download_url: str | None = None

    error: str | None = None
