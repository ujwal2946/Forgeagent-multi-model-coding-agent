from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import HTTPException
from starlette.responses import FileResponse

from backend import app as app_module
from backend import file_service


@pytest.fixture
def preview_site(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> tuple[Path, Path]:
    runs_root = tmp_path / "generated" / "runs"
    project_directory = runs_root / "preview-project"
    (project_directory / "assets").mkdir(parents=True)
    (project_directory / "index.html").write_text(
        '<link rel="stylesheet" href="assets/site.css">'
        "<h1>Preview</h1>",
        encoding="utf-8",
    )
    (project_directory / "assets" / "site.css").write_text(
        "body { color: rebeccapurple; }",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        file_service,
        "generated_runs_root",
        lambda: runs_root.resolve(),
    )
    monkeypatch.setattr(
        app_module,
        "_require_project",
        lambda job_id: (
            job_id,
            {"project_directory": str(project_directory)},
        ),
    )

    return project_directory, runs_root


def test_preview_route_serves_entry_point_and_relative_assets(preview_site):
    _, _ = preview_site

    page = app_module.preview_project_file("job-1", "index.html")
    stylesheet = app_module.preview_project_file(
        "job-1",
        "assets/site.css",
    )

    assert isinstance(page, FileResponse)
    assert page.media_type == "text/html"
    assert Path(page.path).read_text(encoding="utf-8").endswith(
        "<h1>Preview</h1>"
    )
    assert page.headers["x-content-type-options"] == "nosniff"
    assert page.headers["cache-control"] == "no-store"
    assert isinstance(stylesheet, FileResponse)
    assert stylesheet.media_type == "text/css"
    assert "rebeccapurple" in Path(stylesheet.path).read_text(
        encoding="utf-8"
    )


def test_preview_route_returns_not_found_for_missing_file(preview_site):
    _, _ = preview_site

    with pytest.raises(HTTPException) as error:
        app_module.preview_project_file(
            "job-1",
            "assets/missing.png",
        )
    assert error.value.status_code == 404


@pytest.mark.parametrize(
    "relative_path",
    [
        "%2E%2E%2Fsecret.css",
        "%2Fetc%2Fpasswd",
        "assets%5C..%5Csecret.css",
        ".hidden.css",
        "secret.py",
    ],
)
def test_preview_route_rejects_invalid_paths(
    preview_site,
    relative_path: str,
):
    _, _ = preview_site
    decoded_path = relative_path.replace("%2E", ".").replace(
        "%2F",
        "/",
    ).replace("%5C", "\\")
    with pytest.raises(HTTPException) as error:
        app_module.preview_project_file("job-1", decoded_path)
    assert error.value.status_code == 400


def test_preview_route_rejects_project_directory_outside_generated_runs(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    runs_root = tmp_path / "generated" / "runs"
    external_project = tmp_path / "outside" / "project"
    external_project.mkdir(parents=True)
    (external_project / "index.html").write_text(
        "<h1>Private</h1>",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        file_service,
        "generated_runs_root",
        lambda: runs_root.resolve(),
    )
    monkeypatch.setattr(
        app_module,
        "_require_project",
        lambda _job_id: (
            "job-1",
            {"project_directory": str(external_project)},
        ),
    )

    with pytest.raises(HTTPException) as error:
        app_module.preview_project_file("job-1", "index.html")
    assert error.value.status_code == 404


def test_preview_route_rejects_symlink_that_escapes_project(
    preview_site,
    tmp_path: Path,
):
    project_directory, _ = preview_site
    outside_file = tmp_path / "outside.css"
    outside_file.write_text("body { color: red; }", encoding="utf-8")
    link = project_directory / "assets" / "external.css"

    try:
        link.symlink_to(outside_file)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is not available in this environment.")

    with pytest.raises(HTTPException) as error:
        app_module.preview_project_file(
            "job-1",
            "assets/external.css",
        )
    assert error.value.status_code == 404
