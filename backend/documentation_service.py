from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.file_service import (
    read_generated_files,
)


@dataclass(frozen=True)
class DocumentationArtifact:
    filename: str
    project_title: str
    generated_at: str
    languages: list[str]
    file_count: int
    quality_score: int | None
    quality_grade: str | None
    content: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "filename": self.filename,
            "project_title": self.project_title,
            "generated_at": self.generated_at,
            "languages": self.languages,
            "file_count": self.file_count,
            "quality_score": self.quality_score,
            "quality_grade": self.quality_grade,
            "content": self.content,
        }


def _utc_now() -> str:
    return datetime.now(
        timezone.utc
    ).isoformat()


def _project_title(
    prompt: str,
) -> str:
    first_line = next(
        (
            line.strip()
            for line in prompt.splitlines()
            if line.strip()
        ),
        "Generated Project",
    )

    first_line = re.sub(
        r"^(create|build|develop|generate|make)\s+",
        "",
        first_line,
        flags=re.IGNORECASE,
    )

    first_line = first_line.rstrip(
        ".:; "
    )

    if not first_line:
        return "Generated Project"

    if len(first_line) > 80:
        return (
            first_line[:77].rstrip()
            + "..."
        )

    return first_line


def _file_description(
    file_path: str,
) -> str:
    path = Path(file_path)
    name = path.name.lower()
    extension = path.suffix.lower()

    if name == "readme.md":
        return "Project documentation."

    if name in {
        "requirements.txt",
        "pyproject.toml",
        "setup.py",
        "setup.cfg",
    }:
        return (
            "Python dependency or project "
            "configuration."
        )

    if name == "package.json":
        return (
            "JavaScript project metadata, "
            "scripts and dependencies."
        )

    if name in {
        "dockerfile",
        "docker-compose.yml",
        "docker-compose.yaml",
    }:
        return (
            "Container configuration."
        )

    if (
        "test" in name
        or "tests" in path.parts
    ):
        return "Automated test file."

    if name in {
        "main.py",
        "app.py",
        "server.py",
        "index.js",
        "index.ts",
        "main.ts",
        "main.tsx",
        "app.tsx",
    }:
        return (
            "Primary application entry point."
        )

    descriptions = {
        ".py": "Python source module.",
        ".js": "JavaScript source module.",
        ".jsx": "React JavaScript component.",
        ".ts": "TypeScript source module.",
        ".tsx": "React TypeScript component.",
        ".java": "Java source file.",
        ".go": "Go source file.",
        ".rs": "Rust source file.",
        ".c": "C source file.",
        ".cpp": "C++ source file.",
        ".cs": "C# source file.",
        ".php": "PHP source file.",
        ".html": "HTML user-interface file.",
        ".css": "Stylesheet.",
        ".json": "JSON configuration or data file.",
        ".toml": "TOML configuration file.",
        ".yaml": "YAML configuration file.",
        ".yml": "YAML configuration file.",
        ".md": "Markdown documentation.",
        ".txt": "Plain-text resource.",
    }

    return descriptions.get(
        extension,
        "Project file.",
    )


def _detect_languages(
    files: list[dict[str, str]],
) -> list[str]:
    ignored = {
        "",
        "plaintext",
        "markdown",
        "json",
        "yaml",
        "toml",
    }

    languages = {
        str(file.get("language", "")).strip()
        for file in files
        if str(
            file.get(
                "language",
                "",
            )
        ).strip().lower()
        not in ignored
    }

    return sorted(languages)


def _find_entry_point(
    files: list[dict[str, str]],
) -> str | None:
    preferred_names = (
        "main.py",
        "app.py",
        "server.py",
        "index.py",
        "main.js",
        "index.js",
        "main.ts",
        "index.ts",
    )

    paths = [
        str(file.get("path", ""))
        for file in files
    ]

    for preferred_name in preferred_names:
        for file_path in paths:
            if (
                Path(file_path).name.lower()
                == preferred_name
            ):
                return file_path

    return None


def _setup_commands(
    files: list[dict[str, str]],
    languages: list[str],
) -> list[str]:
    paths = {
        str(file.get("path", "")).lower()
        for file in files
    }

    commands: list[str] = []

    if "requirements.txt" in paths:
        commands.append(
            "python -m pip install -r requirements.txt"
        )

    elif "pyproject.toml" in paths:
        commands.append(
            "python -m pip install ."
        )

    elif "python" in languages:
        commands.append(
            "python -m pip install pytest"
        )

    if "package.json" in paths:
        commands.append("npm install")

    if not commands:
        commands.append(
            "No external dependency installation "
            "was detected."
        )

    return commands


