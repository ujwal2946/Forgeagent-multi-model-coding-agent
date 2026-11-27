from __future__ import annotations

import threading
import time
import uuid
from copy import deepcopy
from typing import Any

from backend.analytics_service import (
    build_project_metrics,
)
from backend.experiment_repository import (
    get_experiment,
    list_experiments,
    save_experiment,
)
from backend.project_service import (
    create_project_job,
    get_available_models,
    get_project_job,
)


VALID_PROPOSED_MODES = {
    "auto",
    "quick",
    "balanced",
    "full",
}

DEFAULT_TIMEOUT_SECONDS = 3600

_experiments: dict[
    str,
    dict[str, Any],
] = {}

_experiments_lock = threading.Lock()

# One complete comparison runs at a time.
# Each child project already uses the project
# generation lock internally.
_experiment_execution_lock = (
    threading.Lock()
)


def _persist_experiment(
    experiment: dict[str, Any],
) -> None:
    try:
        save_experiment(
            experiment
        )

    except Exception as error:
        print(
            "[experiment_history_warning] "
            "Could not save experiment: "
            f"{error}",
            flush=True,
        )


def _update_experiment(
    experiment_id: str,
    **updates: Any,
) -> None:
    snapshot: (
        dict[str, Any] | None
    ) = None

    with _experiments_lock:
        experiment = (
            _experiments.get(
                experiment_id
            )
        )

        if experiment is None:
            return

        experiment.update(
            updates
        )

        snapshot = deepcopy(
            experiment
        )

    if snapshot is not None:
        _persist_experiment(
            snapshot
        )


def _set_stage(
    experiment_id: str,
    stage: str,
    message: str,
) -> None:
    snapshot: (
        dict[str, Any] | None
    ) = None

    with _experiments_lock:
        experiment = (
            _experiments.get(
                experiment_id
            )
        )

        if experiment is None:
            return

        experiment[
            "current_stage"
        ] = stage

        experiment[
            "current_message"
        ] = message

        experiment.setdefault(
            "events",
            [],
        ).append(
            {
                "stage": stage,
                "message": message,
            }
        )

        snapshot = deepcopy(
            experiment
        )

    if snapshot is not None:
        _persist_experiment(
            snapshot
        )


def _restore_experiments() -> None:
    try:
        stored_experiments = (
            list_experiments(
                limit=500
            )
        )

    except Exception as error:
        print(
            "[experiment_history_warning] "
            "Could not restore experiments: "
            f"{error}",
            flush=True,
        )
        return

    for experiment in stored_experiments:
        experiment_id = str(
            experiment.get(
                "experiment_id",
                "",
            )
        )

        if not experiment_id:
            continue

        if experiment.get(
            "status"
        ) in {
            "queued",
            "running",
        }:
            experiment["status"] = "failed"
            experiment[
                "comparison_completed"
            ] = False
            experiment[
                "current_stage"
            ] = "interrupted"
            experiment[
                "current_message"
            ] = (
                "The backend restarted before "
                "the experiment completed."
            )
            experiment["error"] = (
                "Experiment interrupted by "
                "backend restart."
            )

            _persist_experiment(
                experiment
            )

        _experiments[
            experiment_id
        ] = experiment


def _installed_model_ids() -> set[str]:
    model_data = (
        get_available_models()
    )

    installed: set[str] = set()

    for model in model_data.get(
        "models",
        [],
    ):
        if model.get(
            "installed"
        ) is True:
            model_id = str(
                model.get(
                    "model_id",
                    "",
                )
            ).strip()

            if model_id:
                installed.add(
                    model_id
                )

    return installed


