from __future__ import annotations

import json
from datetime import (
    datetime,
    timezone,
)
from typing import Any

from backend.database import (
    database_connection,
    initialize_database,
)


def utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat()
    )


def _serialize(
    value: Any,
) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        default=str,
        separators=(",", ":"),
    )


def _deserialize(
    value: str,
) -> Any:
    return json.loads(value)


def save_project(
    project: dict[str, Any],
    prompt: str | None = None,
) -> None:
    initialize_database()

    job_id = str(
        project["job_id"]
    )

    existing = get_project(
        job_id
    )

    created_at = (
        str(
            existing.get(
                "created_at"
            )
        )
        if existing
        else utc_now()
    )

    updated_at = utc_now()

    stored_prompt = (
        prompt
        if prompt is not None
        else str(
            project.get(
                "prompt",
                existing.get(
                    "prompt",
                    "",
                )
                if existing
                else "",
            )
        )
    )

    stored_project = dict(
        project
    )

    stored_project["prompt"] = (
        stored_prompt
    )

    stored_project["created_at"] = (
        created_at
    )

    stored_project["updated_at"] = (
        updated_at
    )

    success_value = (
        stored_project.get(
            "success"
        )
    )

    if success_value is None:
        database_success = None
    else:
        database_success = (
            1
            if bool(success_value)
            else 0
        )

    with database_connection() as connection:
        connection.execute(
            """
            INSERT INTO projects (
                job_id,
                prompt,
                status,
                requested_execution_mode,
                execution_mode,
                selected_model,
                selected_model_name,
                success,
                project_directory,
                data_json,
                created_at,
                updated_at
            )
            VALUES (
                ?,
                ?,
                ?,
                ?,
                ?,
                ?,
                ?,
                ?,
                ?,
                ?,
                ?,
                ?
            )
            ON CONFLICT(job_id)
            DO UPDATE SET
                prompt = excluded.prompt,
                status = excluded.status,
                requested_execution_mode =
                    excluded.requested_execution_mode,
                execution_mode =
                    excluded.execution_mode,
                selected_model =
                    excluded.selected_model,
                selected_model_name =
                    excluded.selected_model_name,
                success = excluded.success,
                project_directory =
                    excluded.project_directory,
                data_json =
                    excluded.data_json,
                updated_at =
                    excluded.updated_at
            """,
            (
                job_id,
                stored_prompt,
                str(
                    stored_project.get(
                        "status",
                        "queued",
                    )
                ),
                str(
                    stored_project.get(
                        "requested_execution_mode",
                        "auto",
                    )
                ),
                stored_project.get(
                    "execution_mode"
                ),
                stored_project.get(
                    "selected_model"
                ),
                stored_project.get(
                    "selected_model_name"
                ),
                database_success,
                stored_project.get(
                    "project_directory"
                ),
                _serialize(
                    stored_project
                ),
                created_at,
                updated_at,
            ),
        )

    save_model_candidates(
        job_id=job_id,
        candidates=(
            stored_project.get(
                "model_candidates",
                [],
            )
            or []
        ),
    )


def get_project(
    job_id: str,
) -> dict[str, Any] | None:
    initialize_database()

    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT data_json
            FROM projects
            WHERE job_id = ?
            """,
            (
                job_id,
            ),
        ).fetchone()

    if row is None:
        return None

    data = _deserialize(
        str(row["data_json"])
    )

    if not isinstance(
        data,
        dict,
    ):
        return None

    return data


def list_projects(
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    initialize_database()

    safe_limit = max(
        1,
        min(limit, 500),
    )

    safe_offset = max(
        0,
        offset,
    )

    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT data_json
            FROM projects
            ORDER BY updated_at DESC
            LIMIT ?
            OFFSET ?
            """,
            (
                safe_limit,
                safe_offset,
            ),
        ).fetchall()

    projects: list[
        dict[str, Any]
    ] = []

    for row in rows:
        data = _deserialize(
            str(row["data_json"])
        )

        if isinstance(
            data,
            dict,
        ):
            projects.append(data)

    return projects


def delete_project(
    job_id: str,
) -> bool:
    initialize_database()

    with database_connection() as connection:
        cursor = connection.execute(
            """
            DELETE FROM projects
            WHERE job_id = ?
            """,
            (
                job_id,
            ),
        )

        return cursor.rowcount > 0


