from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from agents.coder import save_artifact
from agents.debugger import DebuggerAgent
from agents.ensemble import CandidateResult, create_ensemble_code
from agents.planner import ImplementationPlan, create_plan
from agents.requirement_analyzer import TaskProfile, analyze_requirement
from agents.test_repairer import TestRepairAgent
from agents.tester import generate_tests, read_project_files, save_tests
from execution.executor import DockerExecutor, ExecutionResult
from execution.project_runtime import (
    detect_project_runtime,
)
from execution.web_executor import WebSmokeExecutor, WebSmokeResult
from models.registry import (
    get_debugger_model,
    get_fast_testing_model,
    get_testing_model,
)
from models.router import RequestedExecutionMode, route_model
from ollama_client import validate_installed_models
from validation.static_validator import validate_project


ProgressCallback = Callable[
    [str, str, dict[str, object]],
    None,
]

VALID_REQUESTED_MODES = {
    "auto",
    "instant",
    "quick",
    "balanced",
    "full",
    "custom",
}

MAXIMUM_SELECTED_MODELS = 4


@dataclass
class PipelineEvent:
    stage: str
    message: str


@dataclass
class ModelCandidateSummary:
    model_id: str
    display_name: str
    provider: str
    role: str
    success: bool
    duration_seconds: float
    validation_score: int
    validation_issues: list[str] = field(default_factory=list)
    error: str | None = None
    failure_type: str | None = None
    recovery_model_id: str | None = None
    recovery_attempts: int = 0


@dataclass
class PipelineResult:
    success: bool
    status: str
    execution_mode: str | None = None
    project_directory: str | None = None
    selected_model: str | None = None
    selected_model_name: str | None = None
    routing_reason: str | None = None
    selection_reason: str | None = None
    participating_models: list[str] = field(default_factory=list)
    model_candidates: list[ModelCandidateSummary] = field(
        default_factory=list
    )
    implementation_steps: list[str] = field(default_factory=list)
    generated_files: list[str] = field(default_factory=list)
    test_files: list[str] = field(default_factory=list)
    test_cases: list[str] = field(default_factory=list)
    debugger_attempts: int = 0
    test_repair_attempts: int = 0
    execution_stdout: str = ""
    execution_stderr: str = ""
    original_execution_stdout: str = ""
    original_execution_stderr: str = ""
    verification_level: str | None = None
    verification_message: str | None = None
    error: str | None = None
    events: list[PipelineEvent] = field(default_factory=list)


def normalize_selected_model_ids(
    model_ids: list[str] | tuple[str, ...] | None,
) -> list[str]:
    result: list[str] = []

    for model_id in model_ids or []:
        normalized = str(model_id).strip()

        if normalized and normalized not in result:
            result.append(normalized)

    if len(result) > MAXIMUM_SELECTED_MODELS:
        raise ValueError(
            "A maximum of four models can participate in one job."
        )

    return result


