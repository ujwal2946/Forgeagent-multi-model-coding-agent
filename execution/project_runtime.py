from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Iterable, Literal


RuntimeKind = Literal[
    "python",
    "static_web",
    "unsupported",
]

IGNORED_PARTS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".forgeagent",
    "tests",
}


@dataclass(frozen=True)
class ProjectRuntime:
    kind: RuntimeKind
    entry_point: str | None
    reason: str


def detect_runtime_from_paths(
    paths: Iterable[str],
) -> ProjectRuntime:
    """
    Classify application files without executing their contents.

    This selects a verification workflow; it does not verify the
    application or establish that its behavior is correct.
    """
    source_paths: set[str] = set()

    for raw_path in paths:
        if not isinstance(raw_path, str):
            raise ValueError(
                "Project file paths must be strings."
            )

        normalized = raw_path.replace("\\", "/")
        path = PurePosixPath(normalized)

        if (
            path.is_absolute()
            or ".." in path.parts
            or ":" in normalized
        ):
            raise ValueError(
                f"Unsafe project path: {raw_path}"
            )

        if any(
            part.casefold() in IGNORED_PARTS
            for part in path.parts
        ):
            continue

        if (
            path.name.startswith("test_")
            or path.name.endswith("_test.py")
        ):
            continue

        if path.name in {
            "test.py",
            "tests.py",
            "conftest.py",
        }:
            continue

        source_paths.add(path.as_posix())

    if not source_paths:
        return ProjectRuntime(
            kind="unsupported",
            entry_point=None,
            reason="No application files found.",
        )

    suffixes = {
        PurePosixPath(path).suffix.lower()
        for path in source_paths
    }

    names = {
        PurePosixPath(path).name.lower()
        for path in source_paths
    }

    python = ".py" in suffixes
    html = bool(suffixes & {".html", ".htm"})

    needs_build = bool(
        suffixes & {
            ".jsx",
            ".tsx",
            ".ts",
            ".vue",
            ".svelte",
        }
        or names & {
            "package.json",
            "deno.json",
            "deno.jsonc",
        }
    )

    other_languages = bool(
        suffixes & {
            ".java",
            ".go",
            ".rs",
            ".php",
            ".rb",
            ".cs",
            ".cpp",
            ".c",
        }
    )

    if python and (
        html or needs_build or other_languages
    ):
        return ProjectRuntime(
            kind="unsupported",
            entry_point=None,
            reason=(
                "Mixed-runtime project: it needs a combined "
                "verification workflow."
            ),
        )

    if needs_build:
        return ProjectRuntime(
            kind="unsupported",
            entry_point=None,
            reason=(
                "This project requires a JavaScript/TypeScript "
                "build or server. The static-page verifier "
                "cannot verify it."
            ),
        )

    if other_languages:
        return ProjectRuntime(
            kind="unsupported",
            entry_point=None,
            reason=(
                "The project contains a language without "
                "a configured executor."
            ),
        )

    if python:
        return ProjectRuntime(
            kind="python",
            entry_point=(
                "main.py"
                if "main.py" in source_paths
                else None
            ),
            reason=(
                "Use the existing Python pytest/Docker "
                "verification workflow."
            ),
        )

    if html:
        if "index.html" not in source_paths:
            return ProjectRuntime(
                kind="unsupported",
                entry_point=None,
                reason=(
                    "Static web projects need a root "
                    "index.html entry point."
                ),
            )

        return ProjectRuntime(
            kind="static_web",
            entry_point="index.html",
            reason=(
                "Static HTML/CSS/JavaScript candidate. "
                "Browser verification is required."
            ),
        )

    return ProjectRuntime(
        kind="unsupported",
        entry_point=None,
        reason=(
            "No supported Python application or root "
            "index.html was found."
        ),
    )


def detect_project_runtime(
    project_directory: str | Path,
) -> ProjectRuntime:
    root = Path(project_directory).resolve()

    if not root.is_dir():
        raise ValueError(
            f"Project directory does not exist: {root}"
        )

    paths: list[str] = []

    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)

        if any(
            part.casefold() in IGNORED_PARTS
            for part in relative.parts
        ):
            continue

        if path.is_symlink():
            raise ValueError(
                "Symlinks are not permitted in projects: "
                f"{relative}"
            )

        if not path.is_file():
            continue

        try:
            path.resolve().relative_to(root)
        except ValueError as error:
            raise ValueError(
                f"Project file escapes its directory: {relative}"
            ) from error

        paths.append(relative.as_posix())

    return detect_runtime_from_paths(paths)