def save_model_candidates(
    job_id: str,
    candidates: list[
        dict[str, Any]
    ],
) -> None:
    if not candidates:
        return

    initialize_database()
    created_at = utc_now()

    with database_connection() as connection:
        for candidate in candidates:
            model_id = str(
                candidate.get(
                    "model_id",
                    "unknown",
                )
            )

            connection.execute(
                """
                INSERT INTO
                model_candidates (
                    job_id,
                    model_id,
                    display_name,
                    provider,
                    role,
                    success,
                    duration_seconds,
                    validation_score,
                    candidate_json,
                    created_at
                )
                VALUES (
                    ?,
                    ?,
                    ?,
                    ?,
                    ?,
                    ?,
                    ?,
                    ?,
                    ?,
                    ?
                )
                ON CONFLICT(
                    job_id,
                    model_id
                )
                DO UPDATE SET
                    display_name =
                        excluded.display_name,
                    provider =
                        excluded.provider,
                    role =
                        excluded.role,
                    success =
                        excluded.success,
                    duration_seconds =
                        excluded.duration_seconds,
                    validation_score =
                        excluded.validation_score,
                    candidate_json =
                        excluded.candidate_json
                """,
                (
                    job_id,
                    model_id,
                    str(
                        candidate.get(
                            "display_name",
                            model_id,
                        )
                    ),
                    str(
                        candidate.get(
                            "provider",
                            "Local",
                        )
                    ),
                    str(
                        candidate.get(
                            "role",
                            "Candidate",
                        )
                    ),
                    (
                        1
                        if candidate.get(
                            "success",
                            False,
                        )
                        else 0
                    ),
                    float(
                        candidate.get(
                            "duration_seconds",
                            0,
                        )
                        or 0
                    ),
                    int(
                        candidate.get(
                            "validation_score",
                            0,
                        )
                        or 0
                    ),
                    _serialize(
                        candidate
                    ),
                    created_at,
                ),
            )


def get_model_candidates(
    job_id: str,
) -> list[dict[str, Any]]:
    initialize_database()

    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT candidate_json
            FROM model_candidates
            WHERE job_id = ?
            ORDER BY validation_score DESC
            """,
            (
                job_id,
            ),
        ).fetchall()

    candidates: list[
        dict[str, Any]
    ] = []

    for row in rows:
        data = _deserialize(
            str(
                row[
                    "candidate_json"
                ]
            )
        )

        if isinstance(
            data,
            dict,
        ):
            candidates.append(data)

    return candidates


def create_project_version(
    job_id: str,
    files: list[
        dict[str, Any]
    ],
    instruction: str | None = None,
    result: (
        dict[str, Any] | None
    ) = None,
) -> int:
    initialize_database()

    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT COALESCE(
                MAX(version_number),
                0
            ) AS latest_version
            FROM project_versions
            WHERE job_id = ?
            """,
            (
                job_id,
            ),
        ).fetchone()

        latest_version = (
            int(
                row["latest_version"]
            )
            if row is not None
            else 0
        )

        version_number = (
            latest_version + 1
        )

        connection.execute(
            """
            INSERT INTO project_versions (
                job_id,
                version_number,
                instruction,
                files_json,
                result_json,
                created_at
            )
            VALUES (
                ?,
                ?,
                ?,
                ?,
                ?,
                ?
            )
            """,
            (
                job_id,
                version_number,
                instruction,
                _serialize(files),
                (
                    _serialize(result)
                    if result is not None
                    else None
                ),
                utc_now(),
            ),
        )

    return version_number


def list_project_versions(
    job_id: str,
) -> list[dict[str, Any]]:
    initialize_database()

    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT
                version_number,
                instruction,
                files_json,
                result_json,
                created_at
            FROM project_versions
            WHERE job_id = ?
            ORDER BY version_number DESC
            """,
            (
                job_id,
            ),
        ).fetchall()

    versions: list[
        dict[str, Any]
    ] = []

    for row in rows:
        raw_result = row[
            "result_json"
        ]

        versions.append(
            {
                "version_number": int(
                    row[
                        "version_number"
                    ]
                ),
                "instruction": row[
                    "instruction"
                ],
                "files": _deserialize(
                    str(
                        row[
                            "files_json"
                        ]
                    )
                ),
                "result": (
                    _deserialize(
                        str(raw_result)
                    )
                    if raw_result
                    else None
                ),
                "created_at": str(
                    row[
                        "created_at"
                    ]
                ),
            }
        )

    return versions