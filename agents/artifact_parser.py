from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Collection


DEFAULT_ALLOWED_EXTENSIONS = {
    ".py", ".json", ".md", ".txt", ".toml", ".yaml", ".yml",
    ".html", ".css", ".js", ".jsx", ".ts", ".tsx",
}

DEFAULT_MAX_FILES = 20
DEFAULT_MAX_FILE_SIZE = 100_000


class ArtifactParseError(ValueError):
    """Invalid, incomplete, or unsafe model artifact."""


@dataclass(frozen=True)
class ParsedFile:
    path: str
    content: str


@dataclass(frozen=True)
class ParsedArtifact:
    files: tuple[ParsedFile, ...]
    notes: tuple[str, ...]
    protocol: str


def validate_artifact_path(
    file_path: str,
    allowed_extensions: Collection[str] | None = None,
) -> str:
    if not isinstance(file_path, str):
        raise ArtifactParseError(
            "Generated file path must be a string."
        )

    cleaned = file_path.strip().replace("\\", "/")
    path = PurePosixPath(cleaned)

    if (
        not cleaned
        or not path.parts
        or path.is_absolute()
        or ".." in path.parts
        or any(ord(char) < 32 for char in cleaned)
    ):
        raise ArtifactParseError(
            f"Unsafe generated path: {file_path}"
        )

    reserved = {"CON", "PRN", "AUX", "NUL"}
    reserved.update(
        f"COM{number}" for number in range(1, 10)
    )
    reserved.update(
        f"LPT{number}" for number in range(1, 10)
    )

    for part in path.parts:
        if (
            any(char in part for char in ':*?"<>|')
            or part.endswith((" ", "."))
            or part.split(".", 1)[0].upper() in reserved
        ):
            raise ArtifactParseError(
                f"Unsafe generated path: {file_path}"
            )

    if path.name.lower() == ".env":
        raise ArtifactParseError(
            "Generating a real .env file is not permitted."
        )

    extensions = {
        extension.lower()
        for extension in (
            DEFAULT_ALLOWED_EXTENSIONS
            if allowed_extensions is None
            else allowed_extensions
        )
    }

    if path.suffix.lower() not in extensions:
        raise ArtifactParseError(
            f"Unsupported generated file extension: {file_path}"
        )

    return path.as_posix()


def _strip_response_fence(response: str) -> str:
    """Remove only a complete outer Markdown JSON wrapper."""
    stripped = response.strip()

    match = re.fullmatch(
        r"```(?:json)?[ \t]*\r?\n"
        r"(?P<body>[\s\S]*?)"
        r"\r?\n```",
        stripped,
        flags=re.IGNORECASE,
    )

    return (
        match.group("body").strip()
        if match
        else stripped
    )


def _normalize_source(content: str, path: str) -> str:
    """
    Remove a complete Markdown wrapper around Python source.

    Never decode HTML entities or replace literal backslash escapes.
    Non-Python files are preserved exactly.
    """
    if PurePosixPath(path).suffix.lower() != ".py":
        return content

    match = re.fullmatch(
        r"```(?:python|py)?[ \t]*\r?\n"
        r"(?P<body>[\s\S]*?)"
        r"\r?\n```",
        content.strip(),
        flags=re.IGNORECASE,
    )

    return match.group("body") if match else content


def _unique_keys(
    pairs: list[tuple[str, Any]],
) -> dict[str, Any]:
    result: dict[str, Any] = {}

    for key, value in pairs:
        if key in result:
            raise ArtifactParseError(
                f"Duplicate JSON key: {key!r}"
            )

        result[key] = value

    return result


def _invalid_constant(value: str) -> None:
    raise ArtifactParseError(
        f"Invalid JSON constant: {value}"
    )


