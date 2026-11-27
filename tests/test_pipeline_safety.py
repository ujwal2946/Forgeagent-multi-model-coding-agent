from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from agents.artifact_parser import parse_artifact_response
from agents.coder import CodeArtifact, GeneratedFile
from agents.ensemble import _candidate_is_valid, validate_candidate
from agents.requirement_analyzer import TaskProfile
from agents.tester import (
    TestArtifact as _TestArtifact,
    TestFile as _TestFile,
    _validate_artifact,
    generate_tests,
)
from models.registry import get_ensemble_models
from models.router import route_model
from ollama_client import OllamaTruncatedResponseError, generate_response
from orchestrator import CodingAgentOrchestrator
from execution.executor import ExecutionResult


def _python_profile() -> TaskProfile:
    return TaskProfile(
        "function", ["Python"], [], 1, 1, 1, False, True, False
    )


def test_parser_normalizes_safe_json_artifacts():
    response = json.dumps({
        "files": [{
            "path": r"src\main.py",
            "content": "```python\ndef main():\n    return 1\n```",
        }],
    })

    _, files = parse_artifact_response(response)

    assert files[0].path == "src/main.py"
    assert files[0].content == "def main():\n    return 1"


@pytest.mark.parametrize("path", ["../escape.py", "/absolute.py", r"C:\\x.py"])
def test_parser_rejects_unsafe_paths(path: str):
    with pytest.raises(ValueError, match="Unsafe"):
        parse_artifact_response(json.dumps({
            "files": [{"path": path, "content": "print('safe')"}],
        }))


@pytest.mark.parametrize("field", ["path", "content"])
def test_parser_rejects_invalid_file_records(field: str):
    record = {"path": "main.py", "content": "print('ok')"}
    record[field] = 42

    with pytest.raises(ValueError, match="must be a string"):
        parse_artifact_response(json.dumps({"files": [record]}))


def test_parser_rejects_partial_and_duplicate_artifacts():
    with pytest.raises(ValueError, match="complete JSON"):
        parse_artifact_response('{"files": [{"path": "main.py"')

    with pytest.raises(ValueError, match="Duplicate"):
        parse_artifact_response(json.dumps({"files": [
            {"path": "a.py", "content": "x = 1"},
            {"path": "a.py", "content": "x = 2"},
        ]}))


def test_truncated_ollama_responses_are_never_returned(monkeypatch):
    class Response:
        status_code = 200
        ok = True

        def json(self):
            return {
                "message": {"content": '{"files": ['},
                "done": True,
                "done_reason": "length",
                "eval_count": 4096,
                "prompt_eval_count": 10,
            }

    monkeypatch.setattr("ollama_client.requests.post", lambda *_a, **_k: Response())

    with pytest.raises(OllamaTruncatedResponseError):
        generate_response("return JSON", "test-model", max_tokens=4096, context_size=8192)


def test_ollama_request_metadata_contains_no_prompt_and_counts_tokens(monkeypatch):
    class Response:
        status_code = 200
        ok = True

        def json(self):
            return {
                "message": {"content": "complete response"},
                "done": True,
                "done_reason": "stop",
                "eval_count": 17,
            }

    monkeypatch.setattr("ollama_client.requests.post", lambda *_a, **_k: Response())
    events = []

    assert generate_response(
        "do not log this prompt",
        "test-model",
        request_observer=events.append,
    ) == "complete response"

    assert events == [{
        "model_id": "test-model",
        "request_attempt": 1,
        "elapsed_seconds": pytest.approx(0, abs=1),
        "completion_reason": "stop",
        "output_tokens": 17,
    }]
    assert "prompt" not in events[0]


def test_read_timeout_is_observed_without_a_resubmission(monkeypatch):
    calls = []

    def timeout(*_args, **_kwargs):
        calls.append(1)
        raise requests.Timeout()

    monkeypatch.setattr("ollama_client.requests.post", timeout)
    events = []

    with pytest.raises(RuntimeError, match="will not automatically submit"):
        generate_response(
            "return JSON",
            "test-model",
            request_observer=events.append,
        )

    assert calls == [1]
    assert events[0]["completion_reason"] == "read_timeout"
    assert events[0]["output_tokens"] is None


def test_invalid_source_is_not_a_successful_candidate():
    artifact = CodeArtifact(
        [GeneratedFile("main.py", "def broken(:\n    return 1\n")], []
    )

    score, issues = validate_candidate(
        artifact, "Create a Python function.", _python_profile()
    )

    assert any("syntax error" in issue.lower() for issue in issues)
    assert not _candidate_is_valid(artifact, score, issues)


def test_cli_requirement_requires_an_actual_entry_point():
    requirement = "Create a Python CLI that reads an integer from stdin."
    artifact = CodeArtifact(
        [GeneratedFile("main.py", "def parse(value):\n    return int(value)\n")], []
    )

    score, issues = validate_candidate(artifact, requirement, _python_profile())

    assert any("stdin CLI" in issue for issue in issues)
    assert not _candidate_is_valid(artifact, score, issues)


