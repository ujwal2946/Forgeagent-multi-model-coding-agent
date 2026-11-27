from __future__ import annotations

import shutil
import uuid
from dataclasses import (
    dataclass,
    field,
)
from datetime import datetime
from pathlib import Path
from typing import Callable

from agents.debugger import DebuggerAgent
from agents.project_editor import (
    apply_project_edit,
    create_project_edit,
    read_project_for_editing,
)
from agents.test_repairer import (
    TestRepairAgent,
)
from agents.tester import (
    generate_tests,
    read_project_files,
    save_tests,
)
from execution.executor import (
    DockerExecutor,
    ExecutionResult,
)
from models.registry import (
    get_debugger_model,
    get_testing_model,
)
from ollama_client import (
    validate_installed_models,
)
from validation.static_validator import (
    validate_project,
)


ProgressCallback = Callable[
    [str, str],
    None,
]


@dataclass(frozen=True)
class EditPipelineEvent:
    stage: str
    message: str


@dataclass
class EditPipelineResult:
    success: bool
    status: str

    project_directory: str | None = None

    model_id: str | None = None

    edit_summary: list[str] = field(
        default_factory=list
    )

    updated_files: list[str] = field(
        default_factory=list
    )

    deleted_files: list[str] = field(
        default_factory=list
    )

    test_files: list[str] = field(
        default_factory=list
    )

    test_cases: list[str] = field(
        default_factory=list
    )

    debugger_attempts: int = 0
    test_repair_attempts: int = 0

    execution_stdout: str = ""
    execution_stderr: str = ""

    error: str | None = None

    events: list[
        EditPipelineEvent
    ] = field(
        default_factory=list
    )