def _run_commands(
    files: list[dict[str, str]],
    languages: list[str],
) -> list[str]:
    paths = {
        str(file.get("path", "")).lower()
        for file in files
    }

    entry_point = _find_entry_point(
        files
    )

    commands: list[str] = []

    if (
        entry_point
        and entry_point.lower().endswith(
            ".py"
        )
    ):
        commands.append(
            f"python {entry_point}"
        )

    elif "package.json" in paths:
        commands.append("npm run dev")

    elif "java" in languages:
        commands.append(
            "Compile and run the Java entry class."
        )

    elif "go" in languages:
        commands.append("go run .")

    elif "rust" in languages:
        commands.append("cargo run")

    else:
        commands.append(
            "Open the project in the appropriate "
            "runtime or development environment."
        )

    return commands


def _test_commands(
    files: list[dict[str, str]],
    languages: list[str],
) -> list[str]:
    paths = [
        str(file.get("path", "")).lower()
        for file in files
    ]

    has_tests = any(
        path.startswith("tests/")
        or Path(path).name.startswith(
            "test_"
        )
        or Path(path).name.endswith(
            "_test.py"
        )
        for path in paths
    )

    commands: list[str] = []

    if (
        has_tests
        and "python" in languages
    ):
        commands.append(
            "python -m pytest -q"
        )

    if "package.json" in paths:
        commands.append("npm test")

    if not commands:
        commands.append(
            "No automated test command was "
            "detected."
        )

    return commands


def _code_block(
    commands: list[str],
) -> list[str]:
    return [
        "```text",
        *commands,
        "```",
    ]


