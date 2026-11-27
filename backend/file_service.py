from __future__ import annotations

import shutil
from pathlib import Path
from pathlib import PurePosixPath

from execution.project_runtime import detect_project_runtime


READABLE_EXTENSIONS = {
    ".py",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".java",
    ".c",
    ".cpp",
    ".h",
    ".hpp",
    ".cs",
    ".go",
    ".rs",
    ".php",
    ".html",
    ".css",
    ".json",
    ".md",
    ".txt",
    ".yaml",
    ".yml",
    ".toml",
}

IGNORED_DIRECTORIES = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    "node_modules",
    ".venv",
    "venv",
}

MAX_FILE_SIZE = 100_000
MAX_TOTAL_SIZE = 500_000
PREVIEW_EXTENSIONS = {
    ".html",
    ".htm",
    ".css",
    ".js",
    ".mjs",
    ".json",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".webp",
    ".ico",
    ".woff",
    ".woff2",
    ".ttf",
}


LANGUAGE_MAP = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
    ".c": "c",
    ".cpp": "cpp",
    ".h": "cpp",
    ".hpp": "cpp",
    ".cs": "csharp",
    ".go": "go",
    ".rs": "rust",
    ".php": "php",
    ".html": "html",
    ".css": "css",
    ".json": "json",
    ".md": "markdown",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".txt": "plaintext",
}


def language_for_path(file_path: Path) -> str:
    return LANGUAGE_MAP.get(
        file_path.suffix.lower(),
        "plaintext",
    )


def generated_runs_root() -> Path:
    return Path("generated", "runs").resolve()


def has_static_preview(
    project_directory: str | Path | None,
) -> bool:
    if not project_directory:
        return False

    try:
        root = Path(project_directory).resolve(strict=True)
        root.relative_to(generated_runs_root())
        runtime = detect_project_runtime(root)
    except (OSError, ValueError):
        return False

    return (
        runtime.kind == "static_web"
        and (root / "index.html").is_file()
        and not (root / "index.html").is_symlink()
    )


def resolve_preview_file(
    project_directory: str | Path,
    relative_path: str,
) -> Path:
    try:
        root = Path(project_directory).resolve(strict=True)
        root.relative_to(generated_runs_root())
    except (OSError, ValueError) as error:
        raise FileNotFoundError(
            "Preview is unavailable for this project."
        ) from error

    if (
        not relative_path
        or "\x00" in relative_path
        or "\\" in relative_path
        or ":" in relative_path
        or relative_path.startswith("/")
    ):
        raise ValueError("Invalid preview file path.")

    path_parts = relative_path.split("/")
    if any(
        part in {"", ".", ".."} or part.startswith(".")
        for part in path_parts
    ):
        raise ValueError("Invalid preview file path.")

    try:
        runtime = detect_project_runtime(root)
    except (OSError, ValueError) as error:
        raise FileNotFoundError(
            "Preview is unavailable for this project."
        ) from error

    if runtime.kind != "static_web":
        raise FileNotFoundError(
            "Preview is unavailable for this project."
        )

    candidate = root
    for part in path_parts:
        candidate = candidate / part
        if candidate.is_symlink():
            raise ValueError("Invalid preview file path.")

    if candidate.suffix.lower() not in PREVIEW_EXTENSIONS:
        raise ValueError("Unsupported preview file type.")

    try:
        resolved_file = candidate.resolve(strict=True)
        resolved_file.relative_to(root)
    except (OSError, ValueError) as error:
        raise FileNotFoundError(
            "Preview file was not found."
        ) from error

    if not resolved_file.is_file():
        raise FileNotFoundError("Preview file was not found.")

    return resolved_file


def read_generated_files(
    project_directory: str | Path,
) -> list[dict[str, str]]:
    root = Path(project_directory).resolve()

    if not root.exists() or not root.is_dir():
        return []

    generated_files: list[dict[str, str]] = []
    total_size = 0

    for file_path in sorted(root.rglob("*")):
        if not file_path.is_file():
            continue

        relative_path = file_path.relative_to(root)

        if any(
            part.lower() in IGNORED_DIRECTORIES
            for part in relative_path.parts
        ):
            continue

        if (
            file_path.suffix.lower()
            not in READABLE_EXTENSIONS
        ):
            continue

        try:
            file_size = file_path.stat().st_size
        except OSError:
            continue

        if file_size > MAX_FILE_SIZE:
            continue

        total_size += file_size

        if total_size > MAX_TOTAL_SIZE:
            break

        try:
            content = file_path.read_text(
                encoding="utf-8"
            )
        except (UnicodeDecodeError, OSError):
            continue

        generated_files.append(
            {
                "path": relative_path.as_posix(),
                "content": content,
                "language": language_for_path(
                    file_path
                ),
            }
        )

    return generated_files


def create_project_archive(
    job_id: str,
    project_directory: str | Path,
) -> Path:
    project_path = Path(project_directory).resolve()
    runs_root = Path("generated/runs").resolve()

    if not project_path.exists() or not project_path.is_dir():
        raise ValueError(
            "Generated project directory does not exist."
        )

    try:
        project_path.relative_to(runs_root)
    except ValueError as error:
        raise ValueError(
            "Project is outside the generated runs directory."
        ) from error

    downloads_directory = Path(
        "generated/downloads"
    ).resolve()

    downloads_directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    archive_base = downloads_directory / job_id

    archive_path = Path(
        shutil.make_archive(
            base_name=str(archive_base),
            format="zip",
            root_dir=str(project_path),
        )
    )

    return archive_path