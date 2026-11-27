from __future__ import annotations

import json
from dataclasses import (
    asdict,
    dataclass,
)
from pathlib import (
    Path,
    PurePosixPath,
)

from agents.artifact_parser import (
    parse_model_artifact,
    validate_artifact_path,
)
from agents.planner import (
    ImplementationPlan,
)
from agents.requirement_analyzer import (
    TaskProfile,
)
from ollama_client import (
    generate_response,
)


MAX_FILES = 20
MAX_FILE_SIZE = 100_000

ALLOWED_EXTENSIONS = {
    ".py",
    ".json",
    ".md",
    ".txt",
    ".toml",
    ".yaml",
    ".yml",
    ".html",
    ".css",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
}


@dataclass(frozen=True)
class GeneratedFile:
    path: str
    content: str


@dataclass(frozen=True)
class CodeArtifact:
    files: list[GeneratedFile]
    notes: list[str]


@dataclass(frozen=True)
class SimplicityPolicy:
    is_simple_task: bool
    maximum_source_files: int
    maximum_recommended_lines: int
    allow_classes: bool
    allow_external_dependencies: bool
    reason: str


def _real_frameworks(
    profile: TaskProfile,
) -> list[str]:
    return [
        framework
        for framework
        in profile.frameworks
        if (
            framework
            and framework
            .strip()
            .lower()
            not in {
                "none",
                "no framework",
                "n/a",
                "not required",
            }
        )
    ]


def determine_simplicity_policy(
    requirement: str,
    profile: TaskProfile,
) -> SimplicityPolicy:
    requirement_lower = (
        requirement.lower()
    )

    word_count = len(
        requirement.split()
    )

    complex_markers = {
        "website",
        "web application",
        "frontend",
        "backend",
        "api",
        "database",
        "authentication",
        "dashboard",
        "microservice",
        "distributed",
        "deployment",
        "docker",
        "react",
        "fastapi",
        "django",
        "flask",
        "multi-language",
        "multiple languages",
        "full stack",
        "full-stack",
    }

    has_complex_marker = any(
        marker in requirement_lower
        for marker in complex_markers
    )

    requested_operations = sum(
        marker in requirement_lower
        for marker in (
            "add",
            "list",
            "delete",
            "update",
            "create",
            "remove",
        )
    )

    requires_persistence = any(
        marker in requirement_lower
        for marker in (
            "json",
            "persist",
            "storage",
            "store expenses",
            "save expenses",
        )
    )

    is_structured_application = (
        "expense tracker"
        in requirement_lower
        or (
            requires_persistence
            and requested_operations >= 2
        )
    )

    single_file_requested = any(
        marker in requirement_lower
        for marker in (
            "single file",
            "one file",
            "only one file",
        )
    )

    frameworks = _real_frameworks(
        profile
    )

    is_simple = (
        word_count <= 120
        and len(
            profile.languages
        ) <= 1
        and not frameworks
        and not profile.requires_database
        and profile.number_of_components <= 4
        and profile.complexity <= 3
        and not has_complex_marker
        and not is_structured_application
    )

    if is_simple:
        return SimplicityPolicy(
            is_simple_task=True,
            maximum_source_files=1,
            maximum_recommended_lines=100,
            allow_classes=False,
            allow_external_dependencies=False,
            reason=(
                "This is a small, "
                "single-purpose program. "
                "Generate one direct source "
                "file without unnecessary "
                "classes, configuration, "
                "architecture or dependencies."
            ),
        )

    return SimplicityPolicy(
        is_simple_task=False,
        maximum_source_files=(
            1
            if single_file_requested
            else MAX_FILES
        ),
        maximum_recommended_lines=2_000,
        allow_classes=True,
        allow_external_dependencies=True,
        reason=(
            "The requirement needs structured "
            "application behavior. Use only the "
            "files and components required to "
            "implement it correctly."
        ),
    )


def validate_file_path(
    file_path: str,
) -> str:
    return validate_artifact_path(
        file_path,
        allowed_extensions=(
            ALLOWED_EXTENSIONS
        ),
    )


