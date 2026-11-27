from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from agents.artifact_parser import parse_artifact_response
from ollama_client import generate_response


ALLOWED_EXTENSIONS = {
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
}

IGNORED_DIRECTORIES = {
    ".git",
    "__pycache__",
    "node_modules",
    ".pytest_cache",
    ".venv",
    "venv",
}

MAX_FILE_SIZE = 50_000
MAX_PROJECT_CHARACTERS = 120_000
MAX_RESPONSE_ATTEMPTS = 3
MAX_DIAGNOSTIC_RESPONSE_CHARACTERS = 1_200


@dataclass
class DebuggedFile:
    path: str
    content: str


@dataclass
class DebugResult:
    files: list[DebuggedFile]
    explanation: str


def _diagnostic_response_excerpt(response: str) -> str:
    """Keep a bounded, redacted model-response clue for failed jobs."""
    compact = " ".join(response.split())
    compact = re.sub(
        r'(?i)("(?:api[_-]?key|password|secret|token)"\s*:\s*)"[^"]*"',
        r'\1"[redacted]"',
        compact,
    )
    return compact[:MAX_DIAGNOSTIC_RESPONSE_CHARACTERS]


class DebuggerAgent:
    def __init__(self, model_id: str) -> None:
        self.model_id = model_id

    def debug(
        self,
        requirement: str,
        project_directory: str | Path,
        test_output: str,
    ) -> DebugResult:
        project_path = Path(project_directory).resolve()

        if not project_path.is_dir():
            raise ValueError(
                f"Project directory does not exist: {project_path}"
            )

        project_files = self._read_project_files(project_path)

        if not project_files:
            raise ValueError(
                "No readable project source files were found."
            )

        prompt = self._build_prompt(
            requirement=requirement,
            project_files=project_files,
            test_output=test_output,
        )

        last_error: ValueError | None = None
        last_response_excerpt = ""

        for response_attempt in range(
            1,
            MAX_RESPONSE_ATTEMPTS + 1,
        ):
            response = generate_response(
                prompt=prompt,
                model_id=self.model_id,
                system_prompt=(
                    "You are a software debugging agent. Fix "
                    "application source code only. Tests are protected "
                    "and cannot be changed. Never return empty files. "
                    "For import errors, repair the source module or "
                    "package structure, such as adding a complete "
                    "__init__.py file or correcting source placement. "
                    "Return complete corrected source files as valid "
                    "JSON."
                ),
                response_format="json",
                max_tokens=2400,
                context_size=4096,
                fast_mode=True,
            )

            try:
                return self._parse_response(response)

            except ValueError as error:
                last_error = error
                last_response_excerpt = _diagnostic_response_excerpt(
                    response
                )

                if response_attempt >= MAX_RESPONSE_ATTEMPTS:
                    break

                prompt += self._build_retry_instruction(
                    error=error,
                    next_attempt=response_attempt + 1,
                )

        raise ValueError(
            "Debugger could not produce a safe and valid source-code "
            f"correction after {MAX_RESPONSE_ATTEMPTS} attempts. "
            f"Last error: {last_error}"
            + (
                " Model response excerpt: "
                + last_response_excerpt
                if last_response_excerpt
                else ""
            )
        )

    def apply_fixes(
        self,
        project_directory: str | Path,
        debug_result: DebugResult,
    ) -> list[Path]:
        project_path = Path(project_directory).resolve()

        if not project_path.is_dir():
            raise ValueError(
                f"Project directory does not exist: {project_path}"
            )

        written_files: list[Path] = []

        for debugged_file in debug_result.files:
            relative_path = self._validate_relative_path(
                debugged_file.path
            )

            if self._is_test_file(relative_path):
                raise ValueError(
                    "Debugger attempted to modify a test: "
                    f"{relative_path.as_posix()}"
                )

            destination = project_path.joinpath(
                *relative_path.parts
            ).resolve()

            try:
                destination.relative_to(project_path)
            except ValueError as error:
                raise ValueError(
                    f"Unsafe debugger path: {relative_path}"
                ) from error

            if (
                destination.exists()
                and destination.is_dir()
            ):
                raise ValueError(
                    "Debugger file path is already a directory: "
                    f"{relative_path.as_posix()}"
                )

            destination.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            existing_content: str | None = None

            if destination.exists():
                try:
                    existing_content = destination.read_text(
                        encoding="utf-8"
                    )
                except (UnicodeDecodeError, OSError):
                    existing_content = None

            if existing_content == debugged_file.content:
                continue

            destination.write_text(
                debugged_file.content,
                encoding="utf-8",
            )

            written_files.append(destination)

        return written_files

    def _read_project_files(
        self,
        project_path: Path,
    ) -> dict[str, str]:
        project_files: dict[str, str] = {}
        total_characters = 0

        for file_path in sorted(project_path.rglob("*")):
            if not file_path.is_file():
                continue

            relative_path = file_path.relative_to(project_path)

            if any(
                part.lower() in IGNORED_DIRECTORIES
                for part in relative_path.parts
            ):
                continue

            relative_posix_path = PurePosixPath(
                relative_path.as_posix()
            )

            if self._is_test_file(relative_posix_path):
                continue

            if (
                file_path.suffix.lower()
                not in ALLOWED_EXTENSIONS
            ):
                continue

            try:
                file_size = file_path.stat().st_size
            except OSError:
                continue

            if file_size > MAX_FILE_SIZE:
                continue

            try:
                content = file_path.read_text(
                    encoding="utf-8"
                )
            except (UnicodeDecodeError, OSError):
                continue

            total_characters += len(content)

            if total_characters > MAX_PROJECT_CHARACTERS:
                break

            project_files[
                relative_path.as_posix()
            ] = content

        return project_files

    def _build_prompt(
        self,
        requirement: str,
        project_files: dict[str, str],
        test_output: str,
    ) -> str:
        files_text = "\n\n".join(
            (
                f"FILE: {path}\n"
                f"```text\n{content}\n```"
            )
            for path, content in project_files.items()
        )

        return f"""
Repair the generated project using the original requirement and
execution failure below.

ORIGINAL REQUIREMENT:
{requirement}

CURRENT APPLICATION SOURCE FILES:
{files_text}

TEST AND EXECUTION OUTPUT:
{test_output}

Rules:
1. Diagnose the actual root cause.
2. Correct application source files only.
3. Never modify test files.
4. Never return a file inside a tests directory.
5. Never return test.py, tests.py, test_*.py or *_test.py.
6. Never weaken, delete or bypass tests.
7. Never return empty files.
8. Preserve existing working features.
9. Return complete file contents, not patches.
10. Use only safe relative file paths.
11. Do not include Markdown outside the JSON.
12. Return at least one corrected source file.
13. For import failures, repair the application module or package.
14. You may create a missing __init__.py when required.
15. A new __init__.py must export the required public functions.
16. Do not change imports in protected tests.

Example package correction:

If tests import:

    from calculator import add, subtract, multiply, divide

and implementations exist in:

    calculator/calculator.py

then return:

    calculator/__init__.py

with complete content that imports and exports those functions.

Return exactly this JSON structure:
{{
  "explanation": "Short explanation of the root cause and correction",
  "files": [
    {{
      "path": "relative/path/to/source_file.py",
      "content": "complete corrected file content"
    }}
  ]
}}
""".strip()

    @staticmethod
    def _build_retry_instruction(
        error: ValueError,
        next_attempt: int,
    ) -> str:
        return f"""

IMPORTANT CORRECTION FOR RESPONSE ATTEMPT {next_attempt}:

Your previous correction was rejected.

Reason:
{error}

Return a real source-code correction that addresses the reported
test failure.

Rules:
1. Never modify protected tests.
2. Never return empty source files.
3. Return complete file contents.
4. Ensure the correction changes the failing behavior.
5. Fix imports through application source files.
6. Do not return the same unchanged content.

For example, if tests contain:

    from calculator import add, subtract, multiply, divide

and implementations are located in:

    calculator/calculator.py

then calculator/__init__.py must contain:

    from .calculator import add, subtract, multiply, divide

    __all__ = [
        "add",
        "subtract",
        "multiply",
        "divide",
    ]

Do not return an empty __init__.py.
Return only the required JSON object.
""".rstrip()

    def _parse_response(
        self,
        response: str,
    ) -> DebugResult:
        data, parsed_files = parse_artifact_response(response)

        explanation = data.get("explanation", "")
        if not isinstance(explanation, str):
            raise ValueError(
                "Debugger explanation must be a string."
            )

        corrected_files: list[DebuggedFile] = []
        for parsed_file in parsed_files:
            path = parsed_file.path
            content = parsed_file.content
            relative_path = self._validate_relative_path(path)
            normalized_path = relative_path.as_posix()

            if self._is_test_file(relative_path):
                raise ValueError(
                    "Debugger attempted to modify a test: "
                    f"{normalized_path}"
                )

            if relative_path.suffix.lower() == ".py":
                import ast
                try:
                    ast.parse(content, filename=normalized_path)
                except SyntaxError as error:
                    raise ValueError(
                        f"Debugger returned invalid Python in {normalized_path}: {error}"
                    ) from error

            corrected_files.append(
                DebuggedFile(
                    path=normalized_path,
                    content=content,
                )
            )

        return DebugResult(
            files=corrected_files,
            explanation=explanation.strip(),
        )

    @staticmethod
    def _validate_relative_path(
        path: str,
    ) -> PurePosixPath:
        normalized = path.strip().replace("\\", "/")
        relative_path = PurePosixPath(normalized)

        if not normalized:
            raise ValueError("File path cannot be empty.")

        if relative_path.is_absolute():
            raise ValueError(
                f"Absolute paths are forbidden: {path}"
            )

        if ".." in relative_path.parts:
            raise ValueError(
                f"Parent paths are forbidden: {path}"
            )

        if (
            relative_path.suffix.lower()
            not in ALLOWED_EXTENSIONS
        ):
            raise ValueError(
                f"Unsupported file type: {path}"
            )

        if relative_path.name.lower() == ".env":
            raise ValueError(
                "The debugger cannot create or modify .env."
            )

        return relative_path

    @staticmethod
    def _is_test_file(
        path: PurePosixPath,
    ) -> bool:
        lower_parts = [
            part.lower()
            for part in path.parts
        ]

        filename = path.name.lower()

        return (
            "tests" in lower_parts
            or filename in {"test.py", "tests.py"}
            or filename.startswith("test_")
            or filename.endswith("_test.py")
        )
