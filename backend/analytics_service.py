from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any


BLOCKING_CANDIDATE_ISSUES = (
    "Candidate returned no application files.",
    "Duplicate file path:",
    "Empty file:",
    "Python syntax error in",
    "Candidate contains a test file:",
)


def candidate_is_valid(
    candidate: dict[str, Any],
) -> bool:
    if candidate.get("success") is not True:
        return False

    issues = (
        candidate.get(
            "validation_issues",
            [],
        )
        or []
    )

    for issue in issues:
        normalized = str(
            issue
        ).strip()

        if normalized.startswith(
            BLOCKING_CANDIDATE_ISSUES
        ):
            return False

    error = candidate.get(
        "error"
    )

    if (
        error
        and "deterministic validation"
        in str(error).lower()
    ):
        return False

    return True


def _percentage(
    numerator: int,
    denominator: int,
) -> float:
    if denominator <= 0:
        return 0.0

    return round(
        numerator
        / denominator
        * 100,
        2,
    )


def _parse_datetime(
    value: Any,
) -> datetime | None:
    if not value:
        return None

    try:
        return datetime.fromisoformat(
            str(value).replace(
                "Z",
                "+00:00",
            )
        )
    except ValueError:
        return None


def _duration_seconds(
    project: dict[str, Any],
) -> float | None:
    created = _parse_datetime(
        project.get("created_at")
    )

    updated = _parse_datetime(
        project.get("updated_at")
    )

    if (
        created is None
        or updated is None
    ):
        return None

    duration = (
        updated - created
    ).total_seconds()

    if duration < 0:
        return None

    return round(duration, 2)


def _failure_category(
    project: dict[str, Any],
) -> str:
    combined = (
        f"{project.get('current_stage', '')} "
        f"{project.get('error', '')}"
    ).lower()

    categories = (
        (
            "docker_execution",
            ("docker",),
        ),
        (
            "test_repair",
            (
                "test_repair",
                "invalid test",
            ),
        ),
        (
            "test_generation",
            (
                "test_generation",
                "testing agent",
            ),
        ),
        (
            "tests_failed",
            (
                "tests_failed",
                "test failed",
            ),
        ),
        (
            "syntax_validation",
            (
                "syntax",
                "static_validation",
            ),
        ),
        (
            "timeout",
            (
                "timeout",
                "too long",
            ),
        ),
        (
            "model_error",
            (
                "ollama",
                "model",
            ),
        ),
        (
            "missing_resource",
            ("not found",),
        ),
    )

    for category, markers in categories:
        if any(
            marker in combined
            for marker in markers
        ):
            return category

    return "other"


def _new_model_record(
    model_id: str,
    display_name: str,
) -> dict[str, Any]:
    return {
        "model_id": model_id,
        "display_name": display_name,
        "selected_projects": 0,
        "successful_projects": 0,
        "failed_projects": 0,
        "debugger_attempts": 0,
        "test_repair_attempts": 0,
        "candidate_runs": 0,
        "valid_candidates": 0,
        "invalid_candidates": 0,
        "candidate_duration_total": 0.0,
        "candidate_validation_total": 0,
    }


