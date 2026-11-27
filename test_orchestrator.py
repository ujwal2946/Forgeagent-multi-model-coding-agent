from __future__ import annotations

from orchestrator import (
    CodingAgentOrchestrator,
    PipelineResult,
)


REQUIREMENT = """
Create a Python command-line program that reads an integer
and determines whether it is even or odd.

Use only if/else conditions.
Do not use loops.
Include automated tests.
""".strip()


def print_result(
    result: PipelineResult,
) -> None:
    print()
    print("=" * 60)
    print("PIPELINE RESULT")
    print("=" * 60)

    print(
        f"Success: {result.success}"
    )
    print(
        f"Status: {result.status}"
    )
    print(
        "Execution mode: "
        f"{result.execution_mode}"
    )
    print(
        "Selected model: "
        f"{result.selected_model}"
    )
    print(
        "Selected model name: "
        f"{result.selected_model_name}"
    )
    print(
        "Routing reason: "
        f"{result.routing_reason}"
    )
    print(
        "Selection reason: "
        f"{result.selection_reason}"
    )
    print(
        "Project directory: "
        f"{result.project_directory}"
    )
    print(
        "Debugger attempts: "
        f"{result.debugger_attempts}"
    )

    print()
    print("Participating models:")

    for model_id in (
        result.participating_models
    ):
        print(f"- {model_id}")

    print()
    print("Implementation plan:")

    for number, step in enumerate(
        result.implementation_steps,
        start=1,
    ):
        print(
            f"{number}. {step}"
        )

    print()
    print("Model candidates:")

    for candidate in (
        result.model_candidates
    ):
        print(
            "- "
            f"{candidate.display_name} "
            f"({candidate.model_id})"
        )

        print(
            "  Provider: "
            f"{candidate.provider}"
        )

        print(
            "  Success: "
            f"{candidate.success}"
        )

        print(
            "  Duration: "
            f"{candidate.duration_seconds}s"
        )

        print(
            "  Validation score: "
            f"{candidate.validation_score}"
        )

        if candidate.validation_issues:
            print(
                "  Validation issues:"
            )

            for issue in (
                candidate
                .validation_issues
            ):
                print(
                    f"  - {issue}"
                )

        if candidate.error:
            print(
                "  Error: "
                f"{candidate.error}"
            )

    print()
    print("Generated source files:")

    for file_path in (
        result.generated_files
    ):
        print(f"- {file_path}")

    print()
    print("Generated test files:")

    for file_path in (
        result.test_files
    ):
        print(f"- {file_path}")

    print()
    print("Test cases:")

    for test_case in (
        result.test_cases
    ):
        print(f"- {test_case}")

    print()
    print("Agent activity:")

    for event in result.events:
        print(
            f"- [{event.stage}] "
            f"{event.message}"
        )

    if result.execution_stdout:
        print()
        print("Docker output:")
        print(
            result.execution_stdout
        )

    if result.execution_stderr:
        print()
        print("Docker errors:")
        print(
            result.execution_stderr
        )

    if result.error:
        print()
        print("Pipeline error:")
        print(
            result.error
        )

    print()

    if result.success:
        print(
            "COMPLETE: The project was "
            "generated and verified."
        )
    else:
        print(
            "INCOMPLETE: Check the error "
            "shown above."
        )


def main() -> None:
    print(
        "Starting the complete "
        "coding-agent pipeline..."
    )

    print()
    print("User requirement:")
    print(REQUIREMENT)
    print()

    orchestrator = (
        CodingAgentOrchestrator(
            max_debug_attempts=2,
            requested_execution_mode=(
                "full"
            ),
        )
    )

    result = orchestrator.run(
        requirement=REQUIREMENT,
        execution_mode="full",
    )

    print_result(
        result
    )


if __name__ == "__main__":
    main()