class ProjectEditOrchestrator:
    def __init__(
        self,
        model_id: str,
        max_debug_attempts: int = 2,
        max_test_repair_attempts: int = 2,
        progress_callback: (
            ProgressCallback | None
        ) = None,
    ) -> None:
        clean_model_id = model_id.strip()

        if not clean_model_id:
            raise ValueError(
                "An editing model is required."
            )

        if max_debug_attempts < 0:
            raise ValueError(
                "max_debug_attempts cannot "
                "be negative."
            )

        if max_test_repair_attempts < 0:
            raise ValueError(
                "max_test_repair_attempts cannot "
                "be negative."
            )

        self.model_id = clean_model_id

        self.max_debug_attempts = (
            max_debug_attempts
        )

        self.max_test_repair_attempts = (
            max_test_repair_attempts
        )

        self.progress_callback = (
            progress_callback
        )

        self.events: list[
            EditPipelineEvent
        ] = []

    def run(
        self,
        original_requirement: str,
        edit_instruction: str,
        source_project_directory: str | Path,
    ) -> EditPipelineResult:
        self.events = []

        project_directory: Path | None = None

        edit_summary: list[str] = []
        updated_files: list[str] = []
        deleted_files: list[str] = []

        test_files: list[str] = []
        test_cases: list[str] = []

        debugger_attempts = 0
        test_repair_attempts = 0

        execution_stdout = ""
        execution_stderr = ""

        def finish(
            success: bool,
            status: str,
            error: str | None = None,
        ) -> EditPipelineResult:
            return EditPipelineResult(
                success=success,
                status=status,
                project_directory=(
                    str(project_directory)
                    if project_directory
                    else None
                ),
                model_id=self.model_id,
                edit_summary=list(
                    edit_summary
                ),
                updated_files=list(
                    updated_files
                ),
                deleted_files=list(
                    deleted_files
                ),
                test_files=list(
                    test_files
                ),
                test_cases=list(
                    test_cases
                ),
                debugger_attempts=(
                    debugger_attempts
                ),
                test_repair_attempts=(
                    test_repair_attempts
                ),
                execution_stdout=(
                    execution_stdout
                ),
                execution_stderr=(
                    execution_stderr
                ),
                error=error,
                events=list(self.events),
            )

        clean_requirement = (
            original_requirement.strip()
        )

        clean_instruction = (
            edit_instruction.strip()
        )

        if not clean_requirement:
            return finish(
                success=False,
                status="invalid_requirement",
                error=(
                    "The original project "
                    "requirement is empty."
                ),
            )

        if not clean_instruction:
            return finish(
                success=False,
                status="invalid_edit_instruction",
                error=(
                    "The edit instruction "
                    "cannot be empty."
                ),
            )

        source_directory = Path(
            source_project_directory
        ).resolve()

        if not source_directory.is_dir():
            return finish(
                success=False,
                status="project_not_found",
                error=(
                    "The source project directory "
                    "does not exist."
                ),
            )

        combined_requirement = (
            f"{clean_requirement}\n\n"
            "PROJECT UPDATE:\n"
            f"{clean_instruction}"
        )

        try:
            self._emit(
                "edit_model_validation",
                (
                    "Checking that the selected "
                    "editing model is installed..."
                ),
            )

            validate_installed_models(
                [self.model_id]
            )

            self._emit(
                "edit_model_ready",
                (
                    f"Editing model "
                    f"{self.model_id} is available."
                ),
            )

            project_directory = (
                self._create_edit_workspace(
                    source_directory
                )
            )

            self._emit(
                "edit_workspace_created",
                (
                    "Created a safe project copy. "
                    "The previous version remains "
                    "unchanged."
                ),
            )

            self._emit(
                "edit_project_reading",
                (
                    "Reading the existing "
                    "project files..."
                ),
            )

            project_files = (
                read_project_for_editing(
                    project_directory
                )
            )

            self._emit(
                "edit_generation",
                (
                    "Applying the requested update "
                    f"with {self.model_id}..."
                ),
            )

            edit_artifact = (
                create_project_edit(
                    original_requirement=(
                        clean_requirement
                    ),
                    edit_instruction=(
                        clean_instruction
                    ),
                    project_files=(
                        project_files
                    ),
                    model_id=self.model_id,
                )
            )

            applied_edit = apply_project_edit(
                artifact=edit_artifact,
                project_directory=(
                    project_directory
                ),
            )

            edit_summary = list(
                edit_artifact.summary
            )

            updated_files = list(
                applied_edit.updated_files
            )

            deleted_files = list(
                applied_edit.deleted_files
            )

            self._emit(
                "edit_applied",
                (
                    "Applied the project update "
                    f"to {len(updated_files)} "
                    "file(s)."
                ),
            )

            testing_model = (
                get_testing_model()
            )

            testing_model_id = (
                testing_model.model_id
            )

            validate_installed_models(
                [testing_model_id]
            )

            self._emit(
                "edit_test_generation",
                (
                    "Generating tests for the "
                    "updated project with "
                    f"{testing_model_id}..."
                ),
            )

            application_files = (
                read_project_files(
                    project_directory
                )
            )

            test_artifact = generate_tests(
                requirement=(
                    combined_requirement
                ),
                project_files=(
                    application_files
                ),
                model_id=testing_model_id,
            )

            save_tests(
                artifact=test_artifact,
                project_directory=(
                    project_directory
                ),
            )

            test_files = [
                test_file.path
                for test_file in (
                    test_artifact.files
                )
            ]

            test_cases = list(
                test_artifact.test_cases
            )

            self._emit(
                "edit_tests_saved",
                (
                    "Generated and reviewed "
                    f"{len(test_files)} "
                    "test file(s)."
                ),
            )

            executor = DockerExecutor()

            debugger_model = (
                get_debugger_model()
            )

            validate_installed_models(
                [debugger_model.model_id]
            )

            debugger = DebuggerAgent(
                model_id=(
                    debugger_model.model_id
                )
            )

            test_repairer = (
                TestRepairAgent(
                    model_id=(
                        testing_model_id
                    )
                )
            )

            while True:
                self._emit(
                    "edit_static_validation",
                    (
                        "Checking updated Python "
                        "source syntax..."
                    ),
                )

                validation = (
                    validate_project(
                        project_directory
                    )
                )

                if validation.issues:
                    issue_text = (
                        self
                        ._format_validation_issues(
                            validation.issues
                        )
                    )

                    self._emit(
                        "edit_static_validation_failed",
                        issue_text,
                    )

                    return finish(
                        success=False,
                        status=(
                            "static_validation_failed"
                        ),
                        error=issue_text,
                    )

                self._emit(
                    "edit_static_validation_passed",
                    (
                        "Updated project passed "
                        "static validation."
                    ),
                )

                self._emit(
                    "edit_docker_execution",
                    (
                        "Running updated project "
                        "tests inside Docker..."
                    ),
                )

                execution = executor.execute(
                    project_directory
                )

                execution_stdout = (
                    execution.stdout
                )

                execution_stderr = (
                    execution.stderr
                )

                if execution.tests_passed:
                    self._emit(
                        "edit_completed",
                        (
                            "Project update completed. "
                            "All tests passed."
                        ),
                    )

                    return finish(
                        success=True,
                        status="completed",
                    )

                if execution.infrastructure_failed:
                    error_message = (
                        self
                        ._format_execution_failure(
                            execution
                        )
                    )

                    self._emit(
                        "edit_execution_error",
                        error_message,
                    )

                    return finish(
                        success=False,
                        status=(
                            "execution_error"
                        ),
                        error=error_message,
                    )

                failure_output = (
                    self
                    ._format_execution_failure(
                        execution
                    )
                )

                likely_test_defect = (
                    self
                    ._is_likely_test_defect(
                        execution
                    )
                )

                if (
                    likely_test_defect
                    and test_repair_attempts
                    < self
                    .max_test_repair_attempts
                ):
                    test_repair_attempts += 1

                    self._emit(
                        "edit_test_repair",
                        (
                            "Repairing generated "
                            f"tests, attempt "
                            f"{test_repair_attempts}/"
                            f"{self.max_test_repair_attempts}..."
                        ),
                    )

                    try:
                        repair_result = (
                            test_repairer.repair(
                                requirement=(
                                    combined_requirement
                                ),
                                project_directory=(
                                    project_directory
                                ),
                                test_output=(
                                    failure_output
                                ),
                            )
                        )

                        repaired_paths = (
                            test_repairer
                            .apply_repairs(
                                project_directory=(
                                    project_directory
                                ),
                                repair_result=(
                                    repair_result
                                ),
                            )
                        )

                        repaired_names = ", ".join(
                            path.relative_to(
                                project_directory
                            ).as_posix()
                            for path in repaired_paths
                        )

                        self._emit(
                            "edit_tests_repaired",
                            (
                                "Corrected test files: "
                                f"{repaired_names}. "
                                f"{repair_result.explanation}"
                            ),
                        )

                        continue

                    except Exception as error:
                        self._emit(
                            "edit_test_repair_failed",
                            str(error),
                        )

                        if (
                            test_repair_attempts
                            < self
                            .max_test_repair_attempts
                        ):
                            continue

                if (
                    debugger_attempts
                    >= self.max_debug_attempts
                ):
                    self._emit(
                        "edit_debug_limit_reached",
                        (
                            "Maximum editing debugger "
                            "attempts reached."
                        ),
                    )

                    return finish(
                        success=False,
                        status="tests_failed",
                        error=(
                            "The updated project tests "
                            "still fail after repair."
                        ),
                    )

                debugger_attempts += 1

                self._emit(
                    "edit_debugging",
                    (
                        "Debugging updated source, "
                        f"attempt "
                        f"{debugger_attempts}/"
                        f"{self.max_debug_attempts} "
                        f"using "
                        f"{debugger_model.model_id}..."
                    ),
                )

                debug_result = debugger.debug(
                    requirement=(
                        combined_requirement
                    ),
                    project_directory=(
                        project_directory
                    ),
                    test_output=(
                        failure_output
                    ),
                )

                debugger.apply_fixes(
                    project_directory=(
                        project_directory
                    ),
                    debug_result=(
                        debug_result
                    ),
                )

                corrected_names = ", ".join(
                    debugged_file.path
                    for debugged_file in (
                        debug_result.files
                    )
                )

                self._emit(
                    "edit_correction_applied",
                    (
                        "Corrected updated source "
                        f"files: {corrected_names}"
                    ),
                )

        except Exception as error:
            self._emit(
                "edit_pipeline_error",
                str(error),
            )

            return finish(
                success=False,
                status="pipeline_error",
                error=str(error),
            )

    def _create_edit_workspace(
        self,
        source_directory: Path,
    ) -> Path:
        run_id = (
            datetime.now().strftime(
                "%Y%m%d-%H%M%S"
            )
            + "-edit-"
            + uuid.uuid4().hex[:8]
        )

        destination = Path(
            "generated",
            "runs",
            run_id,
        ).resolve()

        if destination.exists():
            raise ValueError(
                "Edit workspace already exists: "
                f"{destination}"
            )

        destination.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        shutil.copytree(
            source_directory,
            destination,
        )

        return destination

    @staticmethod
    def _is_likely_test_defect(
        execution: ExecutionResult,
    ) -> bool:
        output = (
            f"{execution.stdout}\n"
            f"{execution.stderr}"
        ).lower()

        test_markers = (
            "tests/",
            "tests\\",
            "test_",
        )

        defect_markers = (
            "fixture not found",
            "captured is not defined",
            "dontreadfrominput",
            "reading from stdin",
            "systemexit",
            "incorrect expected",
            "invalid test",
            "collection error",
            "error collecting",
        )

        has_test_location = any(
            marker in output
            for marker in test_markers
        )

        has_defect_marker = any(
            marker in output
            for marker in defect_markers
        )

        return (
            has_test_location
            and has_defect_marker
        )

    @staticmethod
    def _format_validation_issues(
        issues: list[object],
    ) -> str:
        formatted: list[str] = []

        for issue in issues:
            file_name = getattr(
                issue,
                "file",
                getattr(
                    issue,
                    "file_path",
                    "unknown",
                ),
            )

            line = getattr(
                issue,
                "line",
                0,
            )

            column = getattr(
                issue,
                "column",
                0,
            )

            message = getattr(
                issue,
                "message",
                str(issue),
            )

            formatted.append(
                f"{file_name}:"
                f"{line}:"
                f"{column}: "
                f"{message}"
            )

        return "\n".join(formatted)

    @staticmethod
    def _format_execution_failure(
        execution: ExecutionResult,
    ) -> str:
        sections: list[str] = []

        if execution.stdout.strip():
            sections.append(
                execution.stdout.strip()
            )

        if execution.stderr.strip():
            sections.append(
                execution.stderr.strip()
            )

        if not sections:
            return (
                "Tests failed without producing "
                "output."
            )

        return "\n\n".join(sections)

    def _emit(
        self,
        stage: str,
        message: str,
    ) -> None:
        event = EditPipelineEvent(
            stage=stage,
            message=message,
        )

        self.events.append(event)

        if self.progress_callback:
            self.progress_callback(
                stage,
                message,
            )