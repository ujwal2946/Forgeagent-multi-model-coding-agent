from __future__ import annotations

import difflib
import tempfile
from pathlib import Path
from typing import Any

from fastapi import (
    APIRouter,
    HTTPException,
    Query,
    status,
)
from fastapi.responses import FileResponse

from agents.coder import (
    validate_file_path,
)
from backend.file_service import (
    create_project_archive,
)
from backend.project_repository import (
    get_project,
    list_project_versions,
)


router = APIRouter(
    prefix="/api",
    tags=["project versions"],
)


MAX_DIFF_LINES_PER_FILE = 400


def _get_project_or_404(
    job_id: str,
) -> dict[str, Any]:
    clean_job_id = job_id.strip()

    if not clean_job_id:
        raise HTTPException(
            status_code=(
                status.HTTP_400_BAD_REQUEST
            ),
            detail=(
                "Project job ID cannot be empty."
            ),
        )

    project = get_project(
        clean_job_id
    )

    if project is None:
        raise HTTPException(
            status_code=(
                status.HTTP_404_NOT_FOUND
            ),
            detail=(
                "Project was not found."
            ),
        )

    return project


def _resolve_version_owner(
    project: dict[str, Any],
) -> str:
    return str(
        project.get("root_job_id")
        or project.get("parent_job_id")
        or project.get("job_id")
    )


def _get_version_or_404(
    version_owner_job_id: str,
    version_number: int,
) -> dict[str, Any]:
    versions = list_project_versions(
        version_owner_job_id
    )

    for version in versions:
        if (
            int(
                version.get(
                    "version_number",
                    0,
                )
            )
            == version_number
        ):
            return version

    raise HTTPException(
        status_code=(
            status.HTTP_404_NOT_FOUND
        ),
        detail=(
            f"Project version "
            f"{version_number} was not found."
        ),
    )


