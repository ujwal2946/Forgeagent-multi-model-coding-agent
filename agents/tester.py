from __future__ import annotations

import ast
import builtins
import hashlib
import json
import logging
import math
import re
import symtable
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from typing import Callable

from agents.artifact_parser import parse_artifact_response
from agents.coder import GeneratedFile, validate_file_path
from ollama_client import OllamaTruncatedResponseError, generate_response


MAX_PROJECT_FILES = 30
MAX_PROJECT_CONTENT = 200_000
MAX_TEST_FILE_SIZE = 100_000

MAX_TEST_GENERATION_REQUESTS = 4
MAX_TEST_BATCH_ATTEMPTS = 2
TEST_BATCH_OUTPUT_TOKENS = 1536
TEST_GENERATION_TIME_BUDGET_SECONDS = 300

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TestFile:
    path: str
    content: str


@dataclass(frozen=True)
class TestArtifact:
    files: list[TestFile]
    test_cases: list[str]


@dataclass(frozen=True)
class TestBatch:
    purpose: str
    test_path: str
    source_files: list[GeneratedFile]


def validate_test_path(file_path: str) -> str:
    path = PurePosixPath(
        validate_file_path(file_path).replace("\\", "/")
    )

    if (
        len(path.parts) < 2
        or path.parts[0] != "tests"
        or path.suffix != ".py"
        or not path.name.startswith("test_")
    ):
        raise ValueError(
            f"Use tests/test_name.py: {file_path}"
        )

    return path.as_posix()


def read_project_files(
    project_directory: str | Path,
) -> list[GeneratedFile]:
    root = Path(project_directory).resolve()

    if not root.is_dir():
        raise ValueError(
            f"Project directory does not exist: {root}"
        )

    ignored = {
        ".git", ".venv", "venv", "node_modules",
        "__pycache__", ".pytest_cache", ".forgeagent", "tests",
    }
    extensions = {
        ".py", ".json", ".txt", ".md", ".toml", ".yaml", ".yml",
    }

    files = []
    total = 0

    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)

        if any(part in ignored for part in relative.parts):
            continue

        if path.is_symlink() or not path.is_file():
            continue

        if (
            path.name.startswith("test_")
            or path.name.endswith("_test.py")
            or path.name in {"tests.py", "test.py", "conftest.py"}
            or path.suffix.lower() not in extensions
        ):
            continue

        try:
            path.resolve().relative_to(root)
        except ValueError:
            continue

        content = path.read_text(encoding="utf-8")
        total += len(content.encode("utf-8"))

        files.append(
            GeneratedFile(relative.as_posix(), content)
        )

        if (
            total > MAX_PROJECT_CONTENT
            or len(files) > MAX_PROJECT_FILES
        ):
            raise ValueError(
                "Project exceeds the testing agent's size limit."
            )

    if not files:
        raise ValueError(
            "No readable application source files found."
        )

    return files


def _module_name_for_source(
    source: GeneratedFile,
) -> str | None:
    path = PurePosixPath(
        source.path.replace("\\", "/")
    )

    if path.suffix != ".py":
        return None

    parts = list(path.with_suffix("").parts)

    if parts and parts[-1] == "__init__":
        parts.pop()

    if parts and all(part.isidentifier() for part in parts):
        return ".".join(parts)

    return None