def create_experiment_job(
    prompt: str,
    baseline_model: str = (
        "qwen2.5-coder:3b"
    ),
    proposed_mode: str = "auto",
    max_debug_attempts: int = 2,
    max_test_repair_attempts: int = 3,
) -> dict[str, Any]:
    clean_prompt = prompt.strip()
    clean_model = baseline_model.strip()
    clean_mode = (
        proposed_mode.strip().lower()
    )

    if len(clean_prompt) < 5:
        raise ValueError(
            "Experiment prompt must contain "
            "at least five characters."
        )

    if not clean_model:
        raise ValueError(
            "Baseline model cannot be empty."
        )

    if (
        clean_mode
        not in VALID_PROPOSED_MODES
    ):
        raise ValueError(
            "Proposed mode must be auto, quick, "
            "balanced or full."
        )

    if not (
        0 <= max_debug_attempts <= 5
    ):
        raise ValueError(
            "Maximum debugger attempts must "
            "be between zero and five."
        )

    if not (
        0
        <= max_test_repair_attempts
        <= 5
    ):
        raise ValueError(
            "Maximum test repair attempts must "
            "be between zero and five."
        )

    installed_models = (
        _installed_model_ids()
    )

    if (
        clean_model
        not in installed_models
    ):
        raise ValueError(
            "The selected baseline model is "
            f"not installed: {clean_model}"
        )

    experiment_id = (
        uuid.uuid4().hex
    )

    experiment: dict[str, Any] = {
        "experiment_id": (
            experiment_id
        ),
        "prompt": clean_prompt,
        "status": "queued",
        "comparison_completed": False,
        "current_stage": "queued",
        "current_message": (
            "Experiment is waiting to start."
        ),
        "baseline_model": clean_model,
        "proposed_mode": clean_mode,
        "max_debug_attempts": (
            max_debug_attempts
        ),
        "max_test_repair_attempts": (
            max_test_repair_attempts
        ),
        "baseline_job_id": None,
        "proposed_job_id": None,
        "baseline_result": None,
        "proposed_result": None,
        "comparison": None,
        "events": [],
        "error": None,
    }

    with _experiments_lock:
        _experiments[
            experiment_id
        ] = experiment

    _persist_experiment(
        deepcopy(experiment)
    )

    worker = threading.Thread(
        target=_run_experiment,
        args=(
            experiment_id,
            clean_prompt,
            clean_model,
            clean_mode,
            max_debug_attempts,
            max_test_repair_attempts,
        ),
        daemon=True,
        name=(
            "experiment-"
            f"{experiment_id[:8]}"
        ),
    )

    worker.start()

    return deepcopy(
        experiment
    )


def get_experiment_job(
    experiment_id: str,
) -> dict[str, Any] | None:
    with _experiments_lock:
        experiment = (
            _experiments.get(
                experiment_id
            )
        )

        if experiment is not None:
            return deepcopy(
                experiment
            )

    stored = get_experiment(
        experiment_id
    )

    if stored is None:
        return None

    with _experiments_lock:
        _experiments[
            experiment_id
        ] = stored

    return deepcopy(
        stored
    )


def list_experiment_jobs() -> list[
    dict[str, Any]
]:
    try:
        return list_experiments(
            limit=500
        )

    except Exception:
        with _experiments_lock:
            experiments = [
                deepcopy(experiment)
                for experiment
                in _experiments.values()
            ]

        experiments.reverse()
        return experiments


def _wait_for_project(
    job_id: str,
    timeout_seconds: int = (
        DEFAULT_TIMEOUT_SECONDS
    ),
) -> tuple[
    dict[str, Any],
    float,
]:
    started_at = time.perf_counter()

    while True:
        project = get_project_job(
            job_id
        )

        if project is None:
            raise RuntimeError(
                "Child project job disappeared: "
                f"{job_id}"
            )

        if project.get(
            "status"
        ) in {
            "completed",
            "failed",
        }:
            elapsed = (
                time.perf_counter()
                - started_at
            )

            return (
                project,
                round(elapsed, 2),
            )

        elapsed = (
            time.perf_counter()
            - started_at
        )

        if elapsed > timeout_seconds:
            raise TimeoutError(
                "Project run exceeded the "
                f"{timeout_seconds}-second "
                "experiment timeout."
            )

        time.sleep(0.5)


