from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from agents.coder import CodeArtifact, GeneratedFile
from backend.analytics_service import build_analytics_summary
from execution.executor import ExecutionResult
from execution.project_runtime import detect_runtime_from_paths
from execution.web_executor import WebSmokeExecutor, WebSmokeResult
from orchestrator import CodingAgentOrchestrator


def _run_pipeline(
    monkeypatch,
    tmp_path: Path,
    source_files: list[GeneratedFile],
    web_result: WebSmokeResult | None = None,
) -> tuple[object, list[str], list[str]]:
    written_files: list[str] = []
    web_calls: list[str] = []
    artifact = CodeArtifact(source_files, [])
    decision = SimpleNamespace(
        execution_mode="full",
        reason="test routing",
        participating_models=[SimpleNamespace(model_id="test-model")],
        selected_model=SimpleNamespace(model_id="test-model"),
        score=1,
    )

    def save_generated_artifact(artifact, output_directory):
        del output_directory
        for generated_file in artifact.files:
            target = tmp_path / generated_file.path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(generated_file.content, encoding="utf-8")
            written_files.append(generated_file.path)
        return str(tmp_path)

    class FakeWebExecutor:
        def execute(self, project_directory):
            web_calls.append(str(project_directory))
            assert web_result is not None
            return web_result

    monkeypatch.setattr(
        "orchestrator.analyze_requirement",
        lambda _requirement: SimpleNamespace(),
    )
    monkeypatch.setattr("orchestrator.route_model", lambda **_kwargs: decision)
    monkeypatch.setattr(
        "orchestrator.validate_installed_models",
        lambda _model_ids: None,
    )
    monkeypatch.setattr(
        "orchestrator.create_plan",
        lambda **_kwargs: SimpleNamespace(implementation_steps=["implement"]),
    )
    monkeypatch.setattr(
        "orchestrator.create_ensemble_code",
        lambda **_kwargs: SimpleNamespace(
            candidates=[],
            selected_model_id="test-model",
            selected_display_name="Test Model",
            selection_reason="selected",
            selected_artifact=artifact,
        ),
    )
    monkeypatch.setattr(
        "orchestrator.save_artifact",
        save_generated_artifact,
    )
    monkeypatch.setattr(
        "orchestrator.WebSmokeExecutor",
        FakeWebExecutor,
    )

    result = CodingAgentOrchestrator(
        requested_execution_mode="full",
    ).run("Generate a small application.")
    return result, written_files, web_calls


def test_runtime_selection_routes_only_root_static_site():
    static = detect_runtime_from_paths([
        "index.html",
        "styles/site.css",
        "scripts/site.js",
    ])
    python = detect_runtime_from_paths(["main.py", "helpers.py"])
    mixed = detect_runtime_from_paths(["index.html", "main.py"])

    assert static.kind == "static_web"
    assert static.entry_point == "index.html"
    assert python.kind == "python"
    assert mixed.kind == "unsupported"
    assert "Mixed-runtime" in mixed.reason


@pytest.mark.parametrize(
    ("files", "expected_kind"),
    [
        (["index.html", "site.css"], "static_web"),
        (["main.py"], "python"),
        (["index.html", "app.py"], "unsupported"),
    ],
)
def test_runtime_selection_is_deterministic(files, expected_kind):
    assert detect_runtime_from_paths(files).kind == expected_kind


def test_static_site_runs_browser_smoke_without_generating_pytest(
    monkeypatch,
    tmp_path,
):
    smoke_result = WebSmokeResult(
        exit_code=0,
        stdout=json.dumps({
            "success": True,
            "verification_level": "static_browser_smoke",
            "message": "Browser smoke passed; functional behavior was not tested.",
        }),
        stderr="",
    )
    monkeypatch.setattr(
        "orchestrator.generate_tests",
        lambda **_kwargs: pytest.fail("Static websites must not generate pytest tests."),
    )

    result, _, web_calls = _run_pipeline(
        monkeypatch,
        tmp_path,
        [GeneratedFile("index.html", "<h1>Welcome</h1>")],
        smoke_result,
    )

    assert result.success
    assert result.status == "completed"
    assert result.verification_level == "static_browser_smoke"
    assert "functional behavior was not tested" in result.verification_message
    assert result.test_files == []
    assert web_calls == [str(tmp_path)]


def test_static_site_smoke_failure_is_not_reported_as_verified(
    monkeypatch,
    tmp_path,
):
    smoke_result = WebSmokeResult(
        exit_code=1,
        stdout=json.dumps({
            "success": False,
            "verification_level": "static_browser_smoke",
            "message": "Browser smoke found a failed local request.",
        }),
        stderr="",
        error_type="smoke_check_failed",
    )

    result, _, web_calls = _run_pipeline(
        monkeypatch,
        tmp_path,
        [GeneratedFile("index.html", "<h1>Welcome</h1>")],
        smoke_result,
    )

    assert not result.success
    assert result.status == "verification_failed"
    assert result.verification_level == "static_browser_smoke"
    assert "failed local request" in result.verification_message
    assert web_calls == [str(tmp_path)]


