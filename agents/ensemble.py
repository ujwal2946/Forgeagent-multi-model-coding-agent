from __future__ import annotations

import ast
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, replace
from pathlib import PurePosixPath
from typing import Callable, Sequence

from agents.artifact_parser import parse_model_artifact
from agents.coder import (
    CodeArtifact,
    GeneratedFile,
    create_code,
    determine_simplicity_policy,
    validate_file_path,
)
from agents.planner import ImplementationPlan
from agents.requirement_analyzer import TaskProfile, extract_json
from models.registry import ModelConfig, get_reviewer_model
from ollama_client import generate_response


MAX_PARALLEL_MODELS = 2
MAX_REVIEW_CONTENT_PER_CANDIDATE = 16_000
MAX_RECOVERY_CONTENT = 32_000
MAX_CANDIDATE_RECOVERY_ATTEMPTS = 2

BLOCKING_VALIDATION_PREFIXES = (
    "Candidate returned no application files.",
    "Invalid file path:",
    "Duplicate file path:",
    "Empty file:",
    "Python syntax error in",
    "Candidate contains a test file:",
    "Required stdin CLI",
    "Prohibited loop",
    "Simple task contains unnecessary source files.",
)


@dataclass(frozen=True)
class CandidateResult:
    model_id: str
    display_name: str
    provider: str
    role: str
    success: bool
    duration_seconds: float
    artifact: CodeArtifact | None
    validation_score: int
    validation_issues: tuple[str, ...]
    error: str | None
    failure_type: str | None = None
    recovery_model_id: str | None = None
    recovery_attempts: int = 0


@dataclass(frozen=True)
class EnsembleResult:
    selected_artifact: CodeArtifact
    selected_model_id: str
    selected_display_name: str
    selection_reason: str
    candidates: tuple[CandidateResult, ...]


def is_candidate_test_path(file_path: str) -> bool:
    path = PurePosixPath(file_path.replace("\\", "/"))
    parts = {part.lower() for part in path.parts}
    name = path.name.lower()

    return (
        "tests" in parts
        or name in {"test.py", "tests.py"}
        or name.startswith("test_")
        or name.endswith("_test.py")
    )


def remove_candidate_tests(artifact: CodeArtifact) -> CodeArtifact:
    files = [
        file
        for file in artifact.files
        if not is_candidate_test_path(file.path)
    ]

    if not files:
        raise ValueError(
            "Candidate returned only tests and no application files."
        )

    notes = list(artifact.notes)
    removed = len(artifact.files) - len(files)

    if removed:
        notes.append(
            f"Removed {removed} candidate-generated test file(s). "
            "Tests belong to the Tester Agent."
        )

    return CodeArtifact(files=files, notes=notes)


def _python_complexity(content: str) -> tuple[int, int, int, int]:
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return 0, 0, 0, 0

    nodes = list(ast.walk(tree))

    return (
        sum(isinstance(node, ast.ClassDef) for node in nodes),
        sum(
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            for node in nodes
        ),
        sum(
            isinstance(node, (ast.Import, ast.ImportFrom))
            for node in nodes
        ),
        sum(isinstance(node, ast.stmt) for node in nodes),
    )


def _has_real_implementation(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
) -> bool:
    for statement in node.body:
        if isinstance(statement, ast.Pass):
            continue

        if (
            isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Constant)
            and (
                isinstance(statement.value.value, str)
                or statement.value.value is Ellipsis
            )
        ):
            continue

        return True

    return False