def _build_test_batches(
    project_files: list[GeneratedFile],
) -> list[TestBatch]:
    sources = [
        source
        for source in project_files
        if _module_name_for_source(source)
    ]

    batches = []
    used_paths = set()

    for source in sources:
        module = _module_name_for_source(source)

        compile(source.content, source.path, "exec")
        tree = ast.parse(source.content)
        behaviors = []

        for node in tree.body:
            if isinstance(
                node, (ast.FunctionDef, ast.AsyncFunctionDef)
            ):
                if not node.name.startswith("_"):
                    behaviors.append(node.name)

            elif (
                isinstance(node, ast.ClassDef)
                and not node.name.startswith("_")
            ):
                methods = [
                    child.name
                    for child in node.body
                    if isinstance(
                        child,
                        (ast.FunctionDef, ast.AsyncFunctionDef),
                    )
                    and not child.name.startswith("_")
                ]

                behaviors.extend(
                    f"{node.name}.{name}"
                    for name in methods
                )

                if not methods:
                    behaviors.append(node.name)

        # A guarded CLI is separate from a function's return value.
        if any(
            isinstance(node, ast.If)
            and "__name__" in ast.unparse(node.test)
            and "__main__" in ast.unparse(node.test)
            for node in tree.body
        ):
            behaviors.append("command_line_entry_point")

        for behavior in behaviors or ["public_module_behavior"]:
            purpose = f"{module}.{behavior}"

            suffix = re.sub(
                r"[^a-zA-Z0-9_]+", "_", purpose
            ).lower()

            path = f"tests/test_{suffix[:100]}.py"

            if path.casefold() in used_paths:
                digest = hashlib.sha256(
                    purpose.encode()
                ).hexdigest()[:8]

                path = f"tests/test_{suffix[:90]}_{digest}.py"

            used_paths.add(path.casefold())

            batches.append(
                TestBatch(
                    purpose,
                    path,
                    [source] + [
                        other
                        for other in sources
                        if other.path != source.path
                    ],
                )
            )

    if not batches:
        raise ValueError(
            "No importable Python source found for functional tests."
        )

    return batches


def _undefined_names(content: str) -> list[str]:
    table = symtable.symtable(
        content, "<generated-test>", "exec"
    )

    defined = {
        symbol.get_name()
        for symbol in table.get_symbols()
        if (
            symbol.is_assigned()
            or symbol.is_imported()
            or symbol.is_namespace()
        )
    }

    allowed = set(dir(builtins)) | defined | {
        "__name__", "__file__", "__package__", "__doc__",
    }

    missing = set()

    def visit(scope):
        for symbol in scope.get_symbols():
            if (
                symbol.is_referenced()
                and symbol.is_global()
                and symbol.get_name() not in allowed
            ):
                missing.add(symbol.get_name())

        for child in scope.get_children():
            visit(child)

    visit(table)
    return sorted(missing)


def _syntax_issue(
    content: str,
    path: str,
    error: SyntaxError,
) -> str:
    line = error.lineno or 1
    lines = content.splitlines()

    excerpt = "\n".join(
        f"{index + 1}: {lines[index]}"
        for index in range(
            max(0, line - 2),
            min(len(lines), line + 1),
        )
    )

    return (
        f"{path}: {error.msg} at line {line}.\n"
        f"{excerpt}"
    )


def _source_exports(
    project_files: list[GeneratedFile],
) -> dict[str, set[str]]:
    exports = {}

    for source in project_files:
        module = _module_name_for_source(source)

        if not module:
            continue

        table = symtable.symtable(
            source.content, source.path, "exec"
        )

        exports[module] = {
            symbol.get_name()
            for symbol in table.get_symbols()
            if (
                symbol.is_assigned()
                or symbol.is_imported()
                or symbol.is_namespace()
            )
        }

    for module in list(exports):
        parts = module.split(".")

        for index in range(1, len(parts)):
            exports.setdefault(
                ".".join(parts[:index]), set()
            ).add(parts[index])

    return exports


