from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from typing import Any

from backend.analytics_service import (
    build_analytics_summary,
    build_project_metrics,
)


def create_csv(
    rows: list[dict[str, Any]],
) -> str:
    if not rows:
        return ""

    output = io.StringIO(
        newline=""
    )

    writer = csv.DictWriter(
        output,
        fieldnames=list(
            rows[0].keys()
        ),
        extrasaction="ignore",
    )

    writer.writeheader()
    writer.writerows(rows)

    return output.getvalue()


def project_export_rows(
    projects: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    rows: list[
        dict[str, Any]
    ] = []

    for project in projects:
        metrics = build_project_metrics(
            project
        )

        rows.append(
            {
                "job_id": project.get(
                    "job_id"
                ),
                "prompt": project.get(
                    "prompt",
                    "",
                ),
                "status": project.get(
                    "status"
                ),
                "success": project.get(
                    "success"
                ),
                "requested_execution_mode": (
                    project.get(
                        "requested_execution_mode"
                    )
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
                "participating_model_count": (
                    metrics[
                        "participating_model_count"
                    ]
                ),
                "candidate_count": metrics[
                    "candidate_count"
                ],
                "valid_candidate_count": (
                    metrics[
                        "valid_candidate_count"
                    ]
                ),
                "invalid_candidate_count": (
                    metrics[
                        "invalid_candidate_count"
                    ]
                ),
                "debugger_attempts": metrics[
                    "debugger_attempts"
                ],
                "test_repair_attempts": (
                    metrics[
                        "test_repair_attempts"
                    ]
                ),
                "duration_seconds": metrics[
                    "duration_seconds"
                ],
                "failure_category": metrics[
                    "failure_category"
                ],
                "created_at": project.get(
                    "created_at"
                ),
                "updated_at": project.get(
                    "updated_at"
                ),
                "error": project.get(
                    "error"
                ),
            }
        )

    return rows


def experiment_export_rows(
    experiments: list[
        dict[str, Any]
    ],
) -> list[dict[str, Any]]:
    rows: list[
        dict[str, Any]
    ] = []

    for experiment in experiments:
        baseline = (
            experiment.get(
                "baseline_result"
            )
            or {}
        )

        proposed = (
            experiment.get(
                "proposed_result"
            )
            or {}
        )

        comparison = (
            experiment.get(
                "comparison"
            )
            or {}
        )

        rows.append(
            {
                "experiment_id": (
                    experiment.get(
                        "experiment_id"
                    )
                ),
                "prompt": experiment.get(
                    "prompt",
                    "",
                ),
                "status": experiment.get(
                    "status"
                ),
                "comparison_completed": (
                    experiment.get(
                        "comparison_completed"
                    )
                ),
                "baseline_model_requested": (
                    experiment.get(
                        "baseline_model"
                    )
                ),
                "baseline_selected_model": (
                    baseline.get(
                        "selected_model"
                    )
                ),
                "baseline_success": (
                    baseline.get(
                        "success"
                    )
                ),
                "baseline_duration_seconds": (
                    baseline.get(
                        "measured_duration_seconds"
                    )
                ),
                "baseline_debugger_attempts": (
                    baseline.get(
                        "debugger_attempts"
                    )
                ),
                "baseline_test_repair_attempts": (
                    baseline.get(
                        "test_repair_attempts"
                    )
                ),
                "proposed_mode_requested": (
                    experiment.get(
                        "proposed_mode"
                    )
                ),
                "proposed_execution_mode": (
                    proposed.get(
                        "execution_mode"
                    )
                ),
                "proposed_selected_model": (
                    proposed.get(
                        "selected_model"
                    )
                ),
                "proposed_success": (
                    proposed.get(
                        "success"
                    )
                ),
                "proposed_model_count": len(
                    proposed.get(
                        "participating_models",
                        [],
                    )
                    or []
                ),
                "proposed_duration_seconds": (
                    proposed.get(
                        "measured_duration_seconds"
                    )
                ),
                "proposed_debugger_attempts": (
                    proposed.get(
                        "debugger_attempts"
                    )
                ),
                "proposed_test_repair_attempts": (
                    proposed.get(
                        "test_repair_attempts"
                    )
                ),
                "winner": comparison.get(
                    "winner"
                ),
                "seconds_saved_by_proposed": (
                    comparison.get(
                        "seconds_saved_by_proposed"
                    )
                ),
                "proposed_duration_change_percent": (
                    comparison.get(
                        "proposed_duration_change_percent"
                    )
                ),
                "repairs_saved_by_proposed": (
                    comparison.get(
                        "repairs_saved_by_proposed"
                    )
                ),
                "conclusion": comparison.get(
                    "conclusion"
                ),
                "created_at": experiment.get(
                    "created_at"
                ),
                "updated_at": experiment.get(
                    "updated_at"
                ),
                "error": experiment.get(
                    "error"
                ),
            }
        )

    return rows


def model_export_rows(
    projects: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    summary = build_analytics_summary(
        projects
    )

    return [
        dict(model)
        for model in summary.get(
            "model_performance",
            [],
        )
    ]


def research_export_payload(
    projects: list[dict[str, Any]],
    experiments: list[
        dict[str, Any]
    ],
) -> dict[str, Any]:
    return {
        "exported_at": (
            datetime.now(
                timezone.utc
            ).isoformat()
        ),
        "data_notes": [
            (
                "All metrics were calculated from "
                "stored local execution records."
            ),
            (
                "Historical candidates containing "
                "blocking syntax issues are counted "
                "as invalid even if their old raw "
                "success flag was true."
            ),
            (
                "Individual experiment results do "
                "not establish statistical "
                "significance."
            ),
        ],
        "analytics": (
            build_analytics_summary(
                projects
            )
        ),
        "projects": (
            project_export_rows(
                projects
            )
        ),
        "experiments": (
            experiment_export_rows(
                experiments
            )
        ),
    }