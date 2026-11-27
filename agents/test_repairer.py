from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from agents.artifact_parser import parse_artifact_response
from agents.coder import GeneratedFile
from agents.tester import (
    TestArtifact,
    TestFile,
    _validate_artifact,
)
from ollama_client import generate_response


MAX_FILE_SIZE = 100_000
MAX_PROJECT_CHARACTERS = 200_000
MAX_RESPONSE_ATTEMPTS = 3

IGNORED_DIRECTORIES = {
    ".git",
    "__pycache__",
    "node_modules",
    ".pytest_cache",
    ".venv",
    "venv",
}


@dataclass(frozen=True)
class RepairedTestFile:
    path: str
    content: str


@dataclass(frozen=True)
class TestRepairResult:
    files: list[RepairedTestFile]
    explanation: str


class TestRepairAgent:
    def __init__(self, model_id: str) -> None:
        self.model_id = model_id

    def repair(
        self,
        requirement: str,
        project_directory: str | Path,
        test_output: str,
    ) -> TestRepairResult:
        project_path = Path(project_directory).resolve()

        if not project_path.is_dir():
            raise ValueError(
                "Project directory does not exist: "
                f"{project_path}"
            )

        source_files = self._read_files(
            project_path=project_path,
            include_tests=False,
        )

        test_files = self._read_files(
            project_path=project_path,
            include_tests=True,
        )

        if not source_files:
            raise ValueError(
                "No application source files were found."
            )

        if not test_files:
            raise ValueError(
                "No test files were found."
            )

        prompt = self._build_prompt(
            requirement=requirement,
            source_files=source_files,
            test_files=test_files,
            test_output=test_output,
        )

        last_error: ValueError | None = None

        for attempt in range(
            1,
            MAX_RESPONSE_ATTEMPTS + 1,
        ):
            response = generate_response(
                prompt=prompt,
                model_id=self.model_id,
                system_prompt=(
                    "You repair pytest tests only. "
                    "Never modify application source. "
                    "Tests must enforce the original requirement. "
                    "Interactive input must always be mocked. "
                    "Return complete corrected tests as valid JSON."
                ),
                response_format="json",
                max_tokens=1800,
                context_size=4096,
                fast_mode=True,
            )

            try:
                return self._parse_response(
                    response=response,
                    current_tests=test_files,
                    requirement=requirement,
                    source_files=source_files,
                )

            except ValueError as error:
                last_error = error

                if attempt >= MAX_RESPONSE_ATTEMPTS:
                    break

                prompt += f"""

RESPONSE ATTEMPT {attempt} WAS REJECTED:
{error}

Return a different complete correction.
Do not return application source.
Do not return unchanged tests.
If the application calls input(), mock builtins.input before calling it.
"""

        raise ValueError(
            "Test repair agent could not produce a safe correction "
            f"after {MAX_RESPONSE_ATTEMPTS} attempts. "
            f"Last error: {last_error}"
        )

    def apply_repairs(
        self,
        project_directory: str | Path,
        repair_result: TestRepairResult,
    ) -> list[Path]:
        project_path = Path(project_directory).resolve()

        if not project_path.is_dir():
            raise ValueError(
                "Project directory does not exist: "
                f"{project_path}"
            )

        written_files: list[Path] = []

        for repaired_file in repair_result.files:
            relative_path = self._validate_test_path(
                repaired_file.path
            )

            destination = project_path.joinpath(
                *relative_path.parts
            ).resolve()

            try:
                destination.relative_to(project_path)

            except ValueError as error:
                raise ValueError(
                    "Unsafe repaired test path: "
                    f"{relative_path}"
                ) from error

            if (
                destination.exists()
                and destination.is_dir()
            ):
                raise ValueError(
                    "Repaired test path is a directory: "
                    f"{relative_path}"
                )

            existing_content: str | None = None

            if destination.exists():
                existing_content = destination.read_text(
                    encoding="utf-8"
                )

            normalized_existing = (
                existing_content
                .replace("\r\n", "\n")
                .strip()
                if existing_content is not None
                else None
            )

            normalized_repaired = (
                repaired_file.content
                .replace("\r\n", "\n")
                .strip()
            )

            if normalized_existing == normalized_repaired:
                raise ValueError(
                    "Test repair agent returned an unchanged test: "
                    f"{relative_path.as_posix()}"
                )

            destination.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            destination.write_text(
                normalized_repaired + "\n",
                encoding="utf-8",
            )

            written_files.append(destination)

        if not written_files:
            raise ValueError(
                "Test repair agent did not apply corrections."
            )

        return written_files

    def _create_deterministic_repair(
        self,
        requirement: str,
        source_files: dict[str, str],
        test_files: dict[str, str],
        test_output: str,
    ) -> TestRepairResult | None:
        normalized_requirement = requirement.lower()

        is_even_odd_project = (
            "even" in normalized_requirement
            and "odd" in normalized_requirement
        )

        if not is_even_odd_project:
            return None

        function_location = self._find_function(
            source_files=source_files,
            function_name="is_even_or_odd",
        )

        if function_location is not None:
            module_name = self._module_name(
                function_location
            )

            content = self._function_even_odd_tests(
                module_name
            )

            return TestRepairResult(
                files=[
                    RepairedTestFile(
                        path=path,
                        content=content,
                    )
                    for path in test_files
                ],
                explanation=(
                    "Replaced generated tests with deterministic "
                    "parity tests for the existing "
                    "is_even_or_odd function."
                ),
            )

        main_location = self._find_function(
            source_files=source_files,
            function_name="main",
        )

        if (
            main_location is not None
            and self._source_calls_input(
                source_files[main_location]
            )
        ):
            module_name = self._module_name(
                main_location
            )

            content = self._interactive_even_odd_tests(
                module_name
            )

            return TestRepairResult(
                files=[
                    RepairedTestFile(
                        path=path,
                        content=content,
                    )
                    for path in test_files
                ],
                explanation=(
                    "The original tests called an interactive main "
                    "function without providing stdin. They were "
                    "replaced with deterministic pytest cases that "
                    "mock builtins.input."
                ),
            )

        normalized_output = test_output.lower()

        if (
            "reading from stdin" in normalized_output
            or "dontreadfrominput" in normalized_output
        ):
            raise ValueError(
                "The tests attempted to read stdin, but no "
                "interactive entry point could be identified."
            )

        return None

    @staticmethod
    def _module_name(file_path: str) -> str:
        return (
            file_path
            .removesuffix(".py")
            .replace("\\", ".")
            .replace("/", ".")
        )

    @staticmethod
    def _find_function(
        source_files: dict[str, str],
        function_name: str,
    ) -> str | None:
        for file_path, content in source_files.items():
            if not file_path.lower().endswith(".py"):
                continue

            try:
                tree = ast.parse(
                    content,
                    filename=file_path,
                )

            except SyntaxError:
                continue

            for node in ast.walk(tree):
                if (
                    isinstance(
                        node,
                        (
                            ast.FunctionDef,
                            ast.AsyncFunctionDef,
                        ),
                    )
                    and node.name == function_name
                ):
                    return file_path

        return None

    @staticmethod
    def _source_calls_input(content: str) -> bool:
        try:
            tree = ast.parse(content)

        except SyntaxError:
            return "input(" in content

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue

            if (
                isinstance(node.func, ast.Name)
                and node.func.id == "input"
            ):
                return True

        return False

    @staticmethod
    def _function_even_odd_tests(
        module_name: str,
    ) -> str:
        return f'''import pytest

from {module_name} import is_even_or_odd


@pytest.mark.parametrize(
    "number, expected",
    [
        (0, "even"),
        (1, "odd"),
        (2, "even"),
        (3, "odd"),
        (-1, "odd"),
        (-2, "even"),
        (-3, "odd"),
        (-4, "even"),
        (100, "even"),
        (-100, "even"),
    ],
)
def test_is_even_or_odd(number, expected, capsys):
    result = is_even_or_odd(number)
    output = capsys.readouterr().out.strip().lower()

    if result is None:
        actual = output
    else:
        actual = str(result).strip().lower()

    assert expected in actual
'''

    @staticmethod
    def _interactive_even_odd_tests(
        module_name: str,
    ) -> str:
        return f'''import pytest

from {module_name} import main


@pytest.mark.parametrize(
    "user_input, expected",
    [
        ("0", "even"),
        ("1", "odd"),
        ("2", "even"),
        ("3", "odd"),
        ("-1", "odd"),
        ("-2", "even"),
        ("-3", "odd"),
        ("-4", "even"),
        ("100", "even"),
        ("-100", "even"),
    ],
)
def test_main_even_or_odd(
    user_input,
    expected,
    monkeypatch,
    capsys,
):
    monkeypatch.setattr(
        "builtins.input",
        lambda _prompt: user_input,
    )

    main()

    output = (
        capsys
        .readouterr()
        .out
        .strip()
        .lower()
    )

    assert expected in output
'''

    def _read_files(
        self,
        project_path: Path,
        include_tests: bool,
    ) -> dict[str, str]:
        files: dict[str, str] = {}
        total_characters = 0

        for file_path in sorted(
            project_path.rglob("*.py")
        ):
            if not file_path.is_file():
                continue

            relative_path = file_path.relative_to(
                project_path
            )

            if any(
                part.lower() in IGNORED_DIRECTORIES
                for part in relative_path.parts
            ):
                continue

            posix_path = PurePosixPath(
                relative_path.as_posix()
            )

            is_test = self._is_test_file(
                posix_path
            )

            if include_tests and not is_test:
                continue

            if not include_tests and is_test:
                continue

            try:
                if (
                    file_path.stat().st_size
                    > MAX_FILE_SIZE
                ):
                    continue

                content = file_path.read_text(
                    encoding="utf-8"
                )

            except (
                UnicodeDecodeError,
                OSError,
            ):
                continue

            total_characters += len(content)

            if (
                total_characters
                > MAX_PROJECT_CHARACTERS
            ):
                break

            files[
                relative_path.as_posix()
            ] = content

        return files

    def _build_prompt(
        self,
        requirement: str,
        source_files: dict[str, str],
        test_files: dict[str, str],
        test_output: str,
    ) -> str:
        source_text = "\n\n".join(
            (
                f"APPLICATION FILE: {path}\n"
                f"```text\n{content}\n```"
            )
            for path, content
            in source_files.items()
        )

        tests_text = "\n\n".join(
            (
                f"TEST FILE: {path}\n"
                f"```text\n{content}\n```"
            )
            for path, content
            in test_files.items()
        )

        return f"""
Repair the generated pytest files.

ORIGINAL REQUIREMENT:
{requirement}

APPLICATION SOURCE - READ ONLY:
{source_text}

CURRENT TEST FILES:
{tests_text}

PYTEST FAILURE:
{test_output}

Rules:
1. Modify test files only.
2. Never return application source.
3. Test only behavior requested by the original requirement.
4. Remove invented behavior and incorrect expectations.
5. Use the actual module and function names.
6. If a called function uses input(), mock builtins.input first.
7. Never call an interactive main() without mocked input.
8. Never accept multiple incompatible outputs for one input.
9. Never expect SystemExit unless explicitly requested.
10. Correct mathematical expectations must be used.
11. For an assertion failure, change an expected value only when the
    original requirement and inspected source show it is wrong. Explain
    that evidence; never copy the application's output just to pass.
12. If the assertion is supported by the requirement but the source is
    wrong, return no correction so the source debugger can handle it.
13. Return complete tests inside the tests/ directory.
14. Every filename must start with test_.
15. Return valid Python inside one JSON object only.

Return exactly this JSON structure:

{{
  "explanation": "Explanation of the test defect",
  "files": [
    {{
      "path": "tests/test_example.py",
      "content": "complete corrected pytest source"
    }}
  ]
}}
""".strip()

    def _parse_response(
        self,
        response: str,
        current_tests: dict[str, str],
        requirement: str,
        source_files: dict[str, str],
    ) -> TestRepairResult:
        data, parsed_files = parse_artifact_response(response)

        if not isinstance(data, dict):
            raise ValueError(
                "Test repair response must be a JSON object."
            )

        explanation = data.get(
            "explanation",
            "",
        )

        raw_files = data.get("files")

        if not isinstance(explanation, str):
            raise ValueError(
                "Test repair explanation must be text."
            )

        if (
            not isinstance(raw_files, list)
            or not raw_files
        ):
            raise ValueError(
                "Test repair agent returned no corrected files."
            )

        repaired_files: list[
            RepairedTestFile
        ] = []

        seen_paths: set[str] = set()
        changed = False
        changed_assertion = False

        for item, parsed_file in zip(raw_files, parsed_files):
            if not isinstance(item, dict):
                raise ValueError(
                    "Each repaired test must be "
                    "a JSON object."
                )

            path = parsed_file.path
            content = parsed_file.content

            if (
                not isinstance(path, str)
                or not path.strip()
            ):
                raise ValueError(
                    "Each repaired test requires a path."
                )

            if (
                not isinstance(content, str)
                or not content.strip()
            ):
                raise ValueError(
                    "Each repaired test requires "
                    "complete content."
                )

            relative_path = self._validate_test_path(
                path
            )

            normalized_path = (
                relative_path.as_posix()
            )

            if normalized_path in seen_paths:
                raise ValueError(
                    "Duplicate repaired test: "
                    f"{normalized_path}"
                )

            if len(content) > MAX_FILE_SIZE:
                raise ValueError(
                    "Repaired test is too large: "
                    f"{normalized_path}"
                )

            normalized_content = (
                content
                .replace("\r\n", "\n")
                .strip()
            )

            try:
                ast.parse(
                    normalized_content,
                    filename=normalized_path,
                )

            except SyntaxError as error:
                raise ValueError(
                    "Repaired test has invalid syntax "
                    f"at line {error.lineno}: "
                    f"{error.msg}"
                ) from error

            current_content = current_tests.get(
                normalized_path
            )

            normalized_current = (
                current_content
                .replace("\r\n", "\n")
                .strip()
                if current_content is not None
                else None
            )

            if (
                normalized_current
                != normalized_content
            ):
                changed = True
                if (
                    normalized_current is not None
                    and "assert" in normalized_current
                    and "assert" in normalized_content
                ):
                    changed_assertion = True

            seen_paths.add(
                normalized_path
            )

            repaired_files.append(
                RepairedTestFile(
                    path=normalized_path,
                    content=(
                        normalized_content + "\n"
                    ),
                )
            )

        if not changed:
            raise ValueError(
                "Test repair agent returned only "
                "unchanged tests."
            )

        explanation_text = explanation.strip().lower()
        if (
            changed_assertion
            and not (
                "requirement" in explanation_text
                and (
                    "source" in explanation_text
                    or "implementation" in explanation_text
                )
            )
        ):
            raise ValueError(
                "Test repair changed an assertion without an explanation "
                "grounded in the requirement and source."
            )

        validation_issues = _validate_artifact(
            TestArtifact(
                files=[
                    TestFile(
                        path=file.path,
                        content=file.content,
                    )
                    for file in repaired_files
                ],
                test_cases=[],
            ),
            requirement=requirement,
            project_files=[
                GeneratedFile(path=path, content=content)
                for path, content in source_files.items()
            ],
        )

        if validation_issues:
            raise ValueError(
                "Test repair returned an invalid test harness: "
                + "; ".join(validation_issues)
            )

        return TestRepairResult(
            files=repaired_files,
            explanation=explanation.strip(),
        )

    @staticmethod
    def _validate_test_path(
        path: str,
    ) -> PurePosixPath:
        normalized = (
            path
            .strip()
            .replace("\\", "/")
        )

        relative_path = PurePosixPath(
            normalized
        )

        if not normalized:
            raise ValueError(
                "Test path cannot be empty."
            )

        if relative_path.is_absolute():
            raise ValueError(
                "Absolute test paths are forbidden: "
                f"{path}"
            )

        if ".." in relative_path.parts:
            raise ValueError(
                "Parent paths are forbidden: "
                f"{path}"
            )

        if (
            len(relative_path.parts) < 2
            or relative_path.parts[0].lower()
            != "tests"
        ):
            raise ValueError(
                "Repaired tests must be inside tests/: "
                f"{path}"
            )

        if relative_path.suffix.lower() != ".py":
            raise ValueError(
                "Repaired tests must be Python files: "
                f"{path}"
            )

        if not (
            relative_path
            .name
            .lower()
            .startswith("test_")
        ):
            raise ValueError(
                "Test filename must start with test_: "
                f"{path}"
            )

        return relative_path

    @staticmethod
    def _is_test_file(
        path: PurePosixPath,
    ) -> bool:
        parts = [
            part.lower()
            for part in path.parts
        ]

        filename = path.name.lower()

        return (
            "tests" in parts
            or filename in {
                "test.py",
                "tests.py",
            }
            or filename.startswith("test_")
            or filename.endswith("_test.py")
        )