def repair_missing_test_imports(
    artifact: TestArtifact,
    project_files: list[GeneratedFile],
) -> tuple[TestArtifact, list[str]]:
    main_modules = []

    for source in project_files:
        module = _module_name_for_source(source)

        if module and any(
            isinstance(node, ast.FunctionDef)
            and node.name == "main"
            for node in ast.parse(source.content).body
        ):
            main_modules.append(module)

    files = []
    feedback = []

    for file in artifact.files:
        try:
            compile(file.content, file.path, "exec")
            tree = ast.parse(file.content)
            missing = set(_undefined_names(file.content))
        except SyntaxError as error:
            feedback.append(
                _syntax_issue(file.content, file.path, error)
            )
            files.append(file)
            continue

        if "main" in missing and len(main_modules) > 1:
            feedback.append(
                f"{file.path}: cannot import main because it is "
                "defined in multiple application modules: "
                f"{', '.join(main_modules)}."
            )
            files.append(file)
            continue

        imports = []

        if "io" in missing and any(
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "io"
            for node in ast.walk(tree)
        ):
            imports.append("import io")

        if "main" in missing:
            if len(main_modules) == 1:
                imports.append(
                    f"from {main_modules[0]} import main"
                )
            else:
                feedback.append(
                    f"{file.path}: cannot resolve an "
                    "unambiguous main import."
                )

        content = file.content

        if imports:
            insertion = 0

            for index, node in enumerate(tree.body):
                docstring = (
                    index == 0
                    and isinstance(node, ast.Expr)
                    and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)
                )

                future = (
                    isinstance(node, ast.ImportFrom)
                    and node.module == "__future__"
                )

                if not (docstring or future):
                    break

                insertion = node.end_lineno or insertion

            lines = content.splitlines(keepends=True)
            prefix = "".join(lines[:insertion])

            if prefix and not prefix.endswith("\n"):
                prefix += "\n"

            content = (
                prefix
                + "\n".join(imports)
                + "\n"
                + "".join(lines[insertion:])
            )

        files.append(TestFile(file.path, content))

    return (
        TestArtifact(files, list(artifact.test_cases)),
        feedback,
    )


def _parameter_names(node) -> set[str]:
    names = set()

    for decorator in node.decorator_list:
        if not isinstance(decorator, ast.Call):
            continue

        if not ast.unparse(
            decorator.func
        ).endswith(".parametrize"):
            continue

        value = (
            decorator.args[0]
            if decorator.args
            else next(
                (
                    keyword.value
                    for keyword in decorator.keywords
                    if keyword.arg == "argnames"
                ),
                None,
            )
        )

        if (
            isinstance(value, ast.Constant)
            and isinstance(value.value, str)
        ):
            names.update(
                part.strip()
                for part in value.value.split(",")
            )

        elif isinstance(value, (ast.List, ast.Tuple)):
            names.update(
                part.value
                for part in value.elts
                if isinstance(part, ast.Constant)
                and isinstance(part.value, str)
            )

    return names