def test_test_validation_requires_imports_and_real_fixture_arguments():
    artifact = _TestArtifact(
        [_TestFile("tests/test_app.py", "def test_value():\n    assert json.loads('[]') == []\n")], []
    )

    issues = _validate_artifact(
        artifact, "Create a Python helper.", [GeneratedFile("app.py", "x = 1\n")]
    )

    assert any("undefined name 'json'" in issue for issue in issues)


def test_test_validation_rejects_patch_decorator_fixture_collisions():
    artifact = _TestArtifact(
        [_TestFile("tests/test_app.py", '''from unittest.mock import patch


@patch("builtins.input")
def test_cli(application):
    assert application is not None
''')], []
    )

    issues = _validate_artifact(
        artifact, "Create an interactive Python program.", [GeneratedFile("main.py", "pass\n")]
    )

    assert any("patch decorators" in issue for issue in issues)


def test_test_validation_rejects_unknown_fixture_and_unavailable_import():
    artifact = _TestArtifact(
        [_TestFile("tests/test_app.py", '''import unavailable_package


def test_value(made_up_fixture):
    assert made_up_fixture is not None
''')], [],
    )

    issues = _validate_artifact(
        artifact, "Create a Python helper.",
        [GeneratedFile("app.py", "x = 1\n")],
    )

    assert any("unavailable_package" in issue for issue in issues)
    assert any("unknown fixture" in issue for issue in issues)


def test_malformed_test_response_fails_instead_of_using_a_smoke_test(monkeypatch):
    monkeypatch.setattr("agents.tester.generate_response", lambda **_k: "not JSON")

    with pytest.raises(ValueError, match="Functional test generation failed"):
        generate_tests(
            "Create a Python helper.",
            [GeneratedFile("helper.py", "def answer():\n    return 42\n")],
            "unused-model",
        )


def test_test_generation_uses_bounded_behavior_batch_requests(monkeypatch):
    calls = []
    events = []
    response = json.dumps({
        "files": [{
                "path": "tests/test_helper_answer.py",
            "content": "def test_value():\n    assert json.loads('[]') == []\n",
        }],
        "test_cases": ["value is parsed"],
    })

    def fake_generate_response(**kwargs):
        calls.append(kwargs)
        kwargs["request_observer"]({
            "model_id": kwargs["model_id"],
            "request_attempt": 1,
            "elapsed_seconds": 1.25,
            "completion_reason": "stop",
            "output_tokens": 42,
        })
        return response

    monkeypatch.setattr("agents.tester.generate_response", fake_generate_response)

    with pytest.raises(
        ValueError,
        match=r"budget exhausted after 2 model request\(s\)",
    ):
        generate_tests(
            "Create a Python helper.",
            [GeneratedFile("helper.py", "def answer():\n    return 42\n")],
            "unused-model",
            request_observer=events.append,
        )

    assert len(calls) == 2
    assert all(call["max_tokens"] == 1536 for call in calls)
    assert all(call["max_request_attempts"] == 1 for call in calls)
    assert all(not call["allow_truncation_retry"] for call in calls)
    assert all(1 <= call["request_timeout_seconds"] <= 300 for call in calls)
    assert "helper.answer" in calls[0]["prompt"]
    assert "Relevant source" in calls[0]["prompt"]
    assert "undefined name 'json'" in calls[1]["prompt"]
    assert [event["test_generation_attempt"] for event in events] == [1, 1, 2, 2]
    assert all(event["batch_purpose"] == "helper.answer" for event in events)


def test_small_task_contract_rejects_duplicate_or_excess_test_cases():
    artifact = _TestArtifact(
        [_TestFile(
            "tests/test_application.py",
            "def test_one():\n    assert 1 == 1\n\n"
            "def test_two():\n    assert 1 == 1\n\n"
            "def test_three():\n    assert 2 == 2\n\n"
            "def test_four():\n    assert 3 == 3\n\n"
            "def test_five():\n    assert 4 == 4\n",
        )],
        [],
    )

    issues = _validate_artifact(
        artifact,
        "Create a small Python helper.",
        [GeneratedFile("helper.py", "def answer():\n    return 42\n")],
        concise_contract=True,
    )

    assert any("2 to 4" in issue for issue in issues)
    assert any("duplicate test cases" in issue for issue in issues)


def test_source_aware_validation_rejects_an_invented_local_import():
    artifact = _TestArtifact(
        [_TestFile(
            "tests/test_application.py",
            "from main import count_vowels\n\n"
            "def test_one():\n    assert count_vowels('a') == 1\n\n"
            "def test_two():\n    assert count_vowels('') == 0\n",
        )],
        [],
    )

    issues = _validate_artifact(
        artifact,
        "Create a small vowel-counting CLI.",
        [GeneratedFile("main.py", "def main():\n    return None\n")],
        concise_contract=True,
    )

    assert any("not defined by the application source" in issue for issue in issues)