def test_mixed_python_and_static_site_is_rejected(monkeypatch, tmp_path):
    result, _, web_calls = _run_pipeline(
        monkeypatch,
        tmp_path,
        [
            GeneratedFile("index.html", "<h1>Welcome</h1>"),
            GeneratedFile("main.py", "print('hello')"),
        ],
    )

    assert not result.success
    assert result.status == "execution_unsupported"
    assert "Mixed-runtime" in result.error
    assert web_calls == []


def test_python_project_still_uses_pytest_docker_path(monkeypatch, tmp_path):
    web_calls: list[str] = []
    monkeypatch.setattr(
        "orchestrator.get_testing_model",
        lambda: SimpleNamespace(model_id="test-model"),
    )
    monkeypatch.setattr(
        "orchestrator.read_project_files",
        lambda _directory: [],
    )
    monkeypatch.setattr(
        "orchestrator.generate_tests",
        lambda **_kwargs: SimpleNamespace(
            files=[SimpleNamespace(path="tests/test_main.py")],
            test_cases=["main behavior"],
        ),
    )
    monkeypatch.setattr("orchestrator.save_tests", lambda **_kwargs: None)
    monkeypatch.setattr(
        "orchestrator.validate_project",
        lambda _directory: SimpleNamespace(issues=[]),
    )

    class FakeDockerExecutor:
        def execute(self, _project_directory):
            return ExecutionResult(0, "1 passed", "")

    monkeypatch.setattr("orchestrator.DockerExecutor", FakeDockerExecutor)
    monkeypatch.setattr(
        "orchestrator.WebSmokeExecutor",
        lambda: SimpleNamespace(
            execute=lambda directory: web_calls.append(str(directory))
        ),
    )

    result, _, _ = _run_pipeline(
        monkeypatch,
        tmp_path,
        [GeneratedFile("main.py", "def answer():\n    return 42\n")],
    )

    assert result.success
    assert result.status == "completed"
    assert result.verification_level == "automated_tests"
    assert result.test_files == ["tests/test_main.py"]
    assert web_calls == []


def test_web_executor_keeps_docker_sandbox_restrictions(
    monkeypatch,
    tmp_path,
):
    project_directory = tmp_path / "site"
    project_directory.mkdir()
    (project_directory / "index.html").write_text(
        "<h1>Welcome</h1>",
        encoding="utf-8",
    )
    executor = WebSmokeExecutor()
    commands: list[list[str]] = []
    monkeypatch.setattr(executor, "_check_docker", lambda: None)
    monkeypatch.setattr(executor, "_check_image", lambda: None)
    monkeypatch.setattr(
        "execution.web_executor.subprocess.run",
        lambda command, **_kwargs: (
            commands.append(command)
            or SimpleNamespace(
                returncode=0,
                stdout='{"success": true}',
                stderr="",
            )
        ),
    )

    result = executor.execute(project_directory)
    command = commands[0]
    mounts = [
        command[index + 1]
        for index, value in enumerate(command[:-1])
        if value == "--mount"
    ]

    assert result.browser_smoke_passed
    assert command[command.index("--network") + 1] == "none"
    assert command[command.index("--cap-drop") + 1] == "ALL"
    assert command[command.index("--cap-add") + 1] == "SYS_CHROOT"
    assert "--read-only" in command
    assert (
        str(project_directory.resolve()).replace("\\", "/")
        in mounts[0].replace("\\", "/")
    )
    assert mounts[0].endswith("target=/workspace,readonly")
    assert (
        str(executor.runtime_directory).replace("\\", "/")
        in mounts[1].replace("\\", "/")
    )
    assert mounts[1].endswith("target=/runner,readonly")
    assert (
        f"seccomp={executor.runtime_directory / 'seccomp_profile.json'}"
        in command
    )
    assert "--no-sandbox" not in command

    dockerfile = (
        executor.runtime_directory / "Dockerfile"
    ).read_text(encoding="utf-8")
    smoke_script = (
        executor.runtime_directory / "web_smoke_check.py"
    ).read_text(encoding="utf-8")
    assert "USER runner" in dockerfile
    assert "chromium_sandbox=True" in smoke_script


def test_analytics_test_pass_rate_excludes_browser_smoke_results():
    summary = build_analytics_summary([
        {
            "success": True,
            "verification_level": "static_browser_smoke",
        },
        {
            "success": True,
            "verification_level": "automated_tests",
        },
        {
            "success": False,
            "verification_level": "automated_tests",
        },
    ])

    assert summary["success_rate_percent"] == pytest.approx(66.67)
    assert summary["verified_test_pass_rate_percent"] == 50.0
