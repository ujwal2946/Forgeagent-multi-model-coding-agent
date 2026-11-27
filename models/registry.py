from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


ExecutionMode = Literal[
    "instant",
    "quick",
    "balanced",
    "full",
    "custom",
]


@dataclass(frozen=True)
class ModelConfig:
    model_id: str
    display_name: str
    provider: str
    tier: str
    primary_role: str
    minimum_complexity: int
    maximum_complexity: int
    priority: int


MODEL_REGISTRY: dict[
    str,
    ModelConfig,
] = {
    "qwen_fast": ModelConfig(
        model_id=(
            "qwen2.5-coder:1.5b"
        ),
        display_name=(
            "Qwen 2.5 Coder 1.5B"
        ),
        provider="Alibaba",
        tier="fast",
        primary_role=(
            "Fast coding candidate"
        ),
        minimum_complexity=1,
        maximum_complexity=3,
        priority=1,
    ),

    "qwen_balanced": ModelConfig(
        model_id=(
            "qwen2.5-coder:3b"
        ),
        display_name=(
            "Qwen 2.5 Coder 3B"
        ),
        provider="Alibaba",
        tier="balanced",
        primary_role=(
            "Lead coding candidate"
        ),
        minimum_complexity=2,
        maximum_complexity=6,
        priority=2,
    ),

    "deepseek": ModelConfig(
        model_id=(
            "deepseek-coder:1.3b"
        ),
        display_name=(
            "DeepSeek Coder 1.3B"
        ),
        provider="DeepSeek",
        tier="fast",
        primary_role=(
            "Alternative coding candidate"
        ),
        minimum_complexity=1,
        maximum_complexity=4,
        priority=3,
    ),

    "granite": ModelConfig(
        model_id=(
            "granite-code:3b-instruct"
        ),
        display_name=(
            "Granite Code 3B Instruct"
        ),
        provider="IBM",
        tier="balanced",
        primary_role=(
            "Architecture and coding "
            "candidate"
        ),
        minimum_complexity=2,
        maximum_complexity=6,
        priority=4,
    ),

    "starcoder": ModelConfig(
        model_id="starcoder2:3b",
        display_name="StarCoder2 3B",
        provider="BigCode",
        tier="specialist",
        primary_role=(
            "Multi-language coding candidate"
        ),
        minimum_complexity=2,
        maximum_complexity=6,
        priority=5,
    ),

    "llama": ModelConfig(
        model_id="llama3.2:3b",
        display_name="Llama 3.2 3B",
        provider="Meta",
        tier="reasoning",
        primary_role=(
            "Requirement and planning "
            "candidate"
        ),
        minimum_complexity=2,
        maximum_complexity=6,
        priority=6,
    ),

    "gemma": ModelConfig(
        model_id="gemma3:1b",
        display_name="Gemma 3 1B",
        provider="Google",
        tier="fast",
        primary_role=(
            "Clarification and review "
            "candidate"
        ),
        minimum_complexity=1,
        maximum_complexity=4,
        priority=7,
    ),

    "phi": ModelConfig(
        model_id="phi4-mini",
        display_name="Phi-4 Mini",
        provider="Microsoft",
        tier="reasoning",
        primary_role=(
            "Independent recovery, "
            "reasoning and review model"
        ),
        minimum_complexity=2,
        maximum_complexity=7,
        priority=8,
    ),
}


MODEL_ALIASES = {
    "fast": "qwen_fast",
    "balanced": "qwen_balanced",
    "reviewer": "phi",
    "recovery": "phi",
}


def get_model(
    name: str,
) -> ModelConfig:
    registry_name = (
        MODEL_ALIASES.get(
            name,
            name,
        )
    )

    model = MODEL_REGISTRY.get(
        registry_name
    )

    if model is None:
        raise ValueError(
            f"Unknown model name: {name}"
        )

    return model


def get_model_by_id(
    model_id: str,
) -> ModelConfig:
    normalized_id = (
        model_id.strip()
    )

    for model in (
        MODEL_REGISTRY.values()
    ):
        if (
            model.model_id
            == normalized_id
        ):
            return model

    raise ValueError(
        f"Unknown model ID: {model_id}"
    )


def list_models() -> list[
    ModelConfig
]:
    return sorted(
        MODEL_REGISTRY.values(),
        key=lambda model: (
            model.priority
        ),
    )


def select_models_by_ids(
    model_ids: (
        list[str]
        | tuple[str, ...]
    ),
    maximum_models: int = 4,
) -> list[ModelConfig]:
    unique_ids: list[str] = []

    for model_id in model_ids:
        normalized_id = (
            model_id.strip()
        )

        if (
            normalized_id
            and normalized_id
            not in unique_ids
        ):
            unique_ids.append(
                normalized_id
            )

    if not unique_ids:
        raise ValueError(
            "At least one model must "
            "be selected."
        )

    if (
        len(unique_ids)
        > maximum_models
    ):
        raise ValueError(
            "A maximum of "
            f"{maximum_models} models "
            "can run in one project."
        )

    return [
        get_model_by_id(
            model_id
        )
        for model_id in unique_ids
    ]


def get_ensemble_models(
    mode: ExecutionMode = "balanced",
    custom_model_ids: (
        list[str]
        | tuple[str, ...]
        | None
    ) = None,
) -> list[ModelConfig]:
    if mode == "instant":
        return [
            get_model(
                "qwen_fast"
            ),
        ]

    if mode == "quick":
        return [
            get_model(
                "qwen_fast"
            ),
            get_model(
                "deepseek"
            ),
        ]

    if mode == "balanced":
        return [
            get_model(
                "qwen_balanced"
            ),
            get_model(
                "deepseek"
            ),
        ]

    if mode == "full":
        return [
            get_model(
                "qwen_balanced"
            ),
            get_model(
                "deepseek"
            ),
            get_model(
                "granite"
            ),
            get_model(
                "starcoder"
            ),
        ]

    if mode == "custom":
        return select_models_by_ids(
            custom_model_ids or [],
            maximum_models=4,
        )

    raise ValueError(
        f"Unknown execution mode: {mode}"
    )


def get_reviewer_model() -> ModelConfig:
    """
    Use an independent reasoning model for candidate review
    and second-stage recovery.

    This avoids asking the same coding model family to repair
    its own malformed response.
    """
    return get_model(
        "phi"
    )


def get_debugger_model() -> ModelConfig:
    """
    Phi-4 Mini performs independent source diagnosis after
    tests expose an application defect.
    """
    return get_model(
        "phi"
    )


def get_testing_model() -> ModelConfig:
    """
    Qwen 3B remains the primary test-generation model.
    """
    return get_model(
        "qwen_balanced"
    )


def get_fast_testing_model() -> ModelConfig:
    """
    Instant mode uses the smaller Qwen model for speed.
    """
    return get_model(
        "qwen_fast"
    )
