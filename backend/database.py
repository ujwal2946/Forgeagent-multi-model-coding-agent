from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


BACKEND_DIRECTORY = Path(
    __file__
).resolve().parent

DATA_DIRECTORY = (
    BACKEND_DIRECTORY
    / "data"
)

DATABASE_PATH = (
    DATA_DIRECTORY
    / "coding_agent.db"
)


def get_connection() -> sqlite3.Connection:
    DATA_DIRECTORY.mkdir(
        parents=True,
        exist_ok=True,
    )

    connection = sqlite3.connect(
        DATABASE_PATH,
        timeout=30,
        check_same_thread=False,
    )

    connection.row_factory = (
        sqlite3.Row
    )

    connection.execute(
        "PRAGMA foreign_keys = ON"
    )

    connection.execute(
        "PRAGMA journal_mode = WAL"
    )

    connection.execute(
        "PRAGMA synchronous = NORMAL"
    )

    return connection


@contextmanager
def database_connection() -> Iterator[
    sqlite3.Connection
]:
    connection = get_connection()

    try:
        yield connection
        connection.commit()

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def initialize_database() -> None:
    with database_connection() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS projects (
                job_id TEXT PRIMARY KEY,
                prompt TEXT NOT NULL,
                status TEXT NOT NULL,
                requested_execution_mode TEXT NOT NULL,
                execution_mode TEXT,
                selected_model TEXT,
                selected_model_name TEXT,
                success INTEGER,
                project_directory TEXT,
                data_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS
            index_projects_updated_at
            ON projects(updated_at DESC);

            CREATE INDEX IF NOT EXISTS
            index_projects_status
            ON projects(status);

            CREATE TABLE IF NOT EXISTS
            project_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT NOT NULL,
                version_number INTEGER NOT NULL,
                instruction TEXT,
                files_json TEXT NOT NULL,
                result_json TEXT,
                created_at TEXT NOT NULL,

                FOREIGN KEY(job_id)
                REFERENCES projects(job_id)
                ON DELETE CASCADE,

                UNIQUE(
                    job_id,
                    version_number
                )
            );

            CREATE INDEX IF NOT EXISTS
            index_project_versions_job
            ON project_versions(
                job_id,
                version_number DESC
            );

            CREATE TABLE IF NOT EXISTS
            model_candidates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT NOT NULL,
                model_id TEXT NOT NULL,
                display_name TEXT NOT NULL,
                provider TEXT NOT NULL,
                role TEXT NOT NULL,
                success INTEGER NOT NULL,
                duration_seconds REAL NOT NULL,
                validation_score INTEGER NOT NULL,
                candidate_json TEXT NOT NULL,
                created_at TEXT NOT NULL,

                FOREIGN KEY(job_id)
                REFERENCES projects(job_id)
                ON DELETE CASCADE,

                UNIQUE(
                    job_id,
                    model_id
                )
            );

            CREATE INDEX IF NOT EXISTS
            index_model_candidates_job
            ON model_candidates(job_id);
            """
        )


initialize_database()