def create_code(
    requirement: str,
    profile: TaskProfile,
    plan: ImplementationPlan,
    model_id: str,
) -> CodeArtifact:
    """
    Generate application source files and pass the complete
    model response through the centralized artifact parser.
    """
    policy = (
        determine_simplicity_policy(
            requirement=requirement,
            profile=profile,
        )
    )

    maximum_files = min(
        MAX_FILES,
        policy.maximum_source_files,
    )

    profile_json = json.dumps(
        asdict(profile),
        indent=2,
    )

    plan_json = json.dumps(
        asdict(plan),
        indent=2,
    )

    simplicity_rules = f"""
SIMPLICITY POLICY:
- Simple task: {policy.is_simple_task}
- Maximum application source files: {policy.maximum_source_files}
- Recommended maximum total lines: {policy.maximum_recommended_lines}
- Classes allowed: {policy.allow_classes}
- External dependencies allowed: {policy.allow_external_dependencies}
- Reason: {policy.reason}
"""

    if policy.is_simple_task:
        simplicity_rules += """
MANDATORY RULES FOR THIS SIMPLE TASK:
- Generate exactly one application source file.
- Use direct functions and if/else logic where appropriate.
- Do not create classes unless explicitly requested.
- Do not use design patterns or package directories.
- Do not generate configuration or documentation files.
- Do not generate requirements.txt or pyproject.toml.
- Do not add logging, dataclasses, protocols or custom exceptions.
- Do not add behavior not requested by the user.
- Keep the implementation short and readable.
- Tests are generated later by the Tester Agent.
"""

    else:
        simplicity_rules += """
MANDATORY RULES FOR THIS STRUCTURED TASK:
- Implement every requested operation.
- Keep related operations inside one coherent API.
- Classes may be used when they make state management clearer.
- Do not split behavior across unrelated duplicate classes.
- If one file is requested, place the complete application in one file.
- If persistence is requested, implement both loading and saving.
- If validation is requested, validate data before storing it.
- Tests are generated later by the Tester Agent.
"""

    prompt = f"""
Generate the application source files required by the user.

ORIGINAL REQUIREMENT:
{requirement}

TASK PROFILE:
{profile_json}

IMPLEMENTATION PLAN:
{plan_json}

{simplicity_rules}

Return exactly one valid JSON object:

{{
  "files": [
    {{
      "path": "relative/path/to/file.py",
      "content": "complete file content"
    }}
  ],
  "notes": [
    "short implementation note"
  ]
}}

GENERAL RULES:
- Implement only behavior explicitly required by the user.
- Prefer the smallest correct implementation.
- Return complete files, never fragments or patches.
- Ensure every Python string, bracket and parenthesis is closed.
- Mentally syntax-check every generated Python file.
- Do not create duplicate implementations.
- Use relative paths only.
- Never use ../ or absolute paths.
- Never generate a real .env file.
- Do not generate tests.
- Do not include Markdown fences inside file content.
- Escape JSON newlines correctly.
- Return valid JSON only.
""".strip()

    response = generate_response(
        prompt=prompt,
        model_id=model_id,
        system_prompt=(
            "You are a disciplined coding "
            "agent. Produce complete, minimal "
            "and syntactically valid source "
            "files. Return only valid JSON."
        ),
        response_format="json",
        max_tokens=4096,
        context_size=8192,
    )

    parsed = parse_model_artifact(
        response,
        max_files=maximum_files,
        max_file_size=MAX_FILE_SIZE,
        allowed_extensions=(
            ALLOWED_EXTENSIONS
        ),
    )

    generated_files = [
        GeneratedFile(
            path=file.path,
            content=file.content,
        )
        for file in parsed.files
    ]

    if policy.is_simple_task:
        total_lines = sum(
            len(
                file.content
                .splitlines()
            )
            for file
            in generated_files
        )

        if (
            total_lines
            > policy
            .maximum_recommended_lines
        ):
            raise ValueError(
                "The coding agent produced "
                "unnecessary complexity. "
                "Simple tasks allow at most "
                f"{policy.maximum_recommended_lines} "
                "lines; received "
                f"{total_lines}."
            )

    notes = list(
        parsed.notes
    )

    if parsed.protocol != "json":
        notes.append(
            "Artifact protocol used: "
            f"{parsed.protocol}."
        )

    return CodeArtifact(
        files=generated_files,
        notes=notes,
    )


def save_artifact(
    artifact: CodeArtifact,
    output_directory: str = (
        "generated/current"
    ),
) -> Path:
    """
    Save validated generated files inside a controlled output
    directory.
    """
    root = Path(
        output_directory
    ).resolve()

    if (
        root.exists()
        and not root.is_dir()
    ):
        raise ValueError(
            "Output path exists as a file "
            "instead of a directory: "
            f"{root}"
        )

    root.mkdir(
        parents=True,
        exist_ok=True,
    )

    for generated_file in (
        artifact.files
    ):
        safe_path = (
            validate_file_path(
                generated_file.path
            )
        )

        target = root.joinpath(
            *PurePosixPath(
                safe_path
            ).parts
        ).resolve()

        try:
            target.relative_to(
                root
            )

        except ValueError as error:
            raise ValueError(
                "Generated file attempted "
                "to escape the output "
                "directory: "
                f"{safe_path}"
            ) from error

        if (
            target.exists()
            and target.is_dir()
        ):
            raise ValueError(
                "Generated file path is "
                "already a directory: "
                f"{safe_path}"
            )

        target.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        target.write_text(
            generated_file.content,
            encoding="utf-8",
        )

    return root