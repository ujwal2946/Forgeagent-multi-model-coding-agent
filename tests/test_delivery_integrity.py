from __future__ import annotations

import json
from pathlib import Path

import pytest

from agents.test_repairer import (
    RepairedTestFile as _RepairedTestFile,
    TestRepairAgent as _TestRepairAgent,
    TestRepairResult as _TestRepairResult,
)
from agents.debugger import DebuggerAgent
from orchestrator import CodingAgentOrchestrator
from execution.executor import DockerExecutor


def test_unchanged_test_repair_is_rejected(tmp_path: Path):
    tests = tmp_path / "tests"
    tests.mkdir()
    target = tests / "test_app.py"
    content = "def test_value():\n    assert True\n"
    target.write_text(content, encoding="utf-8")

    result = _TestRepairResult(
        files=[_RepairedTestFile("tests/test_app.py", content)],
        explanation="No changes.",
    )

    with pytest.raises(ValueError, match="unchanged test"):
        _TestRepairAgent("unused").apply_repairs(tmp_path, result)


def test_docker_unavailable_is_reported_without_host_execution(
    monkeypatch,
    tmp_path: Path,
):
    def docker_missing(*_args, **_kwargs):
        raise FileNotFoundError()

    monkeypatch.setattr(
        "execution.executor.subprocess.run",
        docker_missing,
    )

    result = DockerExecutor().execute(tmp_path)

    assert result.error_type == "docker_unavailable"
    assert not result.tests_passed


def test_saved_unverified_project_can_be_downloaded(
    monkeypatch,
    tmp_path: Path,
):
    from backend import app as app_module

    archive = tmp_path / "project.zip"
    archive.write_bytes(b"zip")

    monkeypatch.setattr(
        app_module,
        "_require_project",
        lambda _job_id: (
            "job-id",
            {
                "status": "verification_failed",
                "success": False,
                "download_available": True,
                "project_directory": str(tmp_path),
            },
        ),
    )
    monkeypatch.setattr(
        app_module,
        "create_project_archive",
        lambda **_kwargs: archive,
    )

    response = app_module.download_project("job-id")

    assert response.status_code == 200


def test_debugger_rejects_the_empty_file_response_from_the_failed_job():
    # The persisted failure says the debugger response parsed to an empty
    # files list. This is the exact protocol shape that produces that error.
    response = json.dumps({
        "explanation": "The failure is in the protected test import.",
        "files": [],
    })

    with pytest.raises(ValueError, match="returned no project files"):
        DebuggerAgent("unused")._parse_response(response)


def test_test_repair_rejects_the_failed_job_test_harness():
    broken_test = '''import pytest
from main import main, count_vowels
from unittest.mock import patch, StringIO


@pytest.mark.parametrize("text, expected", [("Hello", 2)])
def test_main(text, expected, input_text_fixture, output_text_fixture):
    with patch("builtins.input", input_text_fixture):
        main()
    assert output_text_fixture.getvalue() == str(expected)
'''
    response = json.dumps({
        "explanation": "repair",
        "files": [{
            "path": "tests/test_application.py",
            "content": broken_test,
        }],
    })

    with pytest.raises(ValueError, match="invalid test harness"):
        _TestRepairAgent("unused")._parse_response(
            response=response,
            current_tests={"tests/test_application.py": "old = True\n"},
            requirement="Create a Python vowel-counting CLI.",
            source_files={"main.py": "def main():\n    pass\n"},
        )


def test_test_import_collection_failure_is_routed_to_test_repair():
    result = type("Execution", (), {
        "stdout": "ERROR collecting tests/test_application.py\n"
        "E ImportError: cannot import name 'StringIO' from 'unittest.mock'",
        "stderr": "",
    })()

    assert CodingAgentOrchestrator._is_likely_test_defect(result)


def test_correct_source_with_wrong_expected_value_is_a_behavioral_diagnosis():
    result = type("Execution", (), {
        "stdout": "E       assert 2 == 3\nE        +  where 2 = count_vowels('test text')",
        "stderr": "",
    })()

    assert CodingAgentOrchestrator._is_behavioral_assertion_failure(result)
    assert not CodingAgentOrchestrator._is_likely_test_defect(result)


def test_behavioral_repair_cannot_weaken_a_correct_test_without_evidence():
    response = json.dumps({
        "explanation": "Changed expected output to match the observed value.",
        "files": [{
            "path": "tests/test_application.py",
            "content": "from main import count_vowels\n\n\ndef test_count():\n    assert count_vowels('test text') == 2\n",
        }],
    })

    with pytest.raises(ValueError, match="grounded in the requirement and source"):
        _TestRepairAgent("unused")._parse_response(
            response=response,
            current_tests={
                "tests/test_application.py": (
                    "from main import count_vowels\n\n\n"
                    "def test_count():\n"
                    "    assert count_vowels('test text') == 3\n"
                ),
            },
            requirement="Count English vowels case-insensitively.",
            source_files={
                "main.py": (
                    "def count_vowels(text):\n"
                    "    return sum(char.lower() in 'aeiou' for char in text)\n"
                ),
            },
        )