def _validate_artifact(
    artifact: TestArtifact,
    requirement: str,
    project_files: list[GeneratedFile],
    concise_contract: bool = False,
) -> list[str]:
    issues = []
    seen = set()

    if not artifact.files:
        return ["Testing agent returned no tests."]

    if concise_contract and len(artifact.files) != 1:
        issues.append(
            "Each batch requires exactly one test file."
        )

    exports = _source_exports(project_files)

    allowed = set(
        getattr(sys, "stdlib_module_names", set())
    ) | {"pytest"}

    allowed.update(
        module.split(".")[0]
        for module in exports
    )

    for file in artifact.files:
        try:
            path = validate_test_path(file.path)
        except ValueError as error:
            issues.append(str(error))
            continue

        if path.casefold() in seen:
            issues.append(f"Duplicate test path: {path}")

        seen.add(path.casefold())

        if (
            len(file.content.encode("utf-8"))
            > MAX_TEST_FILE_SIZE
        ):
            issues.append(
                f"{path}: test file is too large."
            )
            continue

        try:
            compile(file.content, path, "exec")
            tree = ast.parse(file.content)
            missing = _undefined_names(file.content)
        except SyntaxError as error:
            issues.append(
                _syntax_issue(file.content, path, error)
            )
            continue

        for name in missing:
            issues.append(
                f"{path}: undefined name {name!r}; "
                "import it or declare a fixture argument."
            )

        fixtures = {
            "capsys", "capfd", "capsysbinary", "capfdbinary",
            "caplog", "monkeypatch", "tmp_path",
            "tmp_path_factory", "tmpdir", "tmpdir_factory",
            "request", "pytestconfig", "cache", "recwarn",
            "record_property", "record_testsuite_property",
            "record_xml_attribute", "doctest_namespace",
        }

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] not in allowed:
                        issues.append(
                            f"{path}: unavailable import "
                            f"{alias.name!r}."
                        )

            elif isinstance(node, ast.ImportFrom):
                if (
                    node.level
                    or (node.module or "").split(".")[0]
                    not in allowed
                ):
                    issues.append(
                        f"{path}: unavailable import "
                        f"{node.module!r}."
                    )

                for alias in node.names:
                    if alias.name == "*":
                        issues.append(
                            f"{path}: use explicit imports, not '*'."
                        )

                    elif (
                        node.module in exports
                        and alias.name not in exports[node.module]
                    ):
                        issues.append(
                            f"{path}: {alias.name!r} is not defined "
                            "by the application source in "
                            f"{node.module!r}."
                        )

            if isinstance(
                node,
                (
                    ast.FunctionDef,
                    ast.AsyncFunctionDef,
                    ast.ClassDef,
                ),
            ):
                for decorator in node.decorator_list:
                    target = (
                        decorator.func
                        if isinstance(decorator, ast.Call)
                        else decorator
                    )

                    parts = ast.unparse(target).split(".")

                    if "patch" in parts:
                        issues.append(
                            f"{path}: use monkeypatch, "
                            "not patch decorators."
                        )

                    if parts[-1] in {"skip", "skipif", "xfail"}:
                        issues.append(
                            f"{path}: skipped/xfail tests "
                            "cannot verify behavior."
                        )

                    if parts[-1] == "fixture":
                        name = node.name

                        if isinstance(decorator, ast.Call):
                            for keyword in decorator.keywords:
                                if (
                                    keyword.arg == "name"
                                    and isinstance(
                                        keyword.value, ast.Constant
                                    )
                                    and isinstance(
                                        keyword.value.value, str
                                    )
                                ):
                                    name = keyword.value.value

                        fixtures.add(name)

        tests = []

        for node in tree.body:
            if (
                isinstance(node, ast.FunctionDef)
                and node.name.startswith("test_")
            ):
                tests.append((node, set()))

            elif (
                isinstance(node, ast.ClassDef)
                and node.name.startswith("Test")
            ):
                tests.extend(
                    (child, _parameter_names(node))
                    for child in node.body
                    if isinstance(child, ast.FunctionDef)
                    and child.name.startswith("test_")
                )

        if not tests:
            issues.append(
                f"{path}: no collectable pytest test functions."
            )

        if concise_contract:
            if not 2 <= len(tests) <= 4:
                issues.append(
                    f"{path}: use 2 to 4 test functions."
                )

            bodies = [
                ast.dump(
                    ast.Module(
                        body=test.body,
                        type_ignores=[],
                    )
                )
                for test, _ in tests
            ]

            if len(bodies) != len(set(bodies)):
                issues.append(
                    f"{path}: duplicate test cases are not allowed."
                )

        for test, inherited in tests:
            parameters = _parameter_names(test) | inherited

            for argument in (
                test.args.posonlyargs
                + test.args.args
                + test.args.kwonlyargs
            ):
                if argument.arg not in (
                    fixtures | parameters | {"self", "cls"}
                ):
                    issues.append(
                        f"{path}: {test.name} requests unknown "
                        f"fixture {argument.arg!r}."
                    )

        if not any(
            isinstance(node, ast.Assert)
            for node in ast.walk(tree)
        ):
            issues.append(
                f"{path}: functional assertions are required."
            )

    return list(dict.fromkeys(issues))


def _build_prompt(
    requirement,
    batch,
    previous_issues=None,
    case_count=3,
    previous_artifact=None,
) -> str:
    source = "\n\n".join(
        f"FILE {file.path}\n{file.content}"
        for file in batch.source_files
    )

    correction = ""

    if previous_issues:
        correction = (
            "\nCorrect these errors:\n"
            + "\n".join(previous_issues)
        )

    if previous_artifact:
        correction += (
            "\nPrevious tests:\n"
            + json.dumps(
                [
                    asdict(file)
                    for file in previous_artifact.files
                ]
            )
        )

    schema = json.dumps({
        "files": [{
            "path": batch.test_path,
            "content": "complete pytest source",
        }],
    })

    return f"""
Write exactly {case_count} distinct, concise pytest test functions for {batch.purpose}.
Requirement: {requirement}

Relevant source:
{source}

IMPORTANT: Read the function body, not just the script's output message.
- For a function returning a value, assert its RETURN VALUE directly.
- Code under if __name__ == '__main__' does not run when imported.
- Do not use input mocks or capsys for a function that only returns a value.
- Only test stdin/stdout in the command_line_entry_point batch. Use subprocess.run
  with sys.executable, an explicit script path, supplied input, capture_output=True,
  text=True and timeout=5. Never rely on interactive keyboard input.
- Use a few distinct cases, with parameterization if helpful. No repeated tests.
- Calculate expected answers independently from the requirement.
- Do not invent output labels, exception types, Unicode behavior or extra features.
- Use actual imports/signatures. Use tmp_path for stored data.
- No patch decorators, skipped tests, xfail, smoke-only tests or source edits.
- No comments, docstrings, explanations or Markdown. Finish the JSON object.
{correction}

Return exactly this JSON structure:
{schema}
""".strip()


