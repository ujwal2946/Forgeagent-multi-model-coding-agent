from __future__ import annotations

import uuid
from pathlib import Path

from agents.debugger import DebuggerAgent
from execution.executor import DockerExecutor


REQUIREMENT = """
Create a Python calculator module containing an add(a, b) function.
The function must return the mathematical sum of a and b.
All supplied tests must pass.
""".strip()


BROKEN_SOURCE = """
def add(a, b):
    # Intentional bug for testing the debugger agent
    return a - b
""".strip() + "\n"


TEST_SOURCE = """
from calculator import add


def test_add_positive_numbers():
    assert add(2, 3) == 5


def test_add_negative_numbers():
    assert add(-2, -3) == -5


def test_add_mixed_numbers():
    assert add(-2, 5) == 3
""".strip() + "\n"


def create_broken_project() -> Path:
    generated_directory = Path("generated")
    generated_directory.mkdir(exist_ok=True)

    project_directory = (
        generated_directory
        / f"debugger-demo-{uuid.uuid4().hex[:8]}"
    )

    tests_directory = project_directory / "tests"
    tests_directory.mkdir(parents=True)

    (project_directory / "calculator.py").write_text(
        BROKEN_SOURCE,
        encoding="utf-8",
    )

    (tests_directory / "test_calculator.py").write_text(
        TEST_SOURCE,
        encoding="utf-8",
    )

    return project_directory.resolve()


def print_execution_result(title: str, result) -> None:
    print(f"\n{title}")
    print(f"Exit code: {result.exit_code}")
    print(f"Timed out: {result.timed_out}")

    print("\nSTDOUT:")
    print(result.stdout or "(empty)")

    print("\nSTDERR:")
    print(result.stderr or "(empty)")


def main() -> None:
    print("1. Creating an intentionally broken project...")
    project_directory = create_broken_project()
    print(f"Project: {project_directory}")

    executor = DockerExecutor()

    print("\n2. Running tests before debugging...")
    first_result = executor.execute(project_directory)
    print_execution_result("Initial test result", first_result)

    if first_result.timed_out:
        print("\nDebugger test stopped because execution timed out.")
        return

    if first_result.exit_code == 0:
        print(
            "\nExpected the initial tests to fail, "
            "but they passed unexpectedly."
        )
        return

    failure_output = "\n".join(
        [
            f"Exit code: {first_result.exit_code}",
            "STDOUT:",
            first_result.stdout,
            "STDERR:",
            first_result.stderr,
        ]
    )

    print("\n3. Asking the debugging model to repair the project...")

    debugger = DebuggerAgent(
        model_id="qwen2.5-coder:3b",
    )

    try:
        debug_result = debugger.debug(
            requirement=REQUIREMENT,
            project_directory=project_directory,
            test_output=failure_output,
        )
    except Exception as error:
        print(f"\nDebugger generation failed: {error}")
        return

    print("\nDebugger explanation:")
    print(debug_result.explanation or "(No explanation provided)")

    print("\nCorrected files returned:")
    for corrected_file in debug_result.files:
        print(f"- {corrected_file.path}")

    print("\n4. Applying corrections...")

    try:
        written_files = debugger.apply_fixes(
            project_directory=project_directory,
            debug_result=debug_result,
        )
    except Exception as error:
        print(f"\nCould not apply debugger corrections: {error}")
        return

    for written_file in written_files:
        print(f"- Updated: {written_file}")

    print("\n5. Running tests after debugging...")
    final_result = executor.execute(project_directory)
    print_execution_result("Final test result", final_result)

    if final_result.exit_code == 0 and not final_result.timed_out:
        print("\nDebugger Agent: PASSED")
        print("The model successfully repaired the broken project.")
    else:
        print("\nDebugger Agent: FAILED")
        print(
            "The model returned a correction, but the tests still fail."
        )


if __name__ == "__main__":
    main()