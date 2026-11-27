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

from agents.coder import (
    GeneratedFile,
    validate_file_path,
)
from agents.requirement_analyzer import (
    extract_json,
)
from ollama_client import generate_response


MAX_PROJECT_FILES = 40
MAX_FILE_SIZE = 150_000
MAX_PROJECT_SIZE = 500_000

IGNORED_DIRECTORIES = {
    ".git",
    ".pytest_cache",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
}

EDITABLE_EXTENSIONS = {
    ".py",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".html",
    ".css",
    ".json",
    ".md",
    ".txt",
    ".toml",
    ".yaml",
    ".yml",
}


@dataclass(frozen=True)
class ProjectEditArtifact:
    files: list[GeneratedFile]
    deleted_files: list[str]
    summary: list[str]


@dataclass(frozen=True)
class AppliedProjectEdit:
    updated_files: list[str]
    deleted_files: list[str]
    project_directory: Path


def read_project_for_editing(
    project_directory: str | Path,
) -> list[GeneratedFile]:
    """
    Read the editable files from an existing generated project.
    """
    root = Path(project_directory).resolve()

    if not root.exists():
        raise ValueError(
            "Project directory does not exist: "
            f"{root}"
        )

    if not root.is_dir():
        raise ValueError(
            "Project path is not a directory: "
            f"{root}"
        )

    project_files: list[GeneratedFile] = []
    total_size = 0

    for file_path in sorted(root.rglob("*")):
        if not file_path.is_file():
            continue

        relative_path = file_path.relative_to(
            root
        )

        if any(
            part.lower() in IGNORED_DIRECTORIES
            for part in relative_path.parts
        ):
            continue

        if (
            file_path.suffix.lower()
            not in EDITABLE_EXTENSIONS
        ):
            continue

        try:
            file_size = file_path.stat().st_size

            if file_size > MAX_FILE_SIZE:
                continue

            content = file_path.read_text(
                encoding="utf-8"
            )

        except (
            UnicodeDecodeError,
            OSError,
        ):
            continue

        total_size += len(
            content.encode("utf-8")
        )

        if total_size > MAX_PROJECT_SIZE:
            raise ValueError(
                "The project is too large for "
                "the editing agent."
            )

        project_files.append(
            GeneratedFile(
                path=relative_path.as_posix(),
                content=content,
            )
        )

        if (
            len(project_files)
            > MAX_PROJECT_FILES
        ):
            raise ValueError(
                "The project contains too many "
                "editable files."
            )

    if not project_files:
        raise ValueError(
            "No editable project files were found."
        )

    return project_files