def _has_coherent_expense_api(artifact: CodeArtifact) -> bool:
    names = {
        "add": {
            "add", "add_expense", "create_expense", "record_expense",
        },
        "list": {
            "list", "list_expenses", "get_expenses",
            "get_all_expenses", "view_expenses",
            "show_expenses", "display_expenses",
        },
        "delete": {
            "delete", "delete_expense", "remove", "remove_expense",
        },
    }

    verbs = {
        "add": ("add", "create", "record"),
        "list": ("list", "get", "view", "show", "display"),
        "delete": ("delete", "remove"),
    }

    def find(functions, operation):
        return next(
            (
                node
                for name, node in functions.items()
                if (
                    name.lower() in names[operation]
                    or (
                        "expense" in name.lower()
                        and name.lower().startswith(verbs[operation])
                    )
                )
            ),
            None,
        )

    def coherent(functions, method):
        add = find(functions, "add")
        listing = find(functions, "list")
        deletion = find(functions, "delete")

        if any(node is None for node in (add, listing, deletion)):
            return False

        if not all(
            _has_real_implementation(node)
            for node in (add, listing, deletion)
        ):
            return False

        arguments = [
            argument.arg.lower()
            for argument in (
                list(add.args.posonlyargs)
                + list(add.args.args)
                + list(add.args.kwonlyargs)
            )
            if not (
                method and argument.arg in {"self", "cls"}
            )
        ]

        markers = (
            "amount", "cost", "price", "value",
            "description", "name", "title", "category",
            "expense", "item", "record", "entry",
        )

        return bool(arguments) and (
            any(
                marker in argument
                for argument in arguments
                for marker in markers
            )
            or (not method and len(arguments) >= 2)
        )

    for file in artifact.files:
        if not file.path.lower().endswith(".py"):
            continue

        try:
            tree = ast.parse(file.content, filename=file.path)
        except SyntaxError:
            continue

        functions = {
            node.name: node
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }

        if coherent(functions, False):
            return True

        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue

            methods = {
                child.name: child
                for child in node.body
                if isinstance(
                    child,
                    (ast.FunctionDef, ast.AsyncFunctionDef),
                )
            }

            if coherent(methods, True):
                return True

    return False


def _has_blocking_issues(issues: Sequence[str]) -> bool:
    return any(
        str(issue).strip().startswith(BLOCKING_VALIDATION_PREFIXES)
        for issue in issues
    )


def _candidate_is_valid(
    artifact: CodeArtifact | None,
    score: int,
    issues: Sequence[str],
) -> bool:
    return bool(
        artifact is not None
        and artifact.files
        and score > 0
        and not _has_blocking_issues(issues)
    )


def _is_input_call(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "input"
    )


def _is_main_guard(node: ast.If) -> bool:
    dumped = ast.dump(node.test)
    return "__name__" in dumped and "__main__" in dumped


def _call_name(node: ast.Call) -> str:
    if isinstance(node.func, ast.Name):
        return node.func.id

    if isinstance(node.func, ast.Attribute):
        return node.func.attr

    return ""


def _open_mode(node: ast.Call) -> str:
    mode = "r"

    # Built-in open(path, mode) and io.open(path, mode).
    is_module_open = (
        isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id in {"io", "builtins"}
    )

    is_path_open = (
        isinstance(node.func, ast.Attribute)
        and node.func.attr == "open"
        and not is_module_open
    )

    mode_index = 0 if is_path_open else 1

    if (
        len(node.args) > mode_index
        and isinstance(node.args[mode_index], ast.Constant)
    ):
        mode = str(node.args[mode_index].value)

    for keyword in node.keywords:
        if (
            keyword.arg == "mode"
            and isinstance(keyword.value, ast.Constant)
        ):
            mode = str(keyword.value.value)

    return mode