def _parse_test_artifact(response: str) -> TestArtifact:
    data, files = parse_artifact_response(response)
    cases = data.get("test_cases", [])

    return TestArtifact(
        [
            TestFile(
                validate_test_path(file.path),
                file.content,
            )
            for file in files
        ],
        (
            [str(case) for case in cases]
            if isinstance(cases, list)
            else []
        ),
    )


def _diagnostic(
    directory,
    batch,
    attempt,
    events,
    failure,
    response=None,
    artifact=None,
):
    if directory is None:
        return

    try:
        root = (
            Path(directory).resolve()
            / ".forgeagent"
            / "test-generation"
        )
        root.mkdir(parents=True, exist_ok=True)

        prefix = (
            re.sub(
                r"[^a-zA-Z0-9_]+",
                "_",
                batch.test_path,
            )
            + f"-attempt-{attempt}"
        )

        (root / f"{prefix}.json").write_text(
            json.dumps(
                {
                    "batch_purpose": batch.purpose,
                    "failure": failure,
                    "requests": events,
                    "parsed_files": (
                        [
                            asdict(file)
                            for file in artifact.files
                        ]
                        if artifact
                        else []
                    ),
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        if response is not None:
            (root / f"{prefix}.raw.txt").write_text(
                response,
                encoding="utf-8",
            )

    except OSError:
        logger.exception(
            "Could not save test-generation diagnostics"
        )


def generate_tests(
    requirement: str,
    project_files: list[GeneratedFile],
    model_id: str,
    request_observer: Callable[
        [dict[str, object]], None
    ] | None = None,
    diagnostics_directory: str | Path | None = None,
) -> TestArtifact:
    batches = _build_test_batches(project_files)

    deadline = (
        time.monotonic()
        + TEST_GENERATION_TIME_BUDGET_SECONDS
    )

    used = 0
    files = []
    cases = []

    for index, batch in enumerate(batches, 1):
        issues = []
        previous = None
        complete = False
        case_count = 3

        for _ in range(MAX_TEST_BATCH_ATTEMPTS):
            remaining = math.floor(
                deadline - time.monotonic()
            )

            if (
                used >= MAX_TEST_GENERATION_REQUESTS
                or remaining < 1
            ):
                issues.append(
                    "Shared request or time budget exhausted."
                )
                break

            used += 1
            events = []

            def observe(event):
                metadata = dict(event)
                metadata.update(
                    test_generation_attempt=used,
                    batch_purpose=batch.purpose,
                    batch_progress=f"{index}/{len(batches)}",
                )

                events.append(metadata)

                if diagnostics_directory is not None:
                    try:
                        root = (
                            Path(diagnostics_directory)
                            / ".forgeagent"
                            / "test-generation"
                        )
                        root.mkdir(
                            parents=True,
                            exist_ok=True,
                        )

                        with (root / "requests.jsonl").open(
                            "a",
                            encoding="utf-8",
                        ) as handle:
                            handle.write(
                                json.dumps(
                                    metadata,
                                    sort_keys=True,
                                )
                                + "\n"
                            )

                    except OSError:
                        logger.exception(
                            "Could not save request metadata"
                        )

                if request_observer:
                    request_observer(metadata)

            observe({
                "model_id": model_id,
                "completion_reason": "batch_started",
                "elapsed_seconds": 0.0,
                "output_tokens": None,
            })

            response = None
            artifact = None

            try:
                response = generate_response(
                    prompt=_build_prompt(
                        requirement,
                        batch,
                        issues,
                        case_count,
                        previous,
                    ),
                    model_id=model_id,
                    system_prompt=(
                        "Write compact source-aware pytest. "
                        "Return only complete JSON."
                    ),
                    response_format="json",
                    max_tokens=TEST_BATCH_OUTPUT_TOKENS,
                    context_size=8192,
                    max_request_attempts=1,
                    allow_truncation_retry=False,
                    request_timeout_seconds=remaining,
                    request_observer=observe,
                )

            except OllamaTruncatedResponseError as error:
                issues = [
                    str(error),
                    "Use exactly 2 distinct concise test functions; "
                    "no repetitions.",
                ]
                case_count = 2
                previous = None

                _diagnostic(
                    diagnostics_directory,
                    batch,
                    used,
                    events,
                    "\n".join(issues),
                    getattr(error, "raw_response", None),
                )
                continue

            except Exception as error:
                issues = [
                    f"{type(error).__name__}: {error}"
                ]

                _diagnostic(
                    diagnostics_directory,
                    batch,
                    used,
                    events,
                    "\n".join(issues),
                )
                break

            try:
                artifact = _parse_test_artifact(response)

                if (
                    [file.path for file in artifact.files]
                    != [batch.test_path]
                ):
                    raise ValueError(
                        "Return exactly the requested file "
                        f"{batch.test_path}."
                    )

                artifact, feedback = repair_missing_test_imports(
                    artifact,
                    project_files,
                )

                issues = _validate_artifact(
                    artifact,
                    requirement,
                    project_files,
                    True,
                )

                if issues:
                    issues = list(
                        dict.fromkeys(issues + feedback)
                    )
                    previous = artifact

                else:
                    files.extend(artifact.files)
                    cases.extend(
                        artifact.test_cases
                        or [batch.purpose]
                    )
                    complete = True
                    break

            except (
                SyntaxError,
                ValueError,
                KeyError,
                TypeError,
            ) as error:
                issues = [str(error)]
                previous = artifact

            _diagnostic(
                diagnostics_directory,
                batch,
                used,
                events,
                "\n".join(issues),
                response,
                artifact,
            )

        if not complete:
            raise ValueError(
                "Test-generation budget exhausted after "
                f"{used} model request(s). "
                "Functional test generation failed. "
                "Application files remain available, "
                "but verification has not succeeded. "
                f"Incomplete behavior: {batch.purpose}\n- "
                + "\n- ".join(
                    issues
                    or ["No valid test batch returned."]
                )
            )

    return TestArtifact(files, cases)


def save_tests(
    artifact: TestArtifact,
    project_directory: str | Path,
) -> None:
    root = Path(project_directory).resolve()

    if not root.is_dir() or not artifact.files:
        raise ValueError(
            "An existing project directory and nonempty "
            "tests are required."
        )

    prepared = []
    seen = set()

    for file in artifact.files:
        path = validate_test_path(file.path)

        if path.casefold() in seen:
            raise ValueError(
                f"Duplicate test path: {path}"
            )

        seen.add(path.casefold())

        target = root.joinpath(
            *PurePosixPath(path).parts
        ).resolve()

        try:
            target.relative_to(root)
        except ValueError as error:
            raise ValueError(
                f"Test escaped project directory: {path}"
            ) from error

        if (
            target.is_dir()
            or len(file.content.encode("utf-8"))
            > MAX_TEST_FILE_SIZE
        ):
            raise ValueError(
                f"Invalid or oversized test file: {path}"
            )

        try:
            compile(file.content, path, "exec")
        except SyntaxError as error:
            raise ValueError(
                _syntax_issue(file.content, path, error)
            ) from error

        prepared.append((target, file.content))

    for target, content in prepared:
        target.parent.mkdir(
            parents=True,
            exist_ok=True,
        )
        target.write_text(
            content,
            encoding="utf-8",
        )