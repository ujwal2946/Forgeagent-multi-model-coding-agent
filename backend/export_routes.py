from __future__ import annotations

import json
from typing import Any

from fastapi import (
    APIRouter,
    Query,
)
from fastapi.responses import Response

from backend.experiment_repository import (
    list_experiments,
)
from backend.export_service import (
    create_csv,
    experiment_export_rows,
    model_export_rows,
    project_export_rows,
    research_export_payload,
)
from backend.project_repository import (
    list_projects,
)


router = APIRouter(
    prefix="/api",
    tags=["research exports"],
)


def _csv_response(
    content: str,
    filename: str,
) -> Response:
    return Response(
        content=content,
        media_type=(
            "text/csv; charset=utf-8"
        ),
        headers={
            "Content-Disposition": (
                "attachment; "
                f'filename="{filename}"'
            )
        },
    )


@router.get(
    "/exports/projects.csv"
)
def export_projects_csv(
    limit: int = Query(
        default=500,
        ge=1,
        le=500,
    ),
) -> Response:
    projects = list_projects(
        limit=limit,
        offset=0,
    )

    return _csv_response(
        create_csv(
            project_export_rows(
                projects
            )
        ),
        "forge-agent-projects.csv",
    )


@router.get(
    "/exports/experiments.csv"
)
def export_experiments_csv(
    limit: int = Query(
        default=500,
        ge=1,
        le=500,
    ),
) -> Response:
    experiments = list_experiments(
        limit=limit,
        offset=0,
    )

    return _csv_response(
        create_csv(
            experiment_export_rows(
                experiments
            )
        ),
        "forge-agent-experiments.csv",
    )


@router.get(
    "/exports/models.csv"
)
def export_models_csv(
    limit: int = Query(
        default=500,
        ge=1,
        le=500,
    ),
) -> Response:
    projects = list_projects(
        limit=limit,
        offset=0,
    )

    return _csv_response(
        create_csv(
            model_export_rows(
                projects
            )
        ),
        "forge-agent-model-performance.csv",
    )


@router.get(
    "/exports/research-data.json"
)
def export_research_json(
    limit: int = Query(
        default=500,
        ge=1,
        le=500,
    ),
) -> Response:
    projects = list_projects(
        limit=limit,
        offset=0,
    )

    experiments = list_experiments(
        limit=limit,
        offset=0,
    )

    payload: dict[str, Any] = (
        research_export_payload(
            projects=projects,
            experiments=experiments,
        )
    )

    return Response(
        content=json.dumps(
            payload,
            ensure_ascii=False,
            indent=2,
            default=str,
        ),
        media_type=(
            "application/json"
        ),
        headers={
            "Content-Disposition": (
                "attachment; filename="
                '"forge-agent-research-data.json"'
            )
        },
    )