from __future__ import annotations

import json
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path


@dataclass
class WebSmokeResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False
    error_type: str = "none"
    verification_level: str = "static_browser_smoke"

    @property
    def browser_smoke_passed(self) -> bool:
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


class WebSmokeExecutor:
    """
    Run a static website smoke check in sandboxed Chromium.

    This checks that index.html loads and renders visible content.
    It does not prove that every requested feature or interaction works.
    """

    def __init__(
        self,
        image_name: str = "coding-agent-web-executor:1.0",
        timeout_seconds: int = 60,
        health_timeout_seconds: int = 10,
        runtime_directory: str | Path | None = None,
    ) -> None:
        self.image_name = image_name
        self.timeout_seconds = timeout_seconds
        self.health_timeout_seconds = health_timeout_seconds
        self.runtime_directory = (
            Path(runtime_directory).resolve()
            if runtime_directory is not None
            else Path(__file__).resolve().parent / "web_runtime"
        )

    def execute(
        self,
        project_directory: str | Path,
    ) -> WebSmokeResult:
        project_path = Path(project_directory).resolve()

        if not project_path.is_dir():
            return self._failure(
                "execution_error",
                f"Website project directory does not exist: {project_path}",
            )

        script_path = self.runtime_directory / "web_smoke_check.py"
        seccomp_path = self.runtime_directory / "seccomp_profile.json"

        for required_file in (script_path, seccomp_path):
            if not required_file.is_file() or required_file.is_symlink():
                return self._failure(
                    "execution_error",
                    f"Required web runtime file is missing or unsafe: {required_file}",
                )

        docker_health = self._check_docker()
        if docker_health is not None:
            return docker_health

        image_health = self._check_image()
        if image_health is not None:
            return image_health

        container_name = "forge-web-" + uuid.uuid4().hex[:12]

        command = [
            "docker", "run",
            "--rm",
            "--init",
            "--name", container_name,
            "--network", "none",
            "--read-only",
            "--cap-drop", "ALL",
            "--cap-add", "SYS_CHROOT",
            "--security-opt", "no-new-privileges",
            "--security-opt", f"seccomp={seccomp_path}",
            "--memory", "1g",
            "--cpus", "1",
            "--pids-limit", "256",
            "--shm-size", "256m",
            "--tmpfs", "/tmp:rw,nosuid,nodev,size=256m",
            "--env", "HOME=/tmp",
            "--env", "XDG_CACHE_HOME=/tmp/.cache",
            "--mount",
            (
                "type=bind,"
                f"source={project_path},"
                "target=/workspace,readonly"
            ),
            "--mount",
            (
                "type=bind,"
                f"source={self.runtime_directory},"
                "target=/runner,readonly"
            ),
            self.image_name,
            "python",
            "/runner/web_smoke_check.py",
            "--project",
            "/workspace",
            "--timeout",
            "20",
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
        except FileNotFoundError:
            return self._failure(
                "docker_unavailable",
                "Docker was not found. Open Docker Desktop and try again.",
            )
        except subprocess.TimeoutExpired as error:
            self._remove_container(container_name)
            return WebSmokeResult(
                exit_code=124,
                stdout=self._as_text(error.stdout),
                stderr=(
                    self._as_text(error.stderr)
                    + "\nSandboxed browser smoke check timed out."
                ).strip(),
                timed_out=True,
                error_type="timeout",
            )
        except OSError as error:
            self._remove_container(container_name)
            return self._failure(
                "docker_unavailable",
                f"Could not start Docker: {error}",
            )

        stdout = completed.stdout or ""
        stderr = completed.stderr or ""

        if completed.returncode == 0:
            return WebSmokeResult(
                exit_code=0,
                stdout=stdout,
                stderr=stderr,
            )

        combined = f"{stdout}\n{stderr}".lower()

        if self._looks_like_docker_unavailable(combined):
            error_type = "docker_unavailable"
        elif self._looks_like_missing_image(combined):
            error_type = "image_missing"
        elif self._contains_smoke_result(stdout):
            error_type = "smoke_check_failed"
        else:
            error_type = "execution_error"

        return WebSmokeResult(
            exit_code=completed.returncode,
            stdout=stdout,
            stderr=stderr,
            error_type=error_type,
        )

    def _check_docker(self) -> WebSmokeResult | None:
        try:
            result = subprocess.run(
                ["docker", "info", "--format", "{{.ServerVersion}}"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.health_timeout_seconds,
                check=False,
            )
        except (FileNotFoundError, OSError) as error:
            return self._failure(
                "docker_unavailable",
                f"Docker is unavailable: {error}",
            )
        except subprocess.TimeoutExpired:
            return self._failure(
                "docker_unavailable",
                "Docker Desktop did not respond. Wait for its engine to start.",
            )

        if result.returncode == 0:
            return None

        return self._failure(
            "docker_unavailable",
            (
                "Docker Desktop is unavailable.\n"
                f"{result.stderr or result.stdout}"
            ).strip(),
        )

    def _check_image(self) -> WebSmokeResult | None:
        try:
            result = subprocess.run(
                ["docker", "image", "inspect", self.image_name],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.health_timeout_seconds,
                check=False,
            )
        except (FileNotFoundError, OSError) as error:
            return self._failure(
                "docker_unavailable",
                f"Could not inspect the web executor image: {error}",
            )
        except subprocess.TimeoutExpired:
            return self._failure(
                "docker_unavailable",
                "Docker timed out while checking the web executor image.",
            )

        if result.returncode == 0:
            return None

        return self._failure(
            "image_missing",
            (
                f"Web executor image is missing: {self.image_name}. "
                "Build the web executor image before running browser checks."
            ),
        )

    @staticmethod
    def _contains_smoke_result(stdout: str) -> bool:
        for line in reversed(stdout.splitlines()):
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue

            if isinstance(value, dict) and "success" in value:
                return True

        return False

    @staticmethod
    def _looks_like_docker_unavailable(output: str) -> bool:
        markers = (
            "cannot connect to the docker daemon",
            "failed to connect to the docker api",
            "dockerdesktoplinuxengine",
            "is the docker daemon running",
            "error during connect",
            "open //./pipe/docker",
        )
        return any(marker in output for marker in markers)

    @staticmethod
    def _looks_like_missing_image(output: str) -> bool:
        markers = (
            "unable to find image",
            "no such image",
            "pull access denied",
            "manifest unknown",
        )
        return any(marker in output for marker in markers)

    @staticmethod
    def _remove_container(container_name: str) -> None:
        try:
            subprocess.run(
                ["docker", "rm", "--force", container_name],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
            pass

    @staticmethod
    def _as_text(output: str | bytes | None) -> str:
        if output is None:
            return ""
        if isinstance(output, bytes):
            return output.decode("utf-8", errors="replace")
        return output

    @staticmethod
    def _failure(
        error_type: str,
        message: str,
    ) -> WebSmokeResult:
        return WebSmokeResult(
            exit_code=1,
            stdout="",
            stderr=message,
            error_type=error_type,
        )