def _project_result(
    project: dict[str, Any],
    measured_duration: float,
) -> dict[str, Any]:
    metrics = build_project_metrics(
        project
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
        "selected_model": project.get(
            "selected_model"
        ),
        "selected_model_name": (
            project.get(
                "selected_model_name"
            )
        ),
        "execution_mode": project.get(
            "execution_mode"
        ),
        "participating_models": (
            project.get(
                "participating_models",
                [],
            )
            or []
        ),
        "candidate_count": metrics[
            "candidate_count"
        ],
        "successful_candidate_count": (
            metrics[
                "successful_candidate_count"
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
        "measured_duration_seconds": (
            measured_duration
        ),
        "stored_duration_seconds": (
            metrics[
                "duration_seconds"
            ]
        ),
        "execution_stdout": (
            project.get(
                "execution_stdout",
                "",
            )
        ),
        "execution_stderr": (
            project.get(
                "execution_stderr",
                "",
            )
        ),
        "error": project.get(
            "error"
        ),
        "download_url": project.get(
            "download_url"
        ),
    }


def _build_comparison(
    baseline: dict[str, Any],
    proposed: dict[str, Any],
) -> dict[str, Any]:
    baseline_success = (
        baseline.get(
            "success"
        )
        is True
    )

    proposed_success = (
        proposed.get(
            "success"
        )
        is True
    )

    baseline_duration = float(
        baseline.get(
            "measured_duration_seconds",
            0,
        )
        or 0
    )

    proposed_duration = float(
        proposed.get(
            "measured_duration_seconds",
            0,
        )
        or 0
    )

    duration_difference = round(
        baseline_duration
        - proposed_duration,
        2,
    )

    duration_change_percent = (
        round(
            (
                (
                    proposed_duration
                    - baseline_duration
                )
                / baseline_duration
            )
            * 100,
            2,
        )
        if baseline_duration > 0
        else 0.0
    )

    baseline_repairs = (
        int(
            baseline.get(
                "debugger_attempts",
                0,
            )
            or 0
        )
        + int(
            baseline.get(
                "test_repair_attempts",
                0,
            )
            or 0
        )
    )

    proposed_repairs = (
        int(
            proposed.get(
                "debugger_attempts",
                0,
            )
            or 0
        )
        + int(
            proposed.get(
                "test_repair_attempts",
                0,
            )
            or 0
        )
    )

    if (
        proposed_success
        and not baseline_success
    ):
        winner = "proposed"

        conclusion = (
            "The proposed multi-model system "
            "completed the task successfully while "
            "the single-model baseline did not."
        )

    elif (
        baseline_success
        and not proposed_success
    ):
        winner = "baseline"

        conclusion = (
            "The single-model baseline completed "
            "the task successfully while the "
            "proposed multi-model run did not."
        )

    elif (
        baseline_success
        and proposed_success
    ):
        if (
            proposed_repairs
            < baseline_repairs
        ):
            winner = "proposed"

            conclusion = (
                "Both runs succeeded, but the "
                "proposed system required fewer "
                "repair attempts."
            )

        elif (
            baseline_repairs
            < proposed_repairs
        ):
            winner = "baseline"

            conclusion = (
                "Both runs succeeded, but the "
                "baseline required fewer repair "
                "attempts."
            )

        elif (
            proposed_duration
            < baseline_duration
        ):
            winner = "proposed"

            conclusion = (
                "Both runs succeeded with the "
                "same repair count. The proposed "
                "run completed faster."
            )

        elif (
            baseline_duration
            < proposed_duration
        ):
            winner = "baseline"

            conclusion = (
                "Both runs succeeded with the "
                "same repair count. The baseline "
                "completed faster."
            )

        else:
            winner = "tie"

            conclusion = (
                "Both runs produced equivalent "
                "recorded outcomes."
            )

    else:
        winner = "neither"

        conclusion = (
            "Neither run completed successfully. "
            "The recorded errors should be "
            "examined before drawing conclusions."
        )

    return {
        "winner": winner,
        "baseline_success": (
            baseline_success
        ),
        "proposed_success": (
            proposed_success
        ),
        "success_difference": (
            int(proposed_success)
            - int(baseline_success)
        ),
        "baseline_duration_seconds": (
            baseline_duration
        ),
        "proposed_duration_seconds": (
            proposed_duration
        ),
        "seconds_saved_by_proposed": (
            duration_difference
        ),
        "proposed_duration_change_percent": (
            duration_change_percent
        ),
        "baseline_total_repairs": (
            baseline_repairs
        ),
        "proposed_total_repairs": (
            proposed_repairs
        ),
        "repairs_saved_by_proposed": (
            baseline_repairs
            - proposed_repairs
        ),
        "baseline_model_count": len(
            baseline.get(
                "participating_models",
                [],
            )
            or []
        ),
        "proposed_model_count": len(
            proposed.get(
                "participating_models",
                [],
            )
            or []
        ),
        "conclusion": conclusion,
        "research_note": (
            "This is one observed run, not a "
            "statistically significant result. "
            "Repeat the experiment across multiple "
            "tasks before making general claims."
        ),
    }


def _run_experiment(
    experiment_id: str,
    prompt: str,
    baseline_model: str,
    proposed_mode: str,
    max_debug_attempts: int,
    max_test_repair_attempts: int,
) -> None:
    try:
        _update_experiment(
            experiment_id,
            status="running",
            comparison_completed=False,
            error=None,
        )

        with _experiment_execution_lock:
            _set_stage(
                experiment_id,
                "baseline_starting",
                (
                    "Starting the controlled "
                    "single-model baseline."
                ),
            )

            baseline_job = (
                create_project_job(
                    prompt=prompt,
                    max_debug_attempts=(
                        max_debug_attempts
                    ),
                    max_test_repair_attempts=(
                        max_test_repair_attempts
                    ),
                    execution_mode="custom",
                    selected_models=[
                        baseline_model
                    ],
                )
            )

            baseline_job_id = str(
                baseline_job["job_id"]
            )

            _update_experiment(
                experiment_id,
                baseline_job_id=(
                    baseline_job_id
                ),
            )

            _set_stage(
                experiment_id,
                "baseline_running",
                (
                    "The single-model baseline "
                    f"is running with "
                    f"{baseline_model}."
                ),
            )

            (
                baseline_project,
                baseline_duration,
            ) = _wait_for_project(
                baseline_job_id
            )

            baseline_result = (
                _project_result(
                    baseline_project,
                    baseline_duration,
                )
            )

            _update_experiment(
                experiment_id,
                baseline_result=(
                    baseline_result
                ),
            )

            _set_stage(
                experiment_id,
                "baseline_completed",
                (
                    "Baseline run finished. "
                    "Starting the proposed "
                    "multi-model system."
                ),
            )

            proposed_job = (
                create_project_job(
                    prompt=prompt,
                    max_debug_attempts=(
                        max_debug_attempts
                    ),
                    max_test_repair_attempts=(
                        max_test_repair_attempts
                    ),
                    execution_mode=(
                        proposed_mode
                    ),
                    selected_models=[],
                )
            )

            proposed_job_id = str(
                proposed_job["job_id"]
            )

            _update_experiment(
                experiment_id,
                proposed_job_id=(
                    proposed_job_id
                ),
            )

            _set_stage(
                experiment_id,
                "proposed_running",
                (
                    "The intelligently routed "
                    "multi-model run is active."
                ),
            )

            (
                proposed_project,
                proposed_duration,
            ) = _wait_for_project(
                proposed_job_id
            )

            proposed_result = (
                _project_result(
                    proposed_project,
                    proposed_duration,
                )
            )

            comparison = (
                _build_comparison(
                    baseline_result,
                    proposed_result,
                )
            )

            _update_experiment(
                experiment_id,
                status="completed",
                comparison_completed=True,
                current_stage="completed",
                current_message=(
                    "Baseline and proposed runs "
                    "were compared successfully."
                ),
                proposed_result=(
                    proposed_result
                ),
                comparison=comparison,
                error=None,
            )

            _set_stage(
                experiment_id,
                "comparison_completed",
                comparison[
                    "conclusion"
                ],
            )

    except Exception as error:
        error_message = str(error)

        _set_stage(
            experiment_id,
            "experiment_failed",
            error_message,
        )

        _update_experiment(
            experiment_id,
            status="failed",
            comparison_completed=False,
            current_stage=(
                "experiment_failed"
            ),
            current_message=(
                "Experiment execution failed."
            ),
            error=error_message,
        )


_restore_experiments()