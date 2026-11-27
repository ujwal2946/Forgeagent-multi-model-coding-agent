import ast
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ValidationIssue:
    file_path: str
    line: int
    column: int
    message: str
    source_line: str


@dataclass(frozen=True)
class ValidationResult:
    valid: bool
    checked_files: list[str]
    issues: list[ValidationIssue]


def validate_python_source(
    file_path: Path,
    project_root: Path,
) -> ValidationIssue | None:
    try:
        source = file_path.read_text(
            encoding="utf-8"
        )
    except (OSError, UnicodeDecodeError) as error:
        return ValidationIssue(
            file_path=file_path.relative_to(
                project_root
            ).as_posix(),
            line=0,
            column=0,
            message=f"Could not read file: {error}",
            source_line="",
        )

    try:
        ast.parse(
            source,
            filename=str(file_path),
        )
        return None

    except SyntaxError as error:
        return ValidationIssue(
            file_path=file_path.relative_to(
                project_root
            ).as_posix(),
            line=error.lineno or 0,
            column=error.offset or 0,
            message=error.msg,
            source_line=(
                error.text.strip()
                if error.text
                else ""
            ),
        )


def validate_project(
    project_directory: str,
) -> ValidationResult:
    root = Path(project_directory).resolve()

    if not root.exists():
        raise ValueError(
            f"Project directory does not exist: {root}"
        )

    if not root.is_dir():
        raise ValueError(
            f"Project path is not a directory: {root}"
        )

    checked_files: list[str] = []
    issues: list[ValidationIssue] = []

    python_files = sorted(root.rglob("*.py"))

    if not python_files:
        raise ValueError(
            "No Python files were found for validation."
        )

    for file_path in python_files:
        relative_path = file_path.relative_to(
            root
        ).as_posix()

        checked_files.append(relative_path)

        issue = validate_python_source(
            file_path=file_path,
            project_root=root,
        )

        if issue is not None:
            issues.append(issue)

    return ValidationResult(
        valid=not issues,
        checked_files=checked_files,
        issues=issues,
    )