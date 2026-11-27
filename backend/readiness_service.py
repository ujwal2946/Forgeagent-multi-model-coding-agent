from __future__ import annotations

import platform
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from backend.database import (
    initialize_database,
)
from config import OLLAMA_BASE_URL


DOCKER_EXECUTOR_IMAGE = (
    "coding-agent-python-executor:1.0"
)


@dataclass(frozen=True)
class ReadinessCheck:
    name: str
    status: str
    required: bool
    message: str
    details: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _check_ollama() -> ReadinessCheck:
    try:
        response = requests.get(
            f"{OLLAMA_BASE_URL}/api/tags",
            timeout=5,
        )

        response.raise_for_status()

        data = response.json()
        raw_models = data.get(
            "models",
            [],
        )

        models = sorted(
            {
                str(
                    model.get(
                        "name",
                        "",
                    )
                ).strip()
                for model in raw_models
                if isinstance(
                    model,
                    dict,
                )
                and str(
                    model.get(
                        "name",
                        "",
                    )
                ).strip()
            }
        )

        if not models:
            return ReadinessCheck(
                name="ollama",
                status="error",
                required=True,
                message=(
                    "Ollama is running, but no "
                    "models are installed."
                ),
                details={
                    "base_url": (
                        OLLAMA_BASE_URL
                    ),
                    "installed_models": [],
                    "model_count": 0,
                },
            )

        return ReadinessCheck(
            name="ollama",
            status="ready",
            required=True,
            message=(
                f"Ollama is running with "
                f"{len(models)} installed model(s)."
            ),
            details={
                "base_url": OLLAMA_BASE_URL,
                "installed_models": models,
                "model_count": len(models),
            },
        )

    except requests.ConnectionError:
        return ReadinessCheck(
            name="ollama",
            status="error",
            required=True,
            message=(
                "Cannot connect to Ollama. "
                "Start the Ollama application."
            ),
            details={
                "base_url": OLLAMA_BASE_URL,
                "installed_models": [],
                "model_count": 0,
            },
        )

    except requests.Timeout:
        return ReadinessCheck(
            name="ollama",
            status="error",
            required=True,
            message=(
                "Ollama did not respond within "
                "five seconds."
            ),
            details={
                "base_url": OLLAMA_BASE_URL,
                "installed_models": [],
                "model_count": 0,
            },
        )

    except (
        requests.RequestException,
        ValueError,
        TypeError,
    ) as error:
        return ReadinessCheck(
            name="ollama",
            status="error",
            required=True,
            message=(
                "Ollama readiness check failed."
            ),
            details={
                "base_url": OLLAMA_BASE_URL,
                "error": str(error),
            },
        )


def _run_command(
    command: list[str],
    timeout: int = 10,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        creationflags=(
            subprocess.CREATE_NO_WINDOW
            if platform.system() == "Windows"
            else 0
        ),
    )


def _check_docker() -> ReadinessCheck:
    docker_path = shutil.which(
        "docker"
    )

    if not docker_path:
        return ReadinessCheck(
            name="docker",
            status="error",
            required=True,
            message=(
                "Docker command was not found."
            ),
            details={
                "docker_path": None,
            },
        )

    try:
        result = _run_command(
            [
                docker_path,
                "info",
                "--format",
                "{{.ServerVersion}}",
            ]
        )

    except subprocess.TimeoutExpired:
        return ReadinessCheck(
            name="docker",
            status="error",
            required=True,
            message=(
                "Docker did not respond within "
                "the timeout."
            ),
            details={
                "docker_path": docker_path,
            },
        )

    except OSError as error:
        return ReadinessCheck(
            name="docker",
            status="error",
            required=True,
            message=(
                "Docker could not be executed."
            ),
            details={
                "docker_path": docker_path,
                "error": str(error),
            },
        )

    if result.returncode != 0:
        error_message = (
            result.stderr.strip()
            or result.stdout.strip()
            or "Docker daemon is unavailable."
        )

        return ReadinessCheck(
            name="docker",
            status="error",
            required=True,
            message=(
                "Docker Desktop is installed, "
                "but its daemon is not ready."
            ),
            details={
                "docker_path": docker_path,
                "error": error_message,
            },
        )

    return ReadinessCheck(
        name="docker",
        status="ready",
        required=True,
        message=(
            "Docker daemon is running."
        ),
        details={
            "docker_path": docker_path,
            "server_version": (
                result.stdout.strip()
            ),
        },
    )


