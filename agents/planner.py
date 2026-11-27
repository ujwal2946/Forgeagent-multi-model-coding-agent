from __future__ import annotations

import json
import math
import time
from dataclasses import asdict, dataclass
from typing import Any

from agents.artifact_parser import validate_artifact_path
from agents.requirement_analyzer import TaskProfile, extract_json
from ollama_client import generate_response


MAX_PLAN_ATTEMPTS = 2
PLAN_TIME_BUDGET_SECONDS = 180
PLAN_OUTPUT_TOKENS = 1536

LIST_FIELDS = (
    "components",
    "implementation_steps",
    "files",
    "edge_cases",
    "test_strategy",
)


@dataclass(frozen=True)
class ImplementationPlan:
    summary: str
    components: list[str]
    implementation_steps: list[str]
    files: list[str]
    edge_cases: list[str]
    test_strategy: list[str]


def _validate_plan(
    data: Any,
) -> tuple[ImplementationPlan | None, list[str]]:
    issues: list[str] = []

    if not isinstance(data, dict):
        return None, ["The response must be one JSON object."]

    summary = data.get("summary")

    if not isinstance(summary, str) or not summary.strip():
        issues.append(
            "'summary' is required and must be a nonempty string."
        )

    values: dict[str, list[str]] = {}

    for field in LIST_FIELDS:
        raw_value = data.get(field)

        if not isinstance(raw_value, list):
            issues.append(
                f"'{field}' is required and must be an array of strings."
            )
            continue

        if any(
            not isinstance(item, str) or not item.strip()
            for item in raw_value
        ):
            issues.append(
                f"Every item in '{field}' must be a nonempty string."
            )
            continue

        cleaned = [item.strip() for item in raw_value]

        # An empty edge-case list is permitted when no relevant
        # edge cases are identified. Other lists define the plan.
        if field != "edge_cases" and not cleaned:
            issues.append(
                f"'{field}' must contain at least one item."
            )

        values[field] = cleaned

    safe_files: list[str] = []
    seen_paths: set[str] = set()

    for file_path in values.get("files", []):
        try:
            safe_path = validate_artifact_path(file_path)
        except ValueError as error:
            issues.append(f"Invalid planned file: {error}")
            continue

        identity = safe_path.casefold()

        if identity in seen_paths:
            issues.append(
                f"Duplicate planned file: {safe_path}"
            )
            continue

        seen_paths.add(identity)
        safe_files.append(safe_path)

    if issues:
        return None, issues

    return (
        ImplementationPlan(
            summary=summary.strip(),
            components=values["components"],
            implementation_steps=values["implementation_steps"],
            files=safe_files,
            edge_cases=values["edge_cases"],
            test_strategy=values["test_strategy"],
        ),
        [],
    )


def _build_prompt(
    requirement: str,
    profile: TaskProfile,
    previous_issues: list[str],
) -> str:
    correction = ""

    if previous_issues:
        correction = (
            "\nThe previous response was invalid. Correct these issues:\n"
            + "\n".join(f"- {issue}" for issue in previous_issues)
            + "\nReturn the entire corrected JSON object, "
            "not a patch or explanation.\n"
        )

    return f"""
Create a concise implementation plan for this software requirement.

Requirement:
{requirement}

Analyzed task profile:
{json.dumps(asdict(profile), separators=(",", ":"))}

Return exactly one JSON object with ALL six keys:

{{
  "summary": "Short description of the requested application",
  "components": ["Required component"],
  "implementation_steps": ["Concrete implementation step"],
  "files": ["main.py"],
  "edge_cases": ["Relevant edge case"],
  "test_strategy": ["How to verify required behavior"]
}}

Rules:
- summary must be a nonempty string.
- All other fields must be arrays of strings.
- All arrays except edge_cases must contain at least one item.
- Use concise phrases and a small number of implementation steps.
- Match the complexity of the requirement.
- For a simple script, do not introduce unnecessary classes or modules.
- Respect explicit single-file, input/output and language constraints.
- If interactive user input is requested, include the entry point.
- Use safe relative file paths with appropriate file extensions.
- Describe tests in test_strategy.
- Do not invent additional features.
- Do not generate source code.
- Do not include Markdown or explanatory text outside the JSON.
{correction}
""".strip()


def create_plan(
    requirement: str,
    profile: TaskProfile,
    model_id: str,
) -> ImplementationPlan:
    if not isinstance(requirement, str) or not requirement.strip():
        raise ValueError(
            "Cannot create a plan: requirement cannot be empty."
        )

    if not isinstance(model_id, str) or not model_id.strip():
        raise ValueError(
            "Cannot create a plan: model ID cannot be empty."
        )

    requirement = requirement.strip()
    model_id = model_id.strip()

    deadline = time.monotonic() + PLAN_TIME_BUDGET_SECONDS
    previous_issues: list[str] = []
    attempts_used = 0

    for attempt in range(1, MAX_PLAN_ATTEMPTS + 1):
        remaining_seconds = math.floor(
            deadline - time.monotonic()
        )

        if remaining_seconds < 1:
            previous_issues.append(
                "The shared planning time budget expired."
            )
            break

        attempts_used = attempt

        try:
            response = generate_response(
                prompt=_build_prompt(
                    requirement,
                    profile,
                    previous_issues,
                ),
                model_id=model_id,
                system_prompt=(
                    "You are a software planning agent. "
                    "Return a concise, complete JSON implementation plan "
                    "with summary, components, implementation_steps, "
                    "files, edge_cases, and test_strategy."
                ),
                response_format="json",
                max_tokens=PLAN_OUTPUT_TOKENS,
                context_size=8192,
                max_request_attempts=1,
                allow_truncation_retry=False,
                request_timeout_seconds=remaining_seconds,
            )
        except (RuntimeError, ValueError) as error:
            # Do not duplicate a timed-out generation request or
            # repeatedly retry a transport/configuration failure.
            raise RuntimeError(
                f"Planning request failed using {model_id} "
                f"on attempt {attempt}: {error}"
            ) from error

        try:
            data = extract_json(response)
        except (ValueError, TypeError) as error:
            previous_issues = [
                f"Return valid JSON matching the required schema: {error}"
            ]
            continue

        plan, previous_issues = _validate_plan(data)

        if plan is not None:
            return plan

    details = "\n".join(
        f"- {issue}"
        for issue in (
            previous_issues
            or ["No valid implementation plan was returned."]
        )
    )

    raise ValueError(
        f"Planning failed: model {model_id} did not return a valid "
        f"implementation plan after {attempts_used} request(s).\n"
        f"{details}"
    )