def generate_project_documentation(
    project: dict[str, Any],
    project_directory: str | Path,
    quality_report: (
        dict[str, Any] | None
    ) = None,
) -> DocumentationArtifact:
    root = Path(
        project_directory
    ).resolve()

    if not root.is_dir():
        raise ValueError(
            "Generated project directory "
            "does not exist."
        )

    files = read_generated_files(
        root
    )

    if not files:
        raise ValueError(
            "No readable project files were found."
        )

    prompt = str(
        project.get(
            "prompt",
            "",
        )
    ).strip()

    title = _project_title(
        prompt
    )

    languages = _detect_languages(
        files
    )

    setup_commands = _setup_commands(
        files,
        languages,
    )

    run_commands = _run_commands(
        files,
        languages,
    )

    test_commands = _test_commands(
        files,
        languages,
    )

    selected_model = (
        project.get(
            "selected_model_name"
        )
        or project.get(
            "selected_model"
        )
        or "Not recorded"
    )

    execution_mode = (
        project.get(
            "execution_mode"
        )
        or project.get(
            "requested_execution_mode"
        )
        or "Not recorded"
    )

    success = project.get(
        "success"
    )

    verification_status = (
        "Verified successfully"
        if success is True
        else (
            "Verification failed"
            if success is False
            else "Not yet verified"
        )
    )

    quality_score: int | None = None
    quality_grade: str | None = None

    if quality_report:
        raw_score = quality_report.get(
            "score"
        )

        if raw_score is not None:
            quality_score = int(
                raw_score
            )

        raw_grade = quality_report.get(
            "grade"
        )

        if raw_grade is not None:
            quality_grade = str(
                raw_grade
            )

    source_files = [
        file
        for file in files
        if not (
            str(
                file.get(
                    "path",
                    "",
                )
            ).lower().startswith(
                "tests/"
            )
            or Path(
                str(
                    file.get(
                        "path",
                        "",
                    )
                )
            ).name.startswith(
                "test_"
            )
        )
    ]

    test_files = [
        file
        for file in files
        if file not in source_files
    ]

    lines: list[str] = [
        f"# {title}",
        "",
        (
            "> Documentation generated locally by "
            "the Multi-Model Coding Agent."
        ),
        "",
        "## Overview",
        "",
        (
            prompt
            if prompt
            else (
                "No original project requirement "
                "was recorded."
            )
        ),
        "",
        "## Generation Summary",
        "",
        "| Item | Value |",
        "| --- | --- |",
        (
            f"| Status | "
            f"{project.get('status', 'unknown')} |"
        ),
        (
            f"| Verification | "
            f"{verification_status} |"
        ),
        (
            f"| Selected model | "
            f"{selected_model} |"
        ),
        (
            f"| Execution mode | "
            f"{execution_mode} |"
        ),
        (
            f"| Application files | "
            f"{len(source_files)} |"
        ),
        (
            f"| Test files | "
            f"{len(test_files)} |"
        ),
        "",
        "## Technology",
        "",
    ]

    if languages:
        lines.extend(
            [
                "Detected programming languages:",
                "",
                *[
                    f"- {language}"
                    for language in languages
                ],
            ]
        )
    else:
        lines.append(
            "- No primary programming language "
            "was detected."
        )

    lines.extend(
        [
            "",
            "## Architecture",
            "",
            (
                "The project was created by a "
                "multi-model coding workflow:"
            ),
            "",
            "1. Requirement analysis",
            "2. Model routing",
            "3. Parallel candidate generation",
            "4. Candidate validation and selection",
            "5. Automated test generation",
            "6. Static validation",
            "7. Isolated Docker execution",
            "8. Debugging and repair when required",
            "",
            "## Project Structure",
            "",
        ]
    )

    for file in files:
        file_path = str(
            file.get(
                "path",
                "",
            )
        )

        lines.append(
            f"- `{file_path}`"
        )

    lines.extend(
        [
            "",
            "## File Descriptions",
            "",
            "| File | Purpose |",
            "| --- | --- |",
        ]
    )

    for file in files:
        file_path = str(
            file.get(
                "path",
                "",
            )
        )

        description = _file_description(
            file_path
        )

        lines.append(
            f"| `{file_path}` | {description} |"
        )

    lines.extend(
        [
            "",
            "## Setup",
            "",
            *_code_block(
                setup_commands
            ),
            "",
            "## Run",
            "",
            *_code_block(
                run_commands
            ),
            "",
            "## Testing",
            "",
            *_code_block(
                test_commands
            ),
            "",
        ]
    )

    implementation_steps = (
        project.get(
            "implementation_steps",
            [],
        )
        or []
    )

    if implementation_steps:
        lines.extend(
            [
                "## Implementation Plan",
                "",
            ]
        )

        for index, step in enumerate(
            implementation_steps,
            start=1,
        ):
            normalized_step = re.sub(
                r"^\s*\d+[\.\)]\s*",
                "",
                str(step).strip(),
            )

            lines.append(
                f"{index}. {normalized_step}"
            )

        lines.append("")

    lines.extend(
        [
            "## Quality Report",
            "",
        ]
    )

    if quality_score is not None:
        lines.extend(
            [
                (
                    f"- Score: "
                    f"**{quality_score}/100**"
                ),
                (
                    f"- Grade: "
                    f"**{quality_grade or 'Not available'}**"
                ),
            ]
        )
    else:
        lines.append(
            "- Quality analysis was not available."
        )

    debugger_attempts = int(
        project.get(
            "debugger_attempts",
            0,
        )
        or 0
    )

    repair_attempts = int(
        project.get(
            "test_repair_attempts",
            0,
        )
        or 0
    )

    lines.extend(
        [
            "",
            "## Validation Information",
            "",
            (
                f"- Debugger attempts: "
                f"{debugger_attempts}"
            ),
            (
                f"- Test repair attempts: "
                f"{repair_attempts}"
            ),
            (
                "- Generated code should still be "
                "reviewed before production use."
            ),
            "",
        ]
    )

    content = "\n".join(
        lines
    ).rstrip() + "\n"

    return DocumentationArtifact(
        filename="README.md",
        project_title=title,
        generated_at=_utc_now(),
        languages=languages,
        file_count=len(files),
        quality_score=quality_score,
        quality_grade=quality_grade,
        content=content,
    )


def save_documentation_file(
    job_id: str,
    artifact: DocumentationArtifact,
) -> Path:
    if not re.fullmatch(
        r"[A-Za-z0-9_-]{1,100}",
        job_id,
    ):
        raise ValueError(
            "Project job ID contains invalid "
            "characters."
        )

    output_directory = Path(
        "generated/documentation"
    ).resolve()

    output_directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    output_path = (
        output_directory
        / f"{job_id}-README.md"
    )

    output_path.write_text(
        artifact.content,
        encoding="utf-8",
    )

    return output_path