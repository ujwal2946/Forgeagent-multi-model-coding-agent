from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from agents.requirement_analyzer import (
    TaskProfile,
)
from models.registry import (
    ExecutionMode,
    ModelConfig,
    get_ensemble_models,
    get_model,
)


RequestedExecutionMode = Literal[
    "auto",
    "instant",
    "quick",
    "balanced",
    "full",
    "custom",
]


@dataclass(frozen=True)
class RoutingDecision:
    selected_model: ModelConfig

    participating_models: tuple[
        ModelConfig,
        ...,
    ]

    execution_mode: ExecutionMode
    score: int
    reason: str
    automatically_selected: bool


def calculate_routing_score(
    profile: TaskProfile,
) -> int:
    score = (
        profile.complexity
        + profile.reasoning_required
    )

    if profile.number_of_components >= 5:
        score += 3
    elif profile.number_of_components >= 3:
        score += 2
    elif profile.number_of_components >= 2:
        score += 1

    if profile.requires_database:
        score += 3

    if profile.requires_debugging:
        score += 2

    if len(profile.languages) > 1:
        score += 3

    real_frameworks = [
        framework
        for framework in profile.frameworks
        if (
            framework
            and framework.strip().lower()
            not in {
                "none",
                "no framework",
                "n/a",
            }
        )
    ]

    if len(real_frameworks) > 1:
        score += 2
    elif len(real_frameworks) == 1:
        score += 1

    return score


def _is_simple_profile(
    profile: TaskProfile,
    score: int,
) -> bool:
    real_frameworks = [
        framework
        for framework in profile.frameworks
        if (
            framework
            and framework.strip().lower()
            not in {
                "none",
                "no framework",
                "n/a",
            }
        )
    ]

    return (
        score <= 8
        and profile.complexity <= 3
        and profile.number_of_components <= 3
        and len(profile.languages) <= 1
        and not real_frameworks
        and not profile.requires_database
        and not profile.requires_debugging
    )


def _automatic_mode(
    profile: TaskProfile,
    score: int,
    requirement: str = "",
) -> ExecutionMode:
    requirement_lower = requirement.lower()
    is_small_cli = any(
        marker in requirement_lower
        for marker in ("command-line", "command line", "cli", "stdin", "terminal")
    )
    if is_small_cli and score <= 11:
        return "quick"

    if _is_simple_profile(
        profile,
        score,
    ):
        return "instant"

    if score <= 11:
        return "quick"

    if score <= 17:
        return "balanced"

    return "full"


def _lead_model_for_mode(
    execution_mode: ExecutionMode,
    participating_models: tuple[
        ModelConfig,
        ...,
    ],
) -> ModelConfig:
    if execution_mode in {
        "instant",
        "quick",
    }:
        return participating_models[0]

    if execution_mode == "custom":
        return participating_models[0]

    return get_model("qwen_balanced")


def _routing_reason(
    execution_mode: ExecutionMode,
    automatically_selected: bool,
    participating_models: tuple[
        ModelConfig,
        ...,
    ],
) -> str:
    selection_type = (
        "automatically selected"
        if automatically_selected
        else "selected by the user"
    )

    model_names = ", ".join(
        model.display_name
        for model in participating_models
    )

    if execution_mode == "instant":
        return (
            f"Instant mode was {selection_type}. "
            "One lightweight coding model generates "
            "the solution without ensemble review."
        )

    if execution_mode == "quick":
        return (
            f"Quick mode was {selection_type}. "
            f"Fast candidates: {model_names}."
        )

    if execution_mode == "balanced":
        return (
            f"Balanced mode was {selection_type}. "
            f"Participating model team: {model_names}. "
            "At most two models run at once."
        )

    if execution_mode == "custom":
        return (
            "Custom mode was selected by the user. "
            f"Participating model team: {model_names}. "
            "At most two selected models run at once; others wait in a later batch."
        )

    return (
        f"Full mode was {selection_type}. "
        f"Participating coding models: {model_names}. "
        "At most two models run at once to fit local resources."
    )


def route_model(
    profile: TaskProfile,
    requested_mode: (
        RequestedExecutionMode | None
    ) = "auto",
    selected_model_ids: (
        list[str] | tuple[str, ...] | None
    ) = None,
    requirement: str = "",
) -> RoutingDecision:
    score = calculate_routing_score(
        profile
    )

    normalized_mode = (
        requested_mode or "auto"
    )

    valid_modes = {
        "auto",
        "instant",
        "quick",
        "balanced",
        "full",
        "custom",
    }

    if normalized_mode not in valid_modes:
        raise ValueError(
            "Unknown execution mode: "
            f"{normalized_mode}"
        )

    automatically_selected = (
        normalized_mode == "auto"
    )

    if automatically_selected:
        execution_mode = _automatic_mode(
            profile,
            score,
            requirement,
        )
    else:
        execution_mode = normalized_mode

    participating_models = tuple(
        get_ensemble_models(
            mode=execution_mode,
            custom_model_ids=(
                selected_model_ids
            ),
        )
    )

    if not participating_models:
        raise ValueError(
            "No models were selected."
        )

    lead_model = _lead_model_for_mode(
        execution_mode,
        participating_models,
    )

    return RoutingDecision(
        selected_model=lead_model,
        participating_models=(
            participating_models
        ),
        execution_mode=execution_mode,
        score=score,
        reason=_routing_reason(
            execution_mode,
            automatically_selected,
            participating_models,
        ),
        automatically_selected=(
            automatically_selected
        ),
    )
