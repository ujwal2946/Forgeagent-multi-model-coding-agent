from __future__ import annotations

import json

from agents.coder import GeneratedFile
from agents.tester import (
    TestArtifact as _TestArtifact,
    TestFile as _TestFile,
    _undefined_names,
    generate_tests,
    repair_missing_test_imports,
)


def _artifact(content: str) -> _TestArtifact:
    return _TestArtifact(
        files=[_TestFile("tests/test_application.py", content)],
        test_cases=[],
    )


def test_repairs_missing_io_module_import():
    repaired, feedback = repair_missing_test_imports(
        _artifact(
            "def test_capture():\n"
            "    assert io.StringIO().getvalue() == ''\n"
        ),
        [GeneratedFile("app.py", "def run():\n    return None\n")],
    )

    assert feedback == []
    assert repaired.files[0].content.startswith("import io\n")
    assert "io" not in _undefined_names(repaired.files[0].content)


def test_repairs_missing_main_from_one_actual_source_module():
    repaired, feedback = repair_missing_test_imports(
        _artifact(
            "def test_cli():\n"
            "    assert callable(main)\n"
        ),
        [GeneratedFile("src/cli.py", "def main():\n    return None\n")],
    )

    assert feedback == []
    assert repaired.files[0].content.startswith(
        "from src.cli import main\n"
    )
    assert "main" not in _undefined_names(repaired.files[0].content)


def test_ambiguous_main_definitions_return_generator_feedback():
    original = _artifact(
        "def test_cli():\n"
        "    assert callable(main)\n"
    )
    repaired, feedback = repair_missing_test_imports(
        original,
        [
            GeneratedFile("cli.py", "def main():\n    return None\n"),
            GeneratedFile("runner.py", "def main():\n    return None\n"),
        ],
    )

    assert repaired == original
    assert feedback == [
        "tests/test_application.py: cannot import main because it is "
        "defined in multiple application modules: cli, runner."
    ]


def test_existing_valid_imports_are_unchanged():
    original = _artifact(
        "import io\n"
        "from src.cli import main\n\n"
        "def test_cli():\n"
        "    assert callable(main)\n"
        "    assert io.StringIO().getvalue() == ''\n"
    )
    repaired, feedback = repair_missing_test_imports(
        original,
        [GeneratedFile("src/cli.py", "def main():\n    return None\n")],
    )

    assert repaired == original
    assert feedback == []


def test_generation_repairs_imports_before_requesting_another_model_response(
    monkeypatch,
):
    calls = []
    response = json.dumps({
        "files": [{
            "path": "tests/test_src_cli_main.py",
            "content": (
                "def test_cli():\n"
                "    assert callable(main)\n"
                "\n"
                "def test_capture():\n"
                "    assert io.StringIO().getvalue() == ''\n"
            ),
        }],
        "test_cases": ["CLI entry point exists"],
    })

    def fake_generate_response(**_kwargs):
        calls.append(1)
        return response

    monkeypatch.setattr(
        "agents.tester.generate_response",
        fake_generate_response,
    )

    artifact = generate_tests(
        "Create a Python command-line application.",
        [GeneratedFile("src/cli.py", "def main():\n    return None\n")],
        "unused-model",
    )

    assert calls == [1]
    assert artifact.files[0].content.startswith(
        "import io\nfrom src.cli import main\n"
    )