def _check_executor_image() -> ReadinessCheck:
    docker_path = shutil.which(
        "docker"
    )

    if not docker_path:
        return ReadinessCheck(
            name="executor_image",
            status="error",
            required=True,
            message=(
                "Docker is unavailable, so the "
                "executor image cannot be checked."
            ),
            details={
                "image": (
                    DOCKER_EXECUTOR_IMAGE
                ),
            },
        )

    try:
        result = _run_command(
            [
                docker_path,
                "image",
                "inspect",
                DOCKER_EXECUTOR_IMAGE,
                "--format",
                "{{.Id}}",
            ]
        )

    except subprocess.TimeoutExpired:
        return ReadinessCheck(
            name="executor_image",
            status="error",
            required=True,
            message=(
                "Executor image inspection timed "
                "out."
            ),
            details={
                "image": (
                    DOCKER_EXECUTOR_IMAGE
                ),
            },
        )

    except OSError as error:
        return ReadinessCheck(
            name="executor_image",
            status="error",
            required=True,
            message=(
                "Executor image could not be "
                "inspected."
            ),
            details={
                "image": (
                    DOCKER_EXECUTOR_IMAGE
                ),
                "error": str(error),
            },
        )

    if result.returncode != 0:
        return ReadinessCheck(
            name="executor_image",
            status="error",
            required=True,
            message=(
                "The coding-agent Docker executor "
                "image is missing."
            ),
            details={
                "image": (
                    DOCKER_EXECUTOR_IMAGE
                ),
                "error": (
                    result.stderr.strip()
                    or result.stdout.strip()
                ),
            },
        )

    return ReadinessCheck(
        name="executor_image",
        status="ready",
        required=True,
        message=(
            "The coding-agent executor image "
            "is available."
        ),
        details={
            "image": DOCKER_EXECUTOR_IMAGE,
            "image_id": (
                result.stdout.strip()
            ),
        },
    )


def _check_database() -> ReadinessCheck:
    try:
        initialize_database()

        return ReadinessCheck(
            name="database",
            status="ready",
            required=True,
            message=(
                "SQLite database is available."
            ),
            details={
                "database_type": "SQLite",
            },
        )

    except Exception as error:
        return ReadinessCheck(
            name="database",
            status="error",
            required=True,
            message=(
                "SQLite database initialization "
                "failed."
            ),
            details={
                "database_type": "SQLite",
                "error": str(error),
            },
        )


def _check_generated_directory() -> ReadinessCheck:
    generated_directory = Path(
        "generated/runs"
    ).resolve()

    try:
        generated_directory.mkdir(
            parents=True,
            exist_ok=True,
        )

        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix="readiness-",
            suffix=".tmp",
            dir=generated_directory,
            delete=True,
        ) as temporary_file:
            temporary_file.write(
                "readiness"
            )

            temporary_file.flush()

        return ReadinessCheck(
            name="generated_directory",
            status="ready",
            required=True,
            message=(
                "Generated project directory is "
                "writable."
            ),
            details={
                "path": str(
                    generated_directory
                ),
            },
        )

    except OSError as error:
        return ReadinessCheck(
            name="generated_directory",
            status="error",
            required=True,
            message=(
                "Generated project directory is "
                "not writable."
            ),
            details={
                "path": str(
                    generated_directory
                ),
                "error": str(error),
            },
        )


def _check_python() -> ReadinessCheck:
    version = platform.python_version()

    is_supported = (
        sys.version_info
        >= (3, 11)
    )

    return ReadinessCheck(
        name="python",
        status=(
            "ready"
            if is_supported
            else "warning"
        ),
        required=False,
        message=(
            f"Python {version} is active."
            if is_supported
            else (
                f"Python {version} is active, but "
                "Python 3.11 or newer is recommended."
            )
        ),
        details={
            "version": version,
            "executable": sys.executable,
            "platform": platform.platform(),
        },
    )


def check_system_readiness() -> dict[str, Any]:
    checks = [
        _check_python(),
        _check_ollama(),
        _check_docker(),
        _check_executor_image(),
        _check_database(),
        _check_generated_directory(),
    ]

    required_checks = [
        check
        for check in checks
        if check.required
    ]

    ready = all(
        check.status == "ready"
        for check in required_checks
    )

    error_count = sum(
        1
        for check in checks
        if check.status == "error"
    )

    warning_count = sum(
        1
        for check in checks
        if check.status == "warning"
    )

    ollama_check = next(
        (
            check
            for check in checks
            if check.name == "ollama"
        ),
        None,
    )

    installed_models = (
        ollama_check.details.get(
            "installed_models",
            [],
        )
        if ollama_check
        else []
    )

    return {
        "ready": ready,
        "status": (
            "ready"
            if ready
            else "not_ready"
        ),
        "checked_at": (
            datetime.now(
                timezone.utc
            ).isoformat()
        ),
        "error_count": error_count,
        "warning_count": warning_count,
        "installed_model_count": len(
            installed_models
        ),
        "installed_models": (
            installed_models
        ),
        "checks": [
            check.to_dict()
            for check in checks
        ],
    }