def test_truncated_small_task_response_uses_only_one_bounded_correction(
    monkeypatch,
):
    calls = []
    valid_response = json.dumps({
        "files": [{
                "path": "tests/test_helper_answer.py",
            "content": (
                "from helper import answer\n\n"
                "def test_answer():\n    assert answer() == 42\n\n"
                "def test_answer_type():\n    assert isinstance(answer(), int)\n"
            ),
        }],
    })

    def fake_generate_response(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise OllamaTruncatedResponseError("partial output rejected")
        return valid_response

    monkeypatch.setattr("agents.tester.generate_response", fake_generate_response)

    artifact = generate_tests(
        "Create a Python helper.",
        [GeneratedFile("helper.py", "def answer():\n    return 42\n")],
        "unused-model",
    )

    assert len(calls) == 2
    assert "partial output rejected" in calls[1]["prompt"]
    assert "exactly 2 distinct" in calls[1]["prompt"]
    assert len(artifact.files) == 1


def test_truncated_batch_records_raw_response_and_request_metadata(
    monkeypatch, tmp_path,
):
    response = json.dumps({"files": [{
        "path": "tests/test_helper_answer.py",
        "content": (
            "from helper import answer\n\n"
            "def test_answer():\n    assert answer() == 42\n\n"
            "def test_answer_type():\n    assert isinstance(answer(), int)\n"
        ),
    }]})
    calls = 0

    def fake_generate_response(**kwargs):
        nonlocal calls
        calls += 1
        kwargs["request_observer"]({
            "model_id": "unused-model", "request_attempt": 1,
            "elapsed_seconds": 0.5, "completion_reason": "truncated",
            "output_tokens": 1536,
        })
        if calls == 1:
            raise OllamaTruncatedResponseError(
                "partial output rejected", raw_response="{partial",
            )
        return response

    monkeypatch.setattr("agents.tester.generate_response", fake_generate_response)
    generate_tests(
        "Create a Python helper.",
        [GeneratedFile("helper.py", "def answer():\n    return 42\n")],
        "unused-model", diagnostics_directory=tmp_path,
    )

    diagnostic_root = tmp_path / ".forgeagent" / "test-generation"
    assert "{partial" in next(diagnostic_root.glob("*.raw.txt")).read_text()
    request_log = (diagnostic_root / "requests.jsonl").read_text()
    assert '"batch_purpose": "helper.answer"' in request_log
    assert '"output_tokens": 1536' in request_log


def test_request_budget_never_silently_drops_uncovered_behaviors(monkeypatch):
    calls = []

    def fake_generate_response(**kwargs):
        calls.append(kwargs)
        path = re.search(r'"path": "([^"]+)"', kwargs["prompt"]).group(1)
        return json.dumps({"files": [{
            "path": path,
            "content": (
                "from helper import one\n\n"
                "def test_one():\n    assert one() == 1\n\n"
                "def test_one_type():\n    assert isinstance(one(), int)\n"
            ),
        }]})

    monkeypatch.setattr("agents.tester.generate_response", fake_generate_response)
    source = "\n".join(
        f"def {name}():\n    return 1\n"
        for name in ("one", "two", "three", "four", "five")
    )
    with pytest.raises(ValueError, match="helper.five"):
        generate_tests(
            "Create five Python helpers.",
            [GeneratedFile("helper.py", source)], "unused-model",
        )

    assert len(calls) == 4


def test_saved_project_verification_does_not_regenerate_source(
    monkeypatch, tmp_path,
):
    source = tmp_path / "helper.py"
    original = "def answer():\n    return 42\n"
    source.write_text(original, encoding="utf-8")
    generated = []

    def fake_generate(**kwargs):
        generated.append(kwargs["project_files"])
        return _TestArtifact([_TestFile(
            "tests/test_helper_answer.py",
            "from helper import answer\n\n"
            "def test_answer():\n    assert answer() == 42\n\n"
            "def test_answer_type():\n    assert isinstance(answer(), int)\n",
        )], [])

    class FakeExecutor:
        def execute(self, _directory):
            return ExecutionResult(0, "2 passed", "")

    monkeypatch.setattr("orchestrator.get_testing_model", lambda: SimpleNamespace(model_id="test-model"))
    monkeypatch.setattr("orchestrator.validate_installed_models", lambda _models: None)
    monkeypatch.setattr("orchestrator.generate_tests", fake_generate)
    monkeypatch.setattr("orchestrator.DockerExecutor", FakeExecutor)

    result = CodingAgentOrchestrator().verify_saved_project(
        "Create a Python helper.", tmp_path,
    )

    assert result.success
    assert source.read_text(encoding="utf-8") == original
    assert generated and generated[0][0].content == original
    assert (tmp_path / "tests" / "test_helper_answer.py").is_file()


def test_routing_keeps_local_concurrency_bounded():
    decision = route_model(
        _python_profile(), "auto", requirement="Create a command-line program that reads stdin."
    )

    assert decision.execution_mode == "quick"
    assert len(get_ensemble_models("balanced")) == 2
    assert len(get_ensemble_models("full")) == 4
