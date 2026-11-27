from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from backend.database import (
    database_connection,
)


def _utc_now() -> str:
    return datetime.now(
        timezone.utc
    ).isoformat()


def initialize_experiment_table() -> None:
    with database_connection() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS experiments (
                experiment_id TEXT PRIMARY KEY,
                prompt TEXT NOT NULL,
                status TEXT NOT NULL,
                baseline_model TEXT NOT NULL,
                proposed_mode TEXT NOT NULL,
                data_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS
            index_experiments_updated_at
            ON experiments(updated_at DESC);

            CREATE INDEX IF NOT EXISTS
            index_experiments_status
            ON experiments(status);
            """
        )


def save_experiment(
    experiment: dict[str, Any],
) -> None:
    initialize_experiment_table()

    experiment_id = str(
        experiment["experiment_id"]
    )

    existing = get_experiment(
        experiment_id
    )

    created_at = (
        str(
            existing.get(
                "created_at"
            )
        )
        if existing
        else _utc_now()
    )

    updated_at = _utc_now()

    stored = dict(experiment)
    stored["created_at"] = created_at
    stored["updated_at"] = updated_at

    data_json = json.dumps(
        stored,
        ensure_ascii=False,
        default=str,
        separators=(",", ":"),
    )

    with database_connection() as connection:
        connection.execute(
            """
            INSERT INTO experiments (
                experiment_id,
                prompt,
                status,
                baseline_model,
                proposed_mode,
                data_json,
                created_at,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(experiment_id)
            DO UPDATE SET
                prompt = excluded.prompt,
                status = excluded.status,
                baseline_model =
                    excluded.baseline_model,
                proposed_mode =
                    excluded.proposed_mode,
                data_json = excluded.data_json,
                updated_at = excluded.updated_at
            """,
            (
                experiment_id,
                str(
                    stored.get(
                        "prompt",
                        "",
                    )
                ),
                str(
                    stored.get(
                        "status",
                        "queued",
                    )
                ),
                str(
                    stored.get(
                        "baseline_model",
                        "",
                    )
                ),
                str(
                    stored.get(
                        "proposed_mode",
                        "auto",
                    )
                ),
                data_json,
                created_at,
                updated_at,
            ),
        )


def get_experiment(
    experiment_id: str,
) -> dict[str, Any] | None:
    initialize_experiment_table()

    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT data_json
            FROM experiments
            WHERE experiment_id = ?
            """,
            (experiment_id,),
        ).fetchone()

    if row is None:
        return None

    data = json.loads(
        str(row["data_json"])
    )

    if not isinstance(data, dict):
        return None

    return data


def list_experiments(
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    initialize_experiment_table()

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
            FROM experiments
            ORDER BY updated_at DESC
            LIMIT ?
            OFFSET ?
            """,
            (
                safe_limit,
                safe_offset,
            ),
        ).fetchall()

    experiments: list[
        dict[str, Any]
    ] = []

    for row in rows:
        data = json.loads(
            str(row["data_json"])
        )

        if isinstance(data, dict):
            experiments.append(data)

    return experiments


initialize_experiment_table()