def create_project_edit(
    original_requirement: str,
    edit_instruction: str,
    project_files: list[GeneratedFile],
    model_id: str,
) -> ProjectEditArtifact:
    """
    Ask a model to update an existing project.

    The model must return a complete project snapshot.
    Files omitted accidentally are restored automatically.
    """
    clean_instruction = edit_instruction.strip()

    if not clean_instruction:
        raise ValueError(
            "The edit instruction cannot be empty."
        )

    if not project_files:
        raise ValueError(
            "No project files were provided "
            "to the editing agent."
        )

    existing_files = {
        validate_file_path(file.path): file.content
        for file in project_files
    }

    files_json = json.dumps(
        [
            asdict(file)
            for file in project_files
        ],
        indent=2,
    )

    prompt = f"""
Update the existing software project according to the user's edit
instruction.

ORIGINAL PROJECT REQUIREMENT:
{original_requirement}

USER EDIT INSTRUCTION:
{clean_instruction}

CURRENT PROJECT FILES:
{files_json}

Return exactly one valid JSON object using this structure:

{{
  "files": [
    {{
      "path": "relative/path/to/file.py",
      "content": "complete updated file content"
    }}
  ],
  "deleted_files": [
    "relative/path/to/file.py"
  ],
  "summary": [
    "description of an implemented change"
  ]
}}

Rules:
1. Return a complete project snapshot, not patches or fragments.
2. Include every unchanged file with its original content.
3. Include complete content for every modified file.
4. Add new files only when necessary.
5. Delete a file only when the user request requires deletion.
6. Put deleted paths only in deleted_files.
7. Do not include deleted files in files.
8. Use only relative paths.
9. Never use absolute paths.
10. Never use ../ parent paths.
11. Never generate a real .env file.
12. Preserve existing functionality unless the instruction changes it.
13. Keep the implementation proportional to the request.
14. Do not add unnecessary frameworks or abstractions.
15. Preserve existing tests unless they must change.
16. Add or update tests for newly requested behavior.
17. Do not execute any code.
18. Do not include Markdown fences.
19. Escape newlines correctly inside JSON strings.
20. Return only valid JSON.
"""

    response = generate_response(
        prompt=prompt,
        model_id=model_id,
        system_prompt=(
            "You are a project editing agent. "
            "Modify an existing codebase carefully. "
            "Return a complete updated project snapshot "
            "as valid JSON. Preserve unrelated code."
        ),
        response_format="json",
    )

    data = extract_json(response)

    if not isinstance(data, dict):
        raise ValueError(
            "The editing agent did not return "
            "a JSON object."
        )

    raw_files = data.get(
        "files",
        [],
    )

    raw_deleted_files = data.get(
        "deleted_files",
        [],
    )

    raw_summary = data.get(
        "summary",
        [],
    )

    if not isinstance(raw_files, list):
        raise ValueError(
            "The editing agent returned an invalid "
            "files field."
        )

    if not isinstance(
        raw_deleted_files,
        list,
    ):
        raise ValueError(
            "The editing agent returned an invalid "
            "deleted_files field."
        )

    if not isinstance(raw_summary, list):
        raw_summary = [
            str(raw_summary)
        ]

    deleted_files: list[str] = []
    deleted_set: set[str] = set()

    for raw_path in raw_deleted_files:
        safe_path = validate_file_path(
            str(raw_path)
        )

        if safe_path not in existing_files:
            raise ValueError(
                "The editing agent attempted to "
                "delete a file that does not exist: "
                f"{safe_path}"
            )

        if safe_path in deleted_set:
            continue

        deleted_set.add(safe_path)
        deleted_files.append(safe_path)

    generated_files: list[
        GeneratedFile
    ] = []

    returned_paths: set[str] = set()
    total_size = 0

    for raw_file in raw_files:
        if not isinstance(raw_file, dict):
            raise ValueError(
                "Every edited file must be "
                "a JSON object."
            )

        if "path" not in raw_file:
            raise ValueError(
                "An edited file is missing its path."
            )

        if "content" not in raw_file:
            raise ValueError(
                "An edited file is missing its content."
            )

        safe_path = validate_file_path(
            str(raw_file["path"])
        )

        if safe_path in returned_paths:
            raise ValueError(
                "The editing agent returned a "
                f"duplicate file: {safe_path}"
            )

        if safe_path in deleted_set:
            raise ValueError(
                "A file cannot be returned and deleted "
                f"at the same time: {safe_path}"
            )

        content = str(
            raw_file["content"]
        )

        content_size = len(
            content.encode("utf-8")
        )

        if content_size > MAX_FILE_SIZE:
            raise ValueError(
                "Edited file exceeds the maximum "
                f"size: {safe_path}"
            )

        total_size += content_size

        if total_size > MAX_PROJECT_SIZE:
            raise ValueError(
                "The edited project exceeds the "
                "maximum supported size."
            )

        returned_paths.add(safe_path)

        generated_files.append(
            GeneratedFile(
                path=safe_path,
                content=content,
            )
        )

    # Restore unchanged files accidentally omitted
    # by a smaller local model.
    for path, content in existing_files.items():
        if path in returned_paths:
            continue

        if path in deleted_set:
            continue

        generated_files.append(
            GeneratedFile(
                path=path,
                content=content,
            )
        )

        returned_paths.add(path)

    if not generated_files:
        raise ValueError(
            "The editing agent returned an empty project."
        )

    if (
        len(generated_files)
        > MAX_PROJECT_FILES
    ):
        raise ValueError(
            "The edited project contains too many files."
        )

    changed = bool(deleted_files)

    if not changed:
        for generated_file in generated_files:
            old_content = existing_files.get(
                generated_file.path
            )

            if (
                old_content is None
                or old_content
                != generated_file.content
            ):
                changed = True
                break

    if not changed:
        raise ValueError(
            "The editing agent returned the project "
            "without making any changes."
        )

    summary = [
        str(item).strip()
        for item in raw_summary
        if str(item).strip()
    ]

    if not summary:
        summary = [
            "Applied the requested project changes."
        ]

    generated_files.sort(
        key=lambda file: file.path
    )

    return ProjectEditArtifact(
        files=generated_files,
        deleted_files=deleted_files,
        summary=summary,
    )


def apply_project_edit(
    artifact: ProjectEditArtifact,
    project_directory: str | Path,
) -> AppliedProjectEdit:
    """
    Apply a validated project edit to a generated project directory.
    """
    root = Path(project_directory).resolve()

    if not root.exists():
        raise ValueError(
            "Project directory does not exist: "
            f"{root}"
        )

    if not root.is_dir():
        raise ValueError(
            "Project path is not a directory: "
            f"{root}"
        )

    updated_files: list[str] = []
    deleted_files: list[str] = []

    validated_files: list[
        tuple[str, Path, str]
    ] = []

    for generated_file in artifact.files:
        safe_path = validate_file_path(
            generated_file.path
        )

        relative_parts = PurePosixPath(
            safe_path
        ).parts

        destination = root.joinpath(
            *relative_parts
        ).resolve()

        try:
            destination.relative_to(root)

        except ValueError as error:
            raise ValueError(
                "Edited file attempted to escape "
                f"the project directory: {safe_path}"
            ) from error

        if (
            destination.exists()
            and destination.is_dir()
        ):
            raise ValueError(
                "Edited file path is already "
                f"a directory: {safe_path}"
            )

        validated_files.append(
            (
                safe_path,
                destination,
                generated_file.content,
            )
        )

    validated_deletions: list[
        tuple[str, Path]
    ] = []

    for deleted_path in artifact.deleted_files:
        safe_path = validate_file_path(
            deleted_path
        )

        relative_parts = PurePosixPath(
            safe_path
        ).parts

        destination = root.joinpath(
            *relative_parts
        ).resolve()

        try:
            destination.relative_to(root)

        except ValueError as error:
            raise ValueError(
                "Deleted file attempted to escape "
                f"the project directory: {safe_path}"
            ) from error

        validated_deletions.append(
            (
                safe_path,
                destination,
            )
        )

    # Write all validated files first.
    for (
        safe_path,
        destination,
        content,
    ) in validated_files:
        destination.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        destination.write_text(
            content,
            encoding="utf-8",
        )

        updated_files.append(
            safe_path
        )

    # Delete only explicitly requested project files.
    for (
        safe_path,
        destination,
    ) in validated_deletions:
        if destination.exists():
            if not destination.is_file():
                raise ValueError(
                    "Only project files can be deleted: "
                    f"{safe_path}"
                )

            destination.unlink()

            deleted_files.append(
                safe_path
            )

    return AppliedProjectEdit(
        updated_files=updated_files,
        deleted_files=deleted_files,
        project_directory=root,
    )