def _project_fingerprint(directory: Path) -> str:
    """
    Detect actual source/test changes, excluding runtime cache files.
    Does not execute generated code.
    """
    digest = hashlib.sha256()

    for path in sorted(directory.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue

        if path.is_symlink() or not path.is_file():
            continue

        digest.update(
            path.relative_to(directory).as_posix().encode("utf-8")
        )
        digest.update(path.read_bytes())

    return digest.hexdigest()


class CodingAgentOrchestrator:
    def __init__(
        self,
        max_debug_attempts: int = 2,
        max_test_repair_attempts: int = 3,
        progress_callback: ProgressCallback | None = None,
        requested_execution_mode: RequestedExecutionMode = "auto",
        selected_model_ids: list[str] | tuple[str, ...] | None = None,
    ) -> None:
        if max_debug_attempts < 0:
            raise ValueError("max_debug_attempts cannot be negative.")

        if max_test_repair_attempts < 0:
            raise ValueError(
                "max_test_repair_attempts cannot be negative."
            )

        if requested_execution_mode not in VALID_REQUESTED_MODES:
            raise ValueError(
                f"Unknown execution mode: {requested_execution_mode}"
            )

        models = normalize_selected_model_ids(selected_model_ids)

        if requested_execution_mode == "custom" and not models:
            raise ValueError(
                "Custom mode requires at least one selected model."
            )

        self.max_debug_attempts = max_debug_attempts
        self.max_test_repair_attempts = max_test_repair_attempts
        self.progress_callback = progress_callback
        self.requested_execution_mode = requested_execution_mode
        self.selected_model_ids = models
        self.events: list[PipelineEvent] = []

    def _emit(
        self,
        stage: str,
        message: str,
        payload: dict[str, object] | None = None,
    ) -> None:
        self.events.append(
            PipelineEvent(stage=stage, message=message)
        )

        print(f"[{stage}] {message}", flush=True)

        if self.progress_callback is not None:
            self.progress_callback(
                stage,
                message,
                payload or {},
            )

    def _timed(
        self,
        name: str,
        function,
        *args,
        **kwargs,
    ):
        started = time.perf_counter()

        try:
            return function(*args, **kwargs)
        finally:
            elapsed = round(time.perf_counter() - started, 2)
            self._emit(
                "stage_timing",
                f"{name} took {elapsed:.2f}s.",
                {
                    "timed_stage": name,
                    "duration_seconds": elapsed,
                },
            )

    @staticmethod
    def _candidate_summary(
        candidate: CandidateResult,
    ) -> ModelCandidateSummary:
        return ModelCandidateSummary(
            model_id=candidate.model_id,
            display_name=candidate.display_name,
            provider=candidate.provider,
            role=candidate.role,
            success=candidate.success,
            duration_seconds=candidate.duration_seconds,
            validation_score=candidate.validation_score,
            validation_issues=list(candidate.validation_issues),
            error=candidate.error,
            failure_type=candidate.failure_type,
            recovery_model_id=candidate.recovery_model_id,
            recovery_attempts=candidate.recovery_attempts,
        )

    @staticmethod
    def _format_validation_issues(issues) -> str:
        lines = []

        for issue in issues:
            filename = getattr(
                issue,
                "file",
                getattr(issue, "file_path", "unknown"),
            )
            line = getattr(issue, "line", 0)
            column = getattr(issue, "column", 0)
            message = getattr(issue, "message", str(issue))

            lines.append(
                f"{filename}:{line}:{column}: {message}"
            )

        return "\n".join(lines)

    @staticmethod
    def _format_execution_failure(
        execution: ExecutionResult,
    ) -> str:
        return "\n".join([
            f"Error type: {execution.error_type}",
            f"Exit code: {execution.exit_code}",
            f"Timed out: {execution.timed_out}",
            "",
            "STDOUT:",
            execution.stdout or "(empty)",
            "",
            "STDERR:",
            execution.stderr or "(empty)",
        ])

    @staticmethod
    def _is_likely_test_defect(
        execution: ExecutionResult,
    ) -> bool:
        """
        Conservative hints, not proof of a defective test.

        Assertion failures and 'DID NOT RAISE' alone are not enough
        to justify changing tests.
        """
        output = (
            f"{execution.stdout}\n{execution.stderr}"
        ).lower()

        if "pytest: reading from stdin while output is captured" in output:
            return True

        if "fixture" in output and "not found" in output:
            return True

        # Collection errors that originate in a generated test's standard
        # library import are test-harness defects. They must be sent to the
        # TestRepairAgent, not to the source-only debugger.
        if (
            "error collecting" in output
            and "tests/" in output
            and "importerror" in output
            and "from 'unittest.mock'" in output
        ):
            return True

        return any(
            marker in output
            for marker in (
                "name 'capsys' is not defined",
                "name 'monkeypatch' is not defined",
                "name 'captured' is not defined",
                "name 'pytest' is not defined",
                "has no attribute 'param'",
                'has no attribute "param"',
            )
        )

    @staticmethod
    def _is_behavioral_assertion_failure(
        execution: ExecutionResult,
    ) -> bool:
        """An assertion needs test/source diagnosis before source repair."""
        output = (
            f"{execution.stdout}\n{execution.stderr}"
        ).lower()

        return (
            "assertionerror" in output
            or "\ne       assert " in output
            or "\ne assert " in output
            or output.lstrip().startswith("e       assert ")
        )

    @staticmethod
    def _web_smoke_message(execution: WebSmokeResult) -> str:
        for line in reversed(execution.stdout.splitlines()):
            try:
                details = json.loads(line)
            except json.JSONDecodeError:
                continue

            if isinstance(details, dict):
                message = details.get("message")
                if isinstance(message, str) and message.strip():
                    return message.strip()

        if execution.browser_smoke_passed:
            return (
                "Static browser smoke passed: root index.html loaded "
                "in sandboxed Chromium and rendered visible content. "
                "This does not prove that requested interactions or "
                "features work; no functional tests ran."
            )

        if execution.infrastructure_failed:
            detail = execution.stderr.strip()
            return (
                "Sandboxed browser smoke verification could not run"
                + (f": {detail}" if detail else ".")
                + " No functional verification was completed."
            )

        return (
            "Static browser smoke did not pass. This checks page loading "
            "only and does not establish functional correctness."
        )

    def _verify_static_web(
        self,
        result: PipelineResult,
        project_directory: Path,
    ) -> tuple[bool, str, str | None]:
        result.verification_level = "static_browser_smoke"
        self._emit(
            "browser_smoke_check",
            "Loading root index.html in sandboxed Chromium; this is a "
            "browser smoke check, not a functional test suite.",
            {"verification_level": result.verification_level},
        )

        execution = self._timed(
            "browser_smoke_check",
            WebSmokeExecutor().execute,
            project_directory,
        )
        result.execution_stdout = execution.stdout
        result.execution_stderr = execution.stderr
        result.verification_message = self._web_smoke_message(execution)

        if execution.browser_smoke_passed:
            self._emit(
                "browser_smoke_passed",
                result.verification_message,
                {"verification_level": result.verification_level},
            )
            return True, "completed", None

        if execution.infrastructure_failed:
            error = execution.stderr or result.verification_message
            self._emit(
                "browser_smoke_unavailable",
                error,
                {"verification_level": result.verification_level},
            )
            return False, "execution_unsupported", error

        error = (
            execution.stderr
            or execution.stdout
            or result.verification_message
        )
        self._emit(
            "browser_smoke_failed",
            result.verification_message,
            {"verification_level": result.verification_level},
        )
        return False, "verification_failed", error

    def verify_saved_project(
        self,
        requirement: str,
        project_directory: str | Path,
        execution_mode: RequestedExecutionMode = "auto",
    ) -> PipelineResult:
        """Regenerate only verification artifacts for an already saved app."""
        self.events = []
        started = time.perf_counter()
        result = PipelineResult(success=False, status="running")
        directory = Path(project_directory).resolve()

        def finish(
            success: bool, status: str, error: str | None = None,
        ) -> PipelineResult:
            elapsed = round(time.perf_counter() - started, 2)
            self._emit(
                "verification_timing",
                f"Saved-project verification took {elapsed:.2f}s.",
                {"duration_seconds": elapsed},
            )
            result.success = success
            result.status = status
            result.error = error
            result.project_directory = str(directory)
            result.events = list(self.events)
            return result

        if not directory.is_dir():
            return finish(False, "verification_failed", "Saved project is missing.")

        try:
            runtime = detect_project_runtime(directory)
            if runtime.kind == "unsupported":
                return finish(False, "execution_unsupported", runtime.reason)

            if runtime.kind == "static_web":
                success, status, error = self._verify_static_web(
                    result,
                    directory,
                )
                return finish(success, status, error)

            model = (
                get_fast_testing_model()
                if execution_mode == "instant"
                else get_testing_model()
            )
            validate_installed_models([model.model_id])
            source_files = read_project_files(directory)

            self._emit(
                "test_generation",
                f"Retrying verification tests with {model.model_id}; application source is unchanged.",
            )

            def report_request(payload: dict[str, object]) -> None:
                self._emit(
                    "test_generation_request",
                    "Test batch "
                    f"{payload.get('batch_progress', '?')} "
                    f"({payload.get('batch_purpose', 'pending')}): "
                    f"model={payload.get('model_id')} "
                    f"elapsed={payload.get('elapsed_seconds')}s "
                    f"completion_reason={payload.get('completion_reason')} "
                    f"output_tokens={payload.get('output_tokens')}",
                    payload,
                )

            artifact = self._timed(
                "test_generation", generate_tests,
                requirement=requirement,
                project_files=source_files,
                model_id=model.model_id,
                request_observer=report_request,
                diagnostics_directory=directory,
            )
            save_tests(artifact, directory)
            result.test_files = [file.path for file in artifact.files]
            result.test_cases = list(artifact.test_cases)
            self._emit(
                "tests_saved",
                f"Saved {len(result.test_files)} verification test batch(es).",
                {"project_directory": str(directory)},
            )

            self._emit("static_validation", "Checking source, imports, fixtures and test syntax...")
            validation = validate_project(str(directory))
            if validation.issues:
                details = self._format_validation_issues(validation.issues)
                self._emit("static_validation_failed", details)
                return finish(False, "verification_failed", details)

            self._emit("static_validation_passed", "Source and generated tests passed static checks.")
            self._emit("docker_execution", "Running saved-project tests inside Docker...")
            execution = self._timed(
                "docker_execution", DockerExecutor().execute, directory,
            )
            result.execution_stdout = execution.stdout
            result.execution_stderr = execution.stderr
            if execution.infrastructure_failed:
                message = self._format_execution_failure(execution)
                self._emit(
                    execution.error_type or "verification_failed",
                    message,
                )
                return finish(False, "verification_failed", message)

            result.verification_level = "automated_tests"
            if execution.tests_passed:
                result.verification_message = (
                    "The saved Python project's generated pytest suite "
                    "passed inside Docker."
                )
                self._emit("completed", "Saved application verified in Docker.")
                return finish(True, "completed")

            result.verification_message = (
                "The saved Python project's generated pytest suite ran "
                "inside Docker but did not pass."
            )
            message = self._format_execution_failure(execution)
            self._emit(execution.error_type or "verification_failed", message)
            return finish(False, "verification_failed", message)
        except Exception as error:
            message = f"Saved-project verification did not complete: {error}"
            self._emit("verification_incomplete", message)
            return finish(False, "verification_failed", message)

    def run(
        self,
        requirement: str,
        execution_mode: RequestedExecutionMode | None = None,
        selected_model_ids: list[str] | tuple[str, ...] | None = None,
    ) -> PipelineResult:
        self.events = []
        started = time.perf_counter()

        result = PipelineResult(
            success=False,
            status="running",
        )

        def finish(
            success: bool,
            status: str,
            error: str | None = None,
        ) -> PipelineResult:
            elapsed = round(time.perf_counter() - started, 2)

            self._emit(
                "pipeline_timing",
                f"Pipeline elapsed time: {elapsed:.2f}s.",
                {"duration_seconds": elapsed},
            )

            result.success = success
            result.status = status
            result.error = error
            result.events = list(self.events)
            return result

        try:
            if not isinstance(requirement, str) or not requirement.strip():
                return finish(
                    False,
                    "invalid_requirement",
                    "The project requirement cannot be empty.",
                )

            requirement = requirement.strip()
            requested_mode = (
                execution_mode or self.requested_execution_mode
            )

            if requested_mode not in VALID_REQUESTED_MODES:
                return finish(
                    False,
                    "invalid_execution_mode",
                    f"Unknown execution mode: {requested_mode}",
                )

            requested_models = normalize_selected_model_ids(
                selected_model_ids
                if selected_model_ids is not None
                else self.selected_model_ids
            )

            if requested_mode == "custom" and not requested_models:
                return finish(
                    False,
                    "invalid_model_selection",
                    "Custom mode requires at least one selected model.",
                )

            self._emit(
                "requirement_analysis",
                "Analyzing the user requirement...",
            )
            profile = self._timed(
                "requirement_analysis",
                analyze_requirement,
                requirement,
            )

            self._emit(
                "model_routing",
                "Selecting execution mode and participating models...",
            )

            decision = route_model(
                profile=profile,
                requested_mode=requested_mode,
                selected_model_ids=requested_models,
                requirement=requirement,
            )

            result.execution_mode = decision.execution_mode
            result.routing_reason = decision.reason
            result.participating_models = [
                model.model_id
                for model in decision.participating_models
            ]

            self._emit(
                "model_validation",
                "Checking selected models in Ollama...",
            )

            validate_installed_models(
                result.participating_models
            )

            self._emit(
                "model_validation_passed",
                "All selected candidate models are installed.",
            )

            self._emit(
                "execution_mode_selected",
                f"Execution mode: {result.execution_mode}. "
                f"Routing score: {decision.score}.",
            )

            self._emit(
                "model_roster",
                "Participating models: "
                + ", ".join(result.participating_models),
            )

            self._emit(
                "lead_model_selected",
                f"Lead model: {decision.selected_model.model_id}. "
                f"{decision.reason}",
            )

            self._emit(
                "planning",
                "Creating the implementation plan...",
            )
            plan = self._timed(
                "planning",
                create_plan,
                requirement=requirement,
                profile=profile,
                model_id=decision.selected_model.model_id,
            )

            result.implementation_steps = list(
                plan.implementation_steps
            )

            def report_candidate(candidate: CandidateResult) -> None:
                summary = self._candidate_summary(candidate)

                # Preserve candidate details even if ensemble selection fails.
                result.model_candidates = [
                    existing
                    for existing in result.model_candidates
                    if existing.model_id != summary.model_id
                ]
                result.model_candidates.append(summary)

                if candidate.success:
                    stage = (
                        "candidate_recovered"
                        if candidate.recovery_attempts
                        else "candidate_completed"
                    )
                    message = (
                        f"{candidate.display_name} passed static checks "
                        f"in {candidate.duration_seconds:.2f}s. "
                        "Runtime verification is pending."
                    )
                else:
                    stage = "candidate_failed"
                    message = (
                        f"{candidate.display_name}: "
                        f"{candidate.error or 'Candidate rejected.'}"
                    )

                    if candidate.validation_issues:
                        message += " Issues: " + "; ".join(
                            candidate.validation_issues
                        )

                self._emit(
                    stage,
                    message,
                    {"model_candidate": asdict(summary)},
                )

            use_reviewer = (
                result.execution_mode not in {"instant", "quick"}
                and len(decision.participating_models) > 1
            )

            self._emit(
                "parallel_generation",
                f"Generating {len(decision.participating_models)} "
                "candidate(s), with at most two requests concurrently.",
            )

            ensemble = self._timed(
                "candidate_generation_and_selection",
                create_ensemble_code,
                requirement=requirement,
                profile=profile,
                plan=plan,
                models=decision.participating_models,
                use_ai_reviewer=use_reviewer,
                on_candidate=report_candidate,
            )

            result.model_candidates = [
                self._candidate_summary(candidate)
                for candidate in ensemble.candidates
            ]

            result.selected_model = ensemble.selected_model_id
            result.selected_model_name = ensemble.selected_display_name
            result.selection_reason = ensemble.selection_reason

            self._emit(
                "candidate_selected",
                f"Selected {result.selected_model_name}. "
                f"{result.selection_reason}",
            )

            run_id = (
                datetime.now().strftime("%Y%m%d-%H%M%S")
                + "-"
                + uuid.uuid4().hex[:8]
            )

            project_directory = Path(
                save_artifact(
                    artifact=ensemble.selected_artifact,
                    output_directory=str(
                        Path("generated", "runs", run_id)
                    ),
                )
            ).resolve()

            result.project_directory = str(project_directory)
            result.generated_files = [
                file.path
                for file in ensemble.selected_artifact.files
            ]

            self._emit(
                "code_saved",
                f"Saved {len(result.generated_files)} application file(s).",
                {"project_directory": str(project_directory)},
            )

            self._emit(
                "code_preview_ready",
                "Code is available. Tests and verification are still pending.",
                {"project_directory": str(project_directory)},
            )

            runtime = detect_project_runtime(project_directory)
            if runtime.kind == "unsupported":
                self._emit("execution_unsupported", runtime.reason)
                return finish(
                    False,
                    "execution_unsupported",
                    runtime.reason,
                )

            if runtime.kind == "static_web":
                success, status, error = self._verify_static_web(
                    result,
                    project_directory,
                )
                return finish(success, status, error)

            # Preserve the stronger tester for structured tasks.
            # Use the fast tester only for the narrowly recognised fast task
            # or explicitly routed Instant mode.
            if result.execution_mode == "instant":
                testing_model = get_fast_testing_model()
            else:
                testing_model = get_testing_model()

            validate_installed_models([testing_model.model_id])

            self._emit(
                "test_generation",
                f"Generating tests with {testing_model.model_id}...",
            )

            def report_test_generation_request(
                payload: dict[str, object],
            ) -> None:
                self._emit(
                    "test_generation_request",
                    "Test batch "
                    f"{payload.get('batch_progress', '?')} "
                    f"({payload.get('batch_purpose', 'pending')}): "
                    f"model={payload.get('model_id')} "
                    f"logical_attempt={payload.get('test_generation_attempt')} "
                    f"transport_attempt={payload.get('request_attempt')} "
                    f"elapsed={payload.get('elapsed_seconds')}s "
                    f"completion_reason={payload.get('completion_reason')} "
                    f"output_tokens={payload.get('output_tokens')}.",
                    payload,
                )

            try:
                test_artifact = self._timed(
                    "test_generation",
                    generate_tests,
                    requirement=requirement,
                    project_files=read_project_files(project_directory),
                    model_id=testing_model.model_id,
                    request_observer=report_test_generation_request,
                    diagnostics_directory=project_directory,
                )
            except Exception as error:
                message = (
                    "Code generated; verification incomplete: "
                    f"{error}"
                )
                self._emit(
                    "verification_incomplete",
                    message,
                    {"project_directory": str(project_directory)},
                )
                return finish(False, "verification_incomplete", message)

            if not test_artifact.files:
                return finish(
                    False,
                    "test_generation_failed",
                    "The tester returned no test files.",
                )

            save_tests(
                artifact=test_artifact,
                project_directory=project_directory,
            )

            result.test_files = [
                file.path for file in test_artifact.files
            ]
            result.test_cases = list(test_artifact.test_cases)

            self._emit(
                "tests_saved",
                f"Saved {len(result.test_files)} test file(s).",
                {"project_directory": str(project_directory)},
            )

            executor = DockerExecutor()
            repairer = None
            debugger = None
            debugger_model = None

            while True:
                self._emit(
                    "static_validation",
                    "Checking source, test syntax, imports and fixtures...",
                )

                validation = validate_project(project_directory)

                if validation.issues:
                    details = self._format_validation_issues(
                        validation.issues
                    )
                    self._emit("static_validation_failed", details)

                    return finish(
                        False,
                        "static_validation_failed",
                        details,
                    )

                self._emit(
                    "static_validation_passed",
                    "Python syntax checks passed.",
                )

                self._emit(
                    "docker_execution",
                    "Running automated tests inside Docker...",
                )

                execution = self._timed(
                    "docker_execution",
                    executor.execute,
                    project_directory,
                )

                result.execution_stdout = execution.stdout
                result.execution_stderr = execution.stderr

                if not (
                    result.original_execution_stdout
                    or result.original_execution_stderr
                ):
                    result.original_execution_stdout = execution.stdout
                    result.original_execution_stderr = execution.stderr

                if execution.tests_passed:
                    result.verification_level = "automated_tests"
                    result.verification_message = (
                        "Generated pytest tests passed inside Docker."
                    )
                    self._emit(
                        "completed",
                        "Generated tests passed in Docker.",
                        {"project_directory": str(project_directory)},
                    )
                    return finish(True, "completed")

                if execution.infrastructure_failed:
                    stage = execution.error_type or "execution_error"
                    message = (
                        execution.stderr
                        or execution.stdout
                        or "Docker execution failed."
                    )
                    self._emit(stage, message)
                    return finish(False, stage, message)

                result.verification_level = "automated_tests"
                result.verification_message = (
                    "Generated pytest tests ran inside Docker but did "
                    "not pass."
                )
                failure_output = self._format_execution_failure(
                    execution
                )

                before = _project_fingerprint(project_directory)

                likely_test_defect = self._is_likely_test_defect(
                    execution
                )
                behavioral_assertion = (
                    self._is_behavioral_assertion_failure(execution)
                )

                if likely_test_defect or behavioral_assertion:
                    if (
                        result.test_repair_attempts
                        >= self.max_test_repair_attempts
                    ):
                        self._emit(
                            "test_repair_limit_reached",
                            "Test repair budget exhausted.",
                        )
                        return finish(
                            False,
                            "test_repair_failed",
                            "Tests remain unsuccessful after test repair.",
                        )

                    result.test_repair_attempts += 1

                    self._emit(
                        (
                            "behavioral_test_diagnosis"
                            if behavioral_assertion
                            and not likely_test_defect
                            else "test_repairing"
                        ),
                        (
                            "Diagnosing this assertion against the "
                            "requirement and source before changing "
                            "either artifact."
                            if behavioral_assertion
                            and not likely_test_defect
                            else "Repairing a likely test harness problem. "
                            "Application source remains protected."
                        ),
                        {
                            "test_repair_attempts":
                                result.test_repair_attempts,
                        },
                    )

                    if repairer is None:
                        repairer = TestRepairAgent(
                            model_id=testing_model.model_id
                        )

                    try:
                        repair = self._timed(
                            "test_repair",
                            repairer.repair,
                            requirement=requirement,
                            project_directory=project_directory,
                            test_output=failure_output,
                        )

                        repaired_paths = repairer.apply_repairs(
                            project_directory=project_directory,
                            repair_result=repair,
                        )

                    except Exception as error:
                        declined = (
                            behavioral_assertion
                            and any(
                                marker in str(error).lower()
                                for marker in (
                                    "unchanged",
                                    "no corrected files",
                                    "did not apply corrections",
                                )
                            )
                        )

                        if not declined:
                            self._emit("test_repair_failed", str(error))
                            return finish(
                                False,
                                "test_repair_failed",
                                str(error),
                            )

                        self._emit(
                            "behavioral_test_repair_declined",
                            "No requirement-grounded test correction was "
                            "produced; continuing with source diagnosis "
                            "without rerunning identical tests.",
                        )

                    else:
                        after = _project_fingerprint(project_directory)

                        if after == before:
                            if not behavioral_assertion:
                                self._emit(
                                    "test_repair_noop",
                                    "No test changes were made. "
                                    "Stopping instead of rerunning identical tests.",
                                )
                                return finish(
                                    False,
                                    "test_repair_failed",
                                    "Test repair produced no changes.",
                                )

                            self._emit(
                                "behavioral_test_repair_declined",
                                "No requirement-grounded test correction was "
                                "produced; continuing with source diagnosis "
                                "without rerunning identical tests.",
                            )
                        else:
                            names = ", ".join(
                                Path(path).relative_to(
                                    project_directory
                                ).as_posix()
                                for path in repaired_paths
                            )

                            self._emit(
                                "tests_repaired",
                                f"Updated tests: {names}. "
                                f"{repair.explanation}",
                                {"project_directory": str(project_directory)},
                            )
                            continue

                if result.debugger_attempts >= self.max_debug_attempts:
                    self._emit(
                        "debug_limit_reached",
                        "Source-debugging budget exhausted.",
                    )
                    return finish(
                        False,
                        "tests_failed",
                        "Generated tests still fail. "
                        "Inspect the preserved Docker output.",
                    )

                result.debugger_attempts += 1

                if debugger is None:
                    debugger_model = get_debugger_model()
                    validate_installed_models(
                        [debugger_model.model_id]
                    )
                    debugger = DebuggerAgent(
                        model_id=debugger_model.model_id
                    )

                self._emit(
                    "debugging",
                    f"Source diagnosis attempt "
                    f"{result.debugger_attempts}/"
                    f"{self.max_debug_attempts}. "
                    "No clear test-harness defect was detected.",
                    {"debugger_attempts": result.debugger_attempts},
                )

                try:
                    debug_result = self._timed(
                        "source_debugging",
                        debugger.debug,
                        requirement=requirement,
                        project_directory=project_directory,
                        test_output=failure_output,
                    )

                    written_files = debugger.apply_fixes(
                        project_directory=project_directory,
                        debug_result=debug_result,
                    )

                except Exception as error:
                    self._emit("debugger_failed", str(error))

                    return finish(
                        False,
                        "tests_failed",
                        f"Source debugging failed: {error}",
                    )

                after = _project_fingerprint(project_directory)

                if after == before:
                    self._emit(
                        "debugger_noop",
                        "No source changes were made. "
                        "Stopping instead of rerunning identical tests.",
                    )
                    return finish(
                        False,
                        "tests_failed",
                        "Debugger produced no changes. "
                        "The failure needs manual diagnosis.",
                    )

                names = ", ".join(
                    Path(path).relative_to(
                        project_directory
                    ).as_posix()
                    for path in written_files
                )

                self._emit(
                    "correction_applied",
                    f"Updated source: {names}",
                    {"project_directory": str(project_directory)},
                )

        except Exception as error:
            self._emit("pipeline_error", str(error))
            return finish(False, "pipeline_error", str(error))


def run_coding_agent(
    requirement: str,
    max_debug_attempts: int = 2,
    max_test_repair_attempts: int = 3,
    progress_callback: ProgressCallback | None = None,
    execution_mode: RequestedExecutionMode = "auto",
    selected_model_ids: list[str] | tuple[str, ...] | None = None,
) -> PipelineResult:
    orchestrator = CodingAgentOrchestrator(
        max_debug_attempts=max_debug_attempts,
        max_test_repair_attempts=max_test_repair_attempts,
        progress_callback=progress_callback,
        requested_execution_mode=execution_mode,
        selected_model_ids=selected_model_ids,
    )

    return orchestrator.run(
        requirement=requirement,
        selected_model_ids=selected_model_ids,
    )