def validate_candidate(
    artifact: CodeArtifact,
    requirement: str,
    profile: TaskProfile,
) -> tuple[int, list[str]]:
    if not artifact.files:
        return 0, ["Candidate returned no application files."]

    score = 100
    issues: list[str] = []
    policy = determine_simplicity_policy(requirement, profile)
    text = requirement.lower()

    requires_cli = any(
        marker in text
        for marker in (
            "reads an integer", "read an integer", "read integer",
            "stdin", "standard input",
        )
    )

    prohibits_loops = any(
        marker in text
        for marker in ("do not use loops", "no loops", "without loops")
    )

    class_requested = (
        " class " in f" {text} "
        or "object-oriented" in text
        or "object oriented" in text
    )

    seen: set[str] = set()
    source_parts: list[str] = []
    total_lines = 0
    total_classes = 0
    total_functions = 0
    total_imports = 0
    total_statements = 0
    python_count = 0

    has_input = False
    has_guard = False
    has_loop = False
    for file in artifact.files:
        try:
            path = validate_file_path(file.path)
        except ValueError as error:
            issues.append(f"Invalid file path: {error}")
            continue

        if path.casefold() in seen:
            issues.append(f"Duplicate file path: {path}")

        seen.add(path.casefold())

        if is_candidate_test_path(path):
            issues.append(f"Candidate contains a test file: {path}")
            continue

        if not file.content.strip():
            issues.append(f"Empty file: {path}")
            continue

        total_lines += len(file.content.splitlines())

        if not path.lower().endswith(".py"):
            continue

        python_count += 1
        source_parts.append(file.content.lower())

        try:
            tree = ast.parse(file.content, filename=path)
        except SyntaxError as error:
            issues.append(
                f"Python syntax error in {path}: "
                f"{error.msg} (line {error.lineno})"
            )
            continue

        classes, functions, imports, statements = _python_complexity(
            file.content
        )
        total_classes += classes
        total_functions += functions
        total_imports += imports
        total_statements += statements

        for node in ast.walk(tree):
            if isinstance(
                node,
                (
                    ast.For, ast.AsyncFor, ast.While,
                    ast.ListComp, ast.SetComp,
                    ast.DictComp, ast.GeneratorExp,
                ),
            ):
                has_loop = True

            if _is_input_call(node):
                has_input = True

            if isinstance(node, ast.If) and _is_main_guard(node):
                has_guard = True

    if requires_cli and not (has_input and has_guard):
        issues.append(
            "Required stdin CLI is incomplete: "
            "add input() and a guarded entry point."
        )

    if prohibits_loops and has_loop:
        issues.append(
            "Prohibited loop found: "
            "the requirement explicitly disallows loops."
        )

    if policy.is_simple_task:
        extra_files = max(
            0,
            len(artifact.files) - policy.maximum_source_files,
        )

        if extra_files:
            issues.append(
                "Simple task contains unnecessary source files."
            )

        if total_lines > policy.maximum_recommended_lines:
            score -= min(
                30,
                (total_lines - policy.maximum_recommended_lines) // 5,
            )
            issues.append(f"Simple task is too long: {total_lines} lines.")
        elif total_lines <= 60:
            score += 12
        else:
            score += 5

        if total_classes and not class_requested:
            score -= total_classes * 20
            issues.append("Simple task uses unrequested classes.")

        if total_imports > 2:
            score -= (total_imports - 2) * 5
            issues.append("Simple task contains unnecessary imports.")

        if total_functions > 5:
            score -= (total_functions - 5) * 4
            issues.append("Simple task contains too many functions.")

        if total_statements > 50:
            score -= min(20, (total_statements - 50) // 2)
            issues.append("Simple task contains unnecessary logic.")

    elif len(artifact.files) <= 10:
        score += 2

    if _has_blocking_issues(issues):
        return 0, issues

    return max(score, 0), issues


def generate_candidate(
    requirement: str,
    profile: TaskProfile,
    plan: ImplementationPlan,
    model: ModelConfig,
) -> CandidateResult:
    started = time.perf_counter()

    try:
        artifact = remove_candidate_tests(
            create_code(
                requirement=requirement,
                profile=profile,
                plan=plan,
                model_id=model.model_id,
            )
        )

        score, issues = validate_candidate(
            artifact, requirement, profile
        )
        valid = _candidate_is_valid(artifact, score, issues)

        return CandidateResult(
            model_id=model.model_id,
            display_name=model.display_name,
            provider=model.provider,
            role=model.primary_role,
            success=valid,
            duration_seconds=round(time.perf_counter() - started, 2),
            artifact=artifact,
            validation_score=score,
            validation_issues=tuple(issues),
            error=(
                None
                if valid
                else "Candidate failed deterministic validation."
            ),
            failure_type=None if valid else "validation",
        )

    except Exception as error:
        return CandidateResult(
            model_id=model.model_id,
            display_name=model.display_name,
            provider=model.provider,
            role=model.primary_role,
            success=False,
            duration_seconds=round(time.perf_counter() - started, 2),
            artifact=None,
            validation_score=0,
            validation_issues=(),
            error=str(error),
            failure_type="generation",
        )


def generate_candidates(
    requirement: str,
    profile: TaskProfile,
    plan: ImplementationPlan,
    models: Sequence[ModelConfig],
    on_candidate: Callable[[CandidateResult], None] | None = None,
) -> list[CandidateResult]:
    if not models:
        raise RuntimeError(
            "No candidate models were selected by the router."
        )

    results: list[CandidateResult] = []

    with ThreadPoolExecutor(
        max_workers=min(len(models), MAX_PARALLEL_MODELS),
        thread_name_prefix="model-candidate",
    ) as executor:
        futures = [
            executor.submit(
                generate_candidate,
                requirement,
                profile,
                plan,
                model,
            )
            for model in models
        ]

        for future in as_completed(futures):
            result = future.result()
            results.append(result)

            if on_candidate is not None:
                on_candidate(result)

    priorities = {
        model.model_id: model.priority
        for model in models
    }

    results.sort(
        key=lambda candidate: priorities.get(
            candidate.model_id, 999
        )
    )

    return results


def _valid_candidates(
    candidates: Sequence[CandidateResult],
) -> list[CandidateResult]:
    return [
        candidate
        for candidate in candidates
        if candidate.success
        and _candidate_is_valid(
            candidate.artifact,
            candidate.validation_score,
            candidate.validation_issues,
        )
    ]


def _artifact_payload(
    artifact: CodeArtifact | None,
    limit: int = MAX_RECOVERY_CONTENT,
) -> dict[str, object]:
    if artifact is None:
        return {"files": [], "notes": []}

    files = []
    used = 0

    for file in artifact.files:
        remaining = limit - used
        if remaining <= 0:
            break

        content = file.content[:remaining]
        used += len(content)

        files.append({
            "path": file.path,
            "content": content,
        })

    return {
        "files": files,
        "notes": list(artifact.notes),
    }


def _artifact_from_response(
    response: str,
) -> CodeArtifact:
    parsed = parse_model_artifact(response)

    artifact = CodeArtifact(
        files=[
            GeneratedFile(
                path=validate_file_path(file.path),
                content=file.content,
            )
            for file in parsed.files
        ],
        notes=list(parsed.notes),
    )

    return remove_candidate_tests(artifact)


def _recover_candidate(
    candidate: CandidateResult,
    requirement: str,
    profile: TaskProfile,
    plan: ImplementationPlan,
    recovery_model: ModelConfig,
) -> CandidateResult:
    started = time.perf_counter()
    current = candidate

    for attempt in range(
        1, MAX_CANDIDATE_RECOVERY_ATTEMPTS + 1
    ):
        prompt = f"""
Repair this rejected application candidate.

ORIGINAL REQUIREMENT:
{requirement}

IMPLEMENTATION PLAN:
{json.dumps(asdict(plan), indent=2)}

VALIDATION ISSUES:
{json.dumps(list(current.validation_issues), indent=2)}

PREVIOUS ERROR:
{current.error or ""}

CURRENT FILES:
{json.dumps(_artifact_payload(current.artifact), indent=2)}

Return complete application files, not patches.
Fix the reported problems while preserving the original requirements.
Do not generate tests or weaken validation.
For JSON persistence, implement both reading and writing.
For an expense tracker, implement coherent add, list and delete operations.
Validate amounts before storing them.
Respect explicitly requested filenames and single-file requirements.

Return only JSON:
{{
  "files": [
    {{"path": "relative_file.py", "content": "complete source code"}}
  ],
  "notes": ["short repair explanation"]
}}
""".strip()

        try:
            response = generate_response(
                prompt=prompt,
                model_id=recovery_model.model_id,
                system_prompt=(
                    "Repair application source using the supplied errors. "
                    "Return complete files as valid JSON."
                ),
                response_format="json",
                max_tokens=4096,
                context_size=8192,
            )

            artifact = _artifact_from_response(response)
            score, issues = validate_candidate(
                artifact, requirement, profile
            )
            valid = _candidate_is_valid(artifact, score, issues)

            current = replace(
                current,
                artifact=artifact,
                validation_score=score,
                validation_issues=tuple(issues),
                success=valid,
                error=(
                    None
                    if valid
                    else (
                        f"Recovery attempt {attempt} failed "
                        "deterministic validation."
                    )
                ),
                failure_type=None if valid else "validation",
                recovery_model_id=recovery_model.model_id,
                recovery_attempts=attempt,
            )

        except Exception as error:
            current = replace(
                current,
                success=False,
                error=f"Recovery attempt {attempt} failed: {error}",
                failure_type="generation",
                recovery_model_id=recovery_model.model_id,
                recovery_attempts=attempt,
            )

        if current.success:
            break

    return replace(
        current,
        duration_seconds=round(
            candidate.duration_seconds
            + time.perf_counter()
            - started,
            2,
        ),
    )


def _recover_when_all_failed(
    candidates: list[CandidateResult],
    requirement: str,
    profile: TaskProfile,
    plan: ImplementationPlan,
    on_candidate: Callable[[CandidateResult], None] | None = None,
) -> list[CandidateResult]:
    if _valid_candidates(candidates):
        return candidates

    reviewer = get_reviewer_model()
    results = list(candidates)

    for index, candidate in enumerate(results):
        recovered = _recover_candidate(
            candidate=candidate,
            requirement=requirement,
            profile=profile,
            plan=plan,
            recovery_model=reviewer,
        )

        results[index] = recovered

        if on_candidate is not None:
            on_candidate(recovered)

        if recovered.success:
            return results

    return results


def artifact_for_review(
    artifact: CodeArtifact,
) -> dict[str, object]:
    return _artifact_payload(
        artifact,
        MAX_REVIEW_CONTENT_PER_CANDIDATE,
    )


def _candidate_failure_text(
    candidate: CandidateResult,
) -> str:
    error = candidate.error or "Unknown candidate failure."

    if candidate.validation_issues:
        details = "; ".join(candidate.validation_issues)

        if details not in error:
            error = f"{error} Issues: {details}"

    return f"- {candidate.model_id}: {error}"


def choose_fallback_candidate(
    candidates: Sequence[CandidateResult],
) -> CandidateResult:
    valid = _valid_candidates(candidates)

    if not valid:
        errors = "\n".join(
            _candidate_failure_text(candidate)
            for candidate in candidates
        )

        raise RuntimeError(
            "All model candidates failed validation "
            f"after automatic recovery:\n{errors}"
        )

    return max(
        valid,
        key=lambda candidate: (
            candidate.validation_score,
            -len(
                candidate.artifact.files
                if candidate.artifact else []
            ),
            -sum(
                len(file.content.splitlines())
                for file in (
                    candidate.artifact.files
                    if candidate.artifact else []
                )
            ),
            -candidate.duration_seconds,
        ),
    )


def review_candidates(
    requirement: str,
    profile: TaskProfile,
    plan: ImplementationPlan,
    candidates: Sequence[CandidateResult],
    use_ai_reviewer: bool,
) -> tuple[CandidateResult, str]:
    valid = _valid_candidates(candidates)
    selected = choose_fallback_candidate(candidates)

    if not use_ai_reviewer or len(valid) == 1:
        return selected, (
            "Selected the valid candidate with the strongest "
            "static score, preferring smaller implementations."
        )

    payload = [
        {
            "model_id": candidate.model_id,
            "display_name": candidate.display_name,
            "recovery_model_id": candidate.recovery_model_id,
            "validation_score": candidate.validation_score,
            "validation_issues": list(candidate.validation_issues),
            "artifact": artifact_for_review(candidate.artifact),
        }
        for candidate in valid
        if candidate.artifact is not None
    ]

    prompt = f"""
Choose the strongest implementation from these candidates.

REQUIREMENT:
{requirement}

PLAN:
{json.dumps(asdict(plan), indent=2)}

CANDIDATES:
{json.dumps(payload, indent=2)}

Choose only an exact supplied model_id.
Prioritize requirement coverage, correctness and maintainability.
Static validation does not prove runtime correctness.
Do not reward unnecessary complexity.

Return only JSON:
{{
  "selected_model_id": "exact model ID",
  "reason": "short explanation"
}}
""".strip()

    try:
        response = generate_response(
            prompt=prompt,
            model_id=get_reviewer_model().model_id,
            system_prompt=(
                "You are a code reviewer. Select only a supplied "
                "candidate and return valid JSON."
            ),
            response_format="json",
        )

        data = extract_json(response)
        selected_id = str(
            data.get("selected_model_id", "")
        ).strip()

        reason = str(
            data.get("reason", "Selected by the reviewer.")
        ).strip()

        for candidate in valid:
            if candidate.model_id == selected_id:
                return candidate, reason

    except Exception:
        pass

    return selected, (
        "Reviewer selection was unavailable or invalid. "
        "Used deterministic candidate ranking."
    )


def create_ensemble_code(
    requirement: str,
    profile: TaskProfile,
    plan: ImplementationPlan,
    models: Sequence[ModelConfig],
    use_ai_reviewer: bool = True,
    on_candidate: Callable[[CandidateResult], None] | None = None,
) -> EnsembleResult:
    candidates = generate_candidates(
        requirement=requirement,
        profile=profile,
        plan=plan,
        models=models,
        on_candidate=on_candidate,
    )

    candidates = _recover_when_all_failed(
        candidates=candidates,
        requirement=requirement,
        profile=profile,
        plan=plan,
        on_candidate=on_candidate,
    )

    selected, reason = review_candidates(
        requirement=requirement,
        profile=profile,
        plan=plan,
        candidates=candidates,
        use_ai_reviewer=use_ai_reviewer,
    )

    if not selected.success or selected.artifact is None:
        raise RuntimeError(
            "Selected candidate has no valid application artifact."
        )

    if _has_blocking_issues(selected.validation_issues):
        raise RuntimeError(
            "Selected candidate contains blocking validation issues."
        )

    return EnsembleResult(
        selected_artifact=remove_candidate_tests(
            selected.artifact
        ),
        selected_model_id=selected.model_id,
        selected_display_name=selected.display_name,
        selection_reason=reason,
        candidates=tuple(candidates),
    )
