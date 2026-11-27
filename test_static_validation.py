from pathlib import Path

from validation.static_validator import validate_project


PROJECT_ROOT = Path(__file__).resolve().parent
GENERATED_PROJECT = (
    PROJECT_ROOT / "generated" / "current"
)


def main() -> None:
    try:
        result = validate_project(
            str(GENERATED_PROJECT)
        )

        print("Checked files:")

        for file_path in result.checked_files:
            print(f"- {file_path}")

        if result.valid:
            print("\nStatic validation: PASSED")
            print(
                "All generated Python files have valid syntax."
            )
            return

        print("\nStatic validation: FAILED")

        for issue in result.issues:
            print("\nIssue:")
            print(f"File: {issue.file_path}")
            print(f"Line: {issue.line}")
            print(f"Column: {issue.column}")
            print(f"Message: {issue.message}")

            if issue.source_line:
                print(f"Source: {issue.source_line}")

    except ValueError as error:
        print(f"Validation failed: {error}")


if __name__ == "__main__":
    main()