def _parse(
    response: str,
    max_files: int,
    max_file_size: int,
    allowed_extensions: Collection[str] | None,
) -> tuple[dict[str, Any], ParsedArtifact]:
    if not isinstance(response, str):
        raise ArtifactParseError(
            "Model response must be a string."
        )

    if not response.strip():
        raise ArtifactParseError(
            "Model response cannot be empty."
        )

    if max_files < 1 or max_file_size < 1:
        raise ValueError(
            "File count and size limits must be positive."
        )

    try:
        data = json.loads(
            _strip_response_fence(response),
            object_pairs_hook=_unique_keys,
            parse_constant=_invalid_constant,
        )
    except json.JSONDecodeError as error:
        raise ArtifactParseError(
            "The model response was not a complete JSON artifact. "
            f"{error.msg} at line {error.lineno}, "
            f"column {error.colno}."
        ) from error

    if not isinstance(data, dict):
        raise ArtifactParseError(
            "Expected one complete JSON object."
        )

    records = data.get("files")

    if not isinstance(records, list):
        raise ArtifactParseError(
            "The model artifact does not contain a valid files list."
        )

    if not records:
        raise ArtifactParseError(
            "The coding agent returned no project files."
        )

    if len(records) > max_files:
        raise ArtifactParseError(
            f"The model returned more than {max_files} files."
        )

    files: list[ParsedFile] = []
    seen: set[str] = set()

    for record in records:
        if not isinstance(record, dict):
            raise ArtifactParseError(
                "Each generated file must be a JSON object."
            )

        if "path" not in record or "content" not in record:
            raise ArtifactParseError(
                "Each generated file requires path and content."
            )

        path = validate_artifact_path(
            record["path"],
            allowed_extensions,
        )

        if path.casefold() in seen:
            raise ArtifactParseError(
                f"Duplicate generated file: {path}"
            )

        content = record["content"]

        if not isinstance(content, str):
            raise ArtifactParseError(
                "Generated file content must be a string."
            )

        content = _normalize_source(content, path)

        if not content.strip():
            raise ArtifactParseError(
                f"Generated file content cannot be empty: {path}"
            )

        if "\x00" in content:
            raise ArtifactParseError(
                f"Null byte in generated content: {path}"
            )

        try:
            size = len(content.encode("utf-8"))
        except UnicodeEncodeError as error:
            raise ArtifactParseError(
                f"Invalid Unicode content: {path}"
            ) from error

        if size > max_file_size:
            raise ArtifactParseError(
                f"Generated file is too large: {path}"
            )

        files.append(
            ParsedFile(
                path=path,
                content=content,
            )
        )
        seen.add(path.casefold())

    raw_notes = data.get("notes", [])

    if raw_notes is None:
        notes = ()
    elif isinstance(raw_notes, list):
        notes = tuple(
            str(note)
            for note in raw_notes
            if str(note).strip()
        )
    else:
        text = str(raw_notes)
        notes = (text,) if text.strip() else ()

    return data, ParsedArtifact(
        files=tuple(files),
        notes=notes,
        protocol="json",
    )


def parse_model_artifact(
    response: str,
    *,
    max_files: int = DEFAULT_MAX_FILES,
    max_file_size: int = DEFAULT_MAX_FILE_SIZE,
    allowed_extensions: Collection[str] | None = None,
) -> ParsedArtifact:
    """
    Parse a complete artifact.

    Structural validity does not imply Python syntax validity
    or functional correctness. Callers must validate those separately.
    """
    _, artifact = _parse(
        response,
        max_files,
        max_file_size,
        allowed_extensions,
    )

    return artifact


def parse_artifact_response(
    response: str,
    *,
    max_files: int = DEFAULT_MAX_FILES,
    max_file_size: int = DEFAULT_MAX_FILE_SIZE,
    allowed_extensions: Collection[str] | None = None,
) -> tuple[dict[str, Any], list[ParsedFile]]:
    """Compatibility API returning metadata and parsed files."""
    original, artifact = _parse(
        response,
        max_files,
        max_file_size,
        allowed_extensions,
    )

    files = list(artifact.files)
    data = dict(original)

    data["files"] = [
        {
            "path": file.path,
            "content": file.content,
        }
        for file in files
    ]
    data["notes"] = list(artifact.notes)
    data["protocol"] = artifact.protocol

    return data, files