def _files_by_path(
    version: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    raw_files = version.get(
        "files",
        [],
    )

    if not isinstance(raw_files, list):
        return {}

    files: dict[
        str,
        dict[str, Any]
    ] = {}

    for raw_file in raw_files:
        if not isinstance(
            raw_file,
            dict,
        ):
            continue

        path = str(
            raw_file.get(
                "path",
                "",
            )
        ).strip()

        if not path:
            continue

        files[path] = raw_file

    return files


def _version_summary(
    version: dict[str, Any],
) -> dict[str, Any]:
    files = _files_by_path(
        version
    )

    result = version.get(
        "result"
    )

    return {
        "version_number": int(
            version.get(
                "version_number",
                0,
            )
        ),
        "instruction": version.get(
            "instruction"
        ),
        "created_at": version.get(
            "created_at"
        ),
        "file_count": len(files),
        "file_paths": sorted(
            files.keys()
        ),
        "result": result,
    }


def _write_version_files(
    version: dict[str, Any],
    destination: Path,
) -> None:
    destination.mkdir(
        parents=True,
        exist_ok=True,
    )

    files = _files_by_path(
        version
    )

    if not files:
        raise ValueError(
            "The selected version contains "
            "no project files."
        )

    for raw_path, file_data in files.items():
        safe_path = validate_file_path(
            raw_path
        )

        target = destination.joinpath(
            *Path(safe_path).parts
        ).resolve()

        try:
            target.relative_to(
                destination.resolve()
            )

        except ValueError as error:
            raise ValueError(
                "Version file attempted to "
                "escape the export directory: "
                f"{safe_path}"
            ) from error

        content = str(
            file_data.get(
                "content",
                "",
            )
        )

        target.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        target.write_text(
            content,
            encoding="utf-8",
        )


@router.get(
    "/projects/{job_id}/versions"
)
def get_project_versions(
    job_id: str,
) -> dict[str, Any]:
    project = _get_project_or_404(
        job_id
    )

    version_owner = (
        _resolve_version_owner(
            project
        )
    )

    versions = list_project_versions(
        version_owner
    )

    return {
        "requested_job_id": job_id,
        "version_owner_job_id": (
            version_owner
        ),
        "version_count": len(
            versions
        ),
        "versions": [
            _version_summary(
                version
            )
            for version in versions
        ],
    }


@router.get(
    "/projects/{job_id}/versions/compare"
)
def compare_project_versions(
    job_id: str,
    from_version: int = Query(
        ge=1,
    ),
    to_version: int = Query(
        ge=1,
    ),
) -> dict[str, Any]:
    if from_version == to_version:
        raise HTTPException(
            status_code=(
                status.HTTP_400_BAD_REQUEST
            ),
            detail=(
                "Select two different versions "
                "to compare."
            ),
        )

    project = _get_project_or_404(
        job_id
    )

    version_owner = (
        _resolve_version_owner(
            project
        )
    )

    old_version = (
        _get_version_or_404(
            version_owner,
            from_version,
        )
    )

    new_version = (
        _get_version_or_404(
            version_owner,
            to_version,
        )
    )

    old_files = _files_by_path(
        old_version
    )

    new_files = _files_by_path(
        new_version
    )

    old_paths = set(
        old_files.keys()
    )

    new_paths = set(
        new_files.keys()
    )

    added_files = sorted(
        new_paths - old_paths
    )

    deleted_files = sorted(
        old_paths - new_paths
    )

    modified_files: list[str] = []
    unchanged_files: list[str] = []
    file_diffs: list[
        dict[str, Any]
    ] = []

    for path in sorted(
        old_paths & new_paths
    ):
        old_content = str(
            old_files[path].get(
                "content",
                "",
            )
        )

        new_content = str(
            new_files[path].get(
                "content",
                "",
            )
        )

        if old_content == new_content:
            unchanged_files.append(
                path
            )
            continue

        modified_files.append(
            path
        )

        diff_lines = list(
            difflib.unified_diff(
                old_content.splitlines(),
                new_content.splitlines(),
                fromfile=(
                    f"v{from_version}/"
                    f"{path}"
                ),
                tofile=(
                    f"v{to_version}/"
                    f"{path}"
                ),
                lineterm="",
            )
        )

        truncated = (
            len(diff_lines)
            > MAX_DIFF_LINES_PER_FILE
        )

        file_diffs.append(
            {
                "path": path,
                "truncated": truncated,
                "diff": "\n".join(
                    diff_lines[
                        :MAX_DIFF_LINES_PER_FILE
                    ]
                ),
            }
        )

    return {
        "job_id": version_owner,
        "from_version": from_version,
        "to_version": to_version,
        "added_files": added_files,
        "deleted_files": deleted_files,
        "modified_files": (
            modified_files
        ),
        "unchanged_files": (
            unchanged_files
        ),
        "file_diffs": file_diffs,
    }


@router.get(
    "/projects/{job_id}/versions/"
    "{version_number}"
)
def get_project_version(
    job_id: str,
    version_number: int,
) -> dict[str, Any]:
    if version_number < 1:
        raise HTTPException(
            status_code=(
                status.HTTP_400_BAD_REQUEST
            ),
            detail=(
                "Version number must be "
                "greater than zero."
            ),
        )

    project = _get_project_or_404(
        job_id
    )

    version_owner = (
        _resolve_version_owner(
            project
        )
    )

    version = _get_version_or_404(
        version_owner,
        version_number,
    )

    return {
        "job_id": version_owner,
        **version,
    }


@router.get(
    "/projects/{job_id}/versions/"
    "{version_number}/download"
)
def download_project_version(
    job_id: str,
    version_number: int,
) -> FileResponse:
    if version_number < 1:
        raise HTTPException(
            status_code=(
                status.HTTP_400_BAD_REQUEST
            ),
            detail=(
                "Version number must be "
                "greater than zero."
            ),
        )

    project = _get_project_or_404(
        job_id
    )

    version_owner = (
        _resolve_version_owner(
            project
        )
    )

    version = _get_version_or_404(
        version_owner,
        version_number,
    )

    try:
        with tempfile.TemporaryDirectory(
            prefix=(
                "forge-agent-version-"
            )
        ) as temporary_directory:
            export_directory = Path(
                temporary_directory
            ).resolve()

            _write_version_files(
                version=version,
                destination=(
                    export_directory
                ),
            )

            archive_path = (
                create_project_archive(
                    job_id=(
                        f"{version_owner[:8]}"
                        f"-v{version_number}"
                    ),
                    project_directory=(
                        export_directory
                    ),
                )
            )

    except (
        OSError,
        ValueError,
    ) as error:
        raise HTTPException(
            status_code=(
                status
                .HTTP_500_INTERNAL_SERVER_ERROR
            ),
            detail=(
                "Could not create version "
                f"archive: {error}"
            ),
        ) from error

    return FileResponse(
        path=archive_path,
        media_type="application/zip",
        filename=(
            "forge-agent-"
            f"{version_owner[:8]}-"
            f"version-{version_number}.zip"
        ),
    )