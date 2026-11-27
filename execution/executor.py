from __future__ import annotations

import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Literal


ExecutionErrorType = Literal[
    "none",
    "tests_failed",
    "docker_unavailable",
    "image_missing",
    "timeout",
    "execution_error",
]


@dataclass
class ExecutionResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False
    error_type: ExecutionErrorType = "none"

    @property
    def tests_passed(self) -> bool:
        return (
            self.exit_code == 0
            and not self.timed_out
            and self.error_type == "none"
        )

    @property
    def infrastructure_failed(self) -> bool:
        return self.error_type in {
            "docker_unavailable",
            "image_missing",
            "timeout",
            "execution_error",
        }

    @property
    def tests_failed(self) -> bool:
        return (
            self.error_type
            == "tests_failed"
        )


class DockerExecutor:
    def __init__(
        self,
        image_name: str = (
            "coding-agent-python-executor:1.0"
        ),
        timeout_seconds: int = 30,
        health_timeout_seconds: int = 10,
    ) -> None:
        self.image_name = image_name
        self.timeout_seconds = timeout_seconds
        self.health_timeout_seconds = (
            health_timeout_seconds
        )

    def execute(
        self,
        project_directory: str | Path,
    ) -> ExecutionResult:
        project_path = Path(
            project_directory
        ).resolve()

        if not project_path.exists():
            return ExecutionResult(
                exit_code=1,
                stdout="",
                stderr=(
                    "Project directory does not "
                    f"exist: {project_path}"
                ),
                error_type="execution_error",
            )

        if not project_path.is_dir():
            return ExecutionResult(
                exit_code=1,
                stdout="",
                stderr=(
                    "Project path is not a "
                    f"directory: {project_path}"
                ),
                error_type="execution_error",
            )

        docker_health = (
            self._check_docker_health()
        )

        if docker_health is not None:
            return docker_health

        image_health = (
            self._check_executor_image()
        )

        if image_health is not None:
            return image_health

        container_name = (
            "coding-agent-"
            + uuid.uuid4().hex[:12]
        )

        command = [
            "docker",
            "run",
            "--rm",
            "--name",
            container_name,
            "--network",
            "none",
            "--memory",
            "256m",
            "--memory-swap",
            "256m",
            "--cpus",
            "1.0",
            "--pids-limit",
            "64",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--ulimit",
            "nofile=64:64",
            "--tmpfs",
            (
                "/tmp:rw,noexec,nosuid,"
                "nodev,size=64m"
            ),
            "--mount",
            (
                "type=bind,"
                f"source={project_path},"
                "target=/workspace,"
                "readonly"
            ),
            self.image_name,
            "-q",
            "-p",
            "no:cacheprovider",
            "--disable-warnings",
            "--maxfail=5",
            "tests",
        ]

        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout_seconds,
                check=False,
            )

            stdout = completed.stdout or ""
            stderr = completed.stderr or ""

            error_type = (
                self._classify_run_failure(
                    return_code=(
                        completed.returncode
                    ),
                    stdout=stdout,
                    stderr=stderr,
                )
            )

            return ExecutionResult(
                exit_code=completed.returncode,
                stdout=stdout,
                stderr=stderr,
                timed_out=False,
                error_type=error_type,
            )

        except subprocess.TimeoutExpired as error:
            self._remove_container(
                container_name
            )

            return ExecutionResult(
                exit_code=124,
                stdout=self._convert_output(
                    error.stdout
                ),
                stderr=(
                    self._convert_output(
                        error.stderr
                    )
                    + "\nDocker test execution "
                    + "exceeded "
                    + str(
                        self.timeout_seconds
                    )
                    + " seconds."
                ).strip(),
                timed_out=True,
                error_type="timeout",
            )

        except FileNotFoundError:
            return self._docker_not_found_result()

        except OSError as error:
            self._remove_container(
                container_name
            )

            return ExecutionResult(
                exit_code=1,
                stdout="",
                stderr=(
                    "Docker could not be started: "
                    f"{error}"
                ),
                error_type="docker_unavailable",
            )

        except Exception as error:
            self._remove_container(
                container_name
            )

            return ExecutionResult(
                exit_code=1,
                stdout="",
                stderr=(
                    "Docker execution failed: "
                    f"{error}"
                ),
                error_type="execution_error",
            )

    def _check_docker_health(
        self,
    ) -> ExecutionResult | None:
        try:
            completed = subprocess.run(
                [
                    "docker",
                    "info",
                    "--format",
                    "{{.ServerVersion}}",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=(
                    self.health_timeout_seconds
                ),
                check=False,
            )

        except FileNotFoundError:
            return (
                self._docker_not_found_result()
            )

        except subprocess.TimeoutExpired:
            return ExecutionResult(
                exit_code=1,
                stdout="",
                stderr=(
                    "Docker Desktop did not "
                    "respond in time. Open Docker "
                    "Desktop and wait until the "
                    "engine is running."
                ),
                error_type="docker_unavailable",
            )

        except OSError as error:
            return ExecutionResult(
                exit_code=1,
                stdout="",
                stderr=(
                    "Docker health check failed: "
                    f"{error}"
                ),
                error_type="docker_unavailable",
            )

        if completed.returncode == 0:
            return None

        docker_message = "\n".join(
            [
                completed.stdout or "",
                completed.stderr or "",
            ]
        ).strip()

        return ExecutionResult(
            exit_code=completed.returncode,
            stdout=completed.stdout or "",
            stderr=(
                "Docker Desktop is unavailable. "
                "Open Docker Desktop and wait "
                "until the engine reports that "
                "it is running."
                + (
                    f"\n\nDocker response:\n"
                    f"{docker_message}"
                    if docker_message
                    else ""
                )
            ),
            error_type="docker_unavailable",
        )

    def _check_executor_image(
        self,
    ) -> ExecutionResult | None:
        try:
            completed = subprocess.run(
                [
                    "docker",
                    "image",
                    "inspect",
                    self.image_name,
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=(
                    self.health_timeout_seconds
                ),
                check=False,
            )

        except FileNotFoundError:
            return (
                self._docker_not_found_result()
            )

        except subprocess.TimeoutExpired:
            return ExecutionResult(
                exit_code=1,
                stdout="",
                stderr=(
                    "Docker timed out while "
                    "checking the executor image."
                ),
                error_type="docker_unavailable",
            )

        except OSError as error:
            return ExecutionResult(
                exit_code=1,
                stdout="",
                stderr=(
                    "Could not inspect the Docker "
                    f"executor image: {error}"
                ),
                error_type="docker_unavailable",
            )

        if completed.returncode == 0:
            return None

        return ExecutionResult(
            exit_code=completed.returncode,
            stdout=completed.stdout or "",
            stderr=(
                "The Docker executor image is "
                f"missing: {self.image_name}\n"
                "Build it with:\n"
                "docker build "
                "-f docker/executor.Dockerfile "
                "-t "
                f"{self.image_name} ."
            ),
            error_type="image_missing",
        )

    @staticmethod
    def _classify_run_failure(
        return_code: int,
        stdout: str,
        stderr: str,
    ) -> ExecutionErrorType:
        if return_code == 0:
            return "none"

        combined = (
            f"{stdout}\n{stderr}"
        ).lower()

        docker_error_markers = (
            "cannot connect to the docker daemon",
            "failed to connect to the docker api",
            "dockerdesktoplinuxengine",
            "is the docker daemon running",
            "error during connect",
            "the system cannot find the file specified",
            "open //./pipe/docker",
            "open \\\\.\\pipe\\docker",
            "server misbehaving",
            "docker daemon is not running",
        )

        if any(
            marker in combined
            for marker in docker_error_markers
        ):
            return "docker_unavailable"

        image_error_markers = (
            "unable to find image",
            "no such image",
            "pull access denied",
            "manifest unknown",
        )

        if any(
            marker in combined
            for marker in image_error_markers
        ):
            return "image_missing"

        pytest_markers = (
            "failed",
            "error collecting",
            "short test summary info",
            "tests/test_",
            "pytest",
            "assertionerror",
            "importerror",
            "modulenotfounderror",
        )

        if any(
            marker in combined
            for marker in pytest_markers
        ):
            return "tests_failed"

        if return_code == 125:
            return "docker_unavailable"

        return "execution_error"

    @staticmethod
    def _docker_not_found_result(
    ) -> ExecutionResult:
        return ExecutionResult(
            exit_code=1,
            stdout="",
            stderr=(
                "The Docker command was not "
                "found. Install Docker Desktop "
                "or restart VS Code after "
                "installation."
            ),
            error_type="docker_unavailable",
        )

    @staticmethod
    def _remove_container(
        container_name: str,
    ) -> None:
        try:
            subprocess.run(
                [
                    "docker",
                    "rm",
                    "--force",
                    container_name,
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (
            FileNotFoundError,
            subprocess.TimeoutExpired,
            OSError,
        ):
            return

    @staticmethod
    def _convert_output(
        output: str | bytes | None,
    ) -> str:
        if output is None:
            return ""

        if isinstance(output, bytes):
            return output.decode(
                "utf-8",
                errors="replace",
            )

        return output