def _model_statistics(
    projects: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    statistics: dict[
        str,
        dict[str, Any],
    ] = {}

    for project in projects:
        selected_model = str(
            project.get(
                "selected_model",
                "",
            )
            or ""
        ).strip()

        if selected_model:
            record = statistics.setdefault(
                selected_model,
                _new_model_record(
                    selected_model,
                    str(
                        project.get(
                            "selected_model_name"
                        )
                        or selected_model
                    ),
                ),
            )

            record[
                "selected_projects"
            ] += 1

            if project.get(
                "success"
            ) is True:
                record[
                    "successful_projects"
                ] += 1

            elif project.get(
                "success"
            ) is False:
                record[
                    "failed_projects"
                ] += 1

            record[
                "debugger_attempts"
            ] += int(
                project.get(
                    "debugger_attempts",
                    0,
                )
                or 0
            )

            record[
                "test_repair_attempts"
            ] += int(
                project.get(
                    "test_repair_attempts",
                    0,
                )
                or 0
            )

        candidates = (
            project.get(
                "model_candidates",
                [],
            )
            or []
        )

        for candidate in candidates:
            if not isinstance(
                candidate,
                dict,
            ):
                continue

            model_id = str(
                candidate.get(
                    "model_id",
                    "",
                )
            ).strip()

            if not model_id:
                continue

            record = statistics.setdefault(
                model_id,
                _new_model_record(
                    model_id,
                    str(
                        candidate.get(
                            "display_name"
                        )
                        or model_id
                    ),
                ),
            )

            record["candidate_runs"] += 1

            if candidate_is_valid(
                candidate
            ):
                record[
                    "valid_candidates"
                ] += 1
            else:
                record[
                    "invalid_candidates"
                ] += 1

            record[
                "candidate_duration_total"
            ] += float(
                candidate.get(
                    "duration_seconds",
                    0,
                )
                or 0
            )

            record[
                "candidate_validation_total"
            ] += int(
                candidate.get(
                    "validation_score",
                    0,
                )
                or 0
            )

    results: list[
        dict[str, Any]
    ] = []

    for record in statistics.values():
        selected_count = int(
            record[
                "selected_projects"
            ]
        )

        candidate_count = int(
            record[
                "candidate_runs"
            ]
        )

        results.append(
            {
                "model_id": record[
                    "model_id"
                ],
                "display_name": record[
                    "display_name"
                ],
                "selected_projects": (
                    selected_count
                ),
                "successful_projects": (
                    record[
                        "successful_projects"
                    ]
                ),
                "failed_projects": record[
                    "failed_projects"
                ],
                "selected_success_rate": (
                    _percentage(
                        record[
                            "successful_projects"
                        ],
                        selected_count,
                    )
                ),
                "average_debugger_attempts": (
                    round(
                        record[
                            "debugger_attempts"
                        ]
                        / selected_count,
                        2,
                    )
                    if selected_count
                    else 0.0
                ),
                "average_test_repair_attempts": (
                    round(
                        record[
                            "test_repair_attempts"
                        ]
                        / selected_count,
                        2,
                    )
                    if selected_count
                    else 0.0
                ),
                "candidate_runs": (
                    candidate_count
                ),
                "valid_candidates": (
                    record[
                        "valid_candidates"
                    ]
                ),
                "invalid_candidates": (
                    record[
                        "invalid_candidates"
                    ]
                ),
                "candidate_validity_rate": (
                    _percentage(
                        record[
                            "valid_candidates"
                        ],
                        candidate_count,
                    )
                ),
                "average_candidate_duration_seconds": (
                    round(
                        record[
                            "candidate_duration_total"
                        ]
                        / candidate_count,
                        2,
                    )
                    if candidate_count
                    else 0.0
                ),
                "average_validation_score": (
                    round(
                        record[
                            "candidate_validation_total"
                        ]
                        / candidate_count,
                        2,
                    )
                    if candidate_count
                    else 0.0
                ),
            }
        )

    return sorted(
        results,
        key=lambda item: (
            -int(
                item[
                    "selected_projects"
                ]
            ),
            -int(
                item[
                    "candidate_runs"
                ]
            ),
            str(item["model_id"]),
        ),
    )


def build_project_metrics(
    project: dict[str, Any],
) -> dict[str, Any]:
    debugger_attempts = int(
        project.get(
            "debugger_attempts",
            0,
        )
        or 0
    )

    test_repair_attempts = int(
        project.get(
            "test_repair_attempts",
            0,
        )
        or 0
    )

    correction_attempted = (
        debugger_attempts > 0
        or test_repair_attempts > 0
    )

    candidates = [
        candidate
        for candidate in (
            project.get(
                "model_candidates",
                [],
            )
            or []
        )
        if isinstance(
            candidate,
            dict,
        )
    ]

    valid_candidates = sum(
        1
        for candidate in candidates
        if candidate_is_valid(
            candidate
        )
    )

    return {
        "job_id": project.get(
            "job_id"
        ),
        "status": project.get(
            "status"
        ),
        "success": project.get(
            "success"
        ),
        "execution_mode": project.get(
            "execution_mode"
        ),
        "selected_model": project.get(
            "selected_model"
        ),
        "selected_model_name": (
            project.get(
                "selected_model_name"
            )
        ),
        "participating_model_count": len(
            project.get(
                "participating_models",
                [],
            )
            or []
        ),
        "candidate_count": len(
            candidates
        ),
        "valid_candidate_count": (
            valid_candidates
        ),
        "invalid_candidate_count": (
            len(candidates)
            - valid_candidates
        ),
        "debugger_attempts": (
            debugger_attempts
        ),
        "test_repair_attempts": (
            test_repair_attempts
        ),
        "correction_attempted": (
            correction_attempted
        ),
        "correction_successful": (
            correction_attempted
            and project.get(
                "success"
            ) is True
        ),
        "duration_seconds": (
            _duration_seconds(
                project
            )
        ),
        "failure_category": (
            _failure_category(
                project
            )
            if project.get(
                "success"
            ) is False
            else None
        ),
    }


def build_analytics_summary(
    projects: list[dict[str, Any]],
) -> dict[str, Any]:
    total_projects = len(
        projects
    )

    successful_projects = sum(
        1
        for project in projects
        if project.get(
            "success"
        ) is True
    )

    failed_projects = sum(
        1
        for project in projects
        if project.get(
            "success"
        ) is False
    )

    terminal_projects = (
        successful_projects
        + failed_projects
    )

    automated_test_projects = [
        project
        for project in projects
        if project.get("verification_level") == "automated_tests"
    ]
    automated_test_passes = sum(
        1
        for project in automated_test_projects
        if project.get("success") is True
    )

    correction_projects = [
        project
        for project in projects
        if (
            int(
                project.get(
                    "debugger_attempts",
                    0,
                )
                or 0
            )
            > 0
            or int(
                project.get(
                    "test_repair_attempts",
                    0,
                )
                or 0
            )
            > 0
        )
    ]

    corrected_successfully = sum(
        1
        for project in correction_projects
        if project.get(
            "success"
        ) is True
    )

    durations: list[float] = []

    for project in projects:
        duration = _duration_seconds(
            project
        )

        if duration is not None:
            durations.append(
                duration
            )

    status_counts = Counter(
        str(
            project.get(
                "status",
                "unknown",
            )
        )
        for project in projects
    )

    execution_modes = Counter(
        str(
            project.get(
                "execution_mode"
            )
            or project.get(
                "requested_execution_mode"
            )
            or "unknown"
        )
        for project in projects
    )

    failure_types = Counter(
        _failure_category(
            project
        )
        for project in projects
        if project.get(
            "success"
        ) is False
    )

    return {
        "generated_at": (
            datetime.now(
                timezone.utc
            ).isoformat()
        ),
        "total_projects": (
            total_projects
        ),
        "terminal_projects": (
            terminal_projects
        ),
        "successful_projects": (
            successful_projects
        ),
        "failed_projects": (
            failed_projects
        ),
        "success_rate_percent": (
            _percentage(
                successful_projects,
                terminal_projects,
            )
        ),
        "verified_test_pass_rate_percent": (
            _percentage(
                automated_test_passes,
                len(automated_test_projects),
            )
        ),
        "status_counts": dict(
            status_counts
        ),
        "average_duration_seconds": (
            round(
                sum(durations)
                / len(durations),
                2,
            )
            if durations
            else 0.0
        ),
        "total_debugger_attempts": sum(
            int(
                project.get(
                    "debugger_attempts",
                    0,
                )
                or 0
            )
            for project in projects
        ),
        "total_test_repair_attempts": sum(
            int(
                project.get(
                    "test_repair_attempts",
                    0,
                )
                or 0
            )
            for project in projects
        ),
        "projects_requiring_correction": (
            len(
                correction_projects
            )
        ),
        "successful_corrections": (
            corrected_successfully
        ),
        "self_correction_success_rate_percent": (
            _percentage(
                corrected_successfully,
                len(
                    correction_projects
                ),
            )
        ),
        "execution_mode_usage": dict(
            execution_modes
        ),
        "failure_types": dict(
            failure_types
        ),
        "model_performance": (
            _model_statistics(
                projects
            )
        ),
        "metric_notes": {
            "candidate_validity": (
                "A candidate is valid only when "
                "generation succeeded and it has "
                "no blocking syntax or structural "
                "validation issues."
            ),
            "success_rate": (
                "Successful pipelines divided by all "
                "terminal pipelines; verification depth "
                "may differ by runtime."
            ),
            "verified_test_pass_rate": (
                "Successful jobs marked automated_tests "
                "divided by jobs where automated_tests "
                "ran. Static browser smoke results are excluded."
            ),
            "self_correction_success_rate": (
                "Successful corrected jobs divided "
                "by all jobs requiring correction."
            ),
        },
    }