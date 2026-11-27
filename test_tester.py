from agents.requirement_analyzer import analyze_requirement
from agents.tester import (
    generate_tests,
    read_project_files,
    save_tests,
)
from models.router import route_model


PROJECT_DIRECTORY = "generated/current"

REQUIREMENT = """
Create a Python command-line expense tracker.

The user should be able to add an expense with a name and amount,
list all expenses and calculate the total. Store expenses in a
local JSON file. Handle invalid and negative amounts.
"""


def main() -> None:
    try:
        print("1. Reading generated project...")
        project_files = read_project_files(
            PROJECT_DIRECTORY
        )

        for project_file in project_files:
            print(f"- {project_file.path}")

        print("\n2. Selecting testing model...")
        profile = analyze_requirement(REQUIREMENT)
        decision = route_model(profile)

        print(
            f"Selected model: "
            f"{decision.selected_model.model_id}"
        )

        print("\n3. Generating tests...")
        artifact = generate_tests(
            requirement=REQUIREMENT,
            project_files=project_files,
            model_id=decision.selected_model.model_id,
        )

        save_tests(
            artifact=artifact,
            project_directory=PROJECT_DIRECTORY,
        )

        print("\nGenerated test files:")

        for test_file in artifact.files:
            print(f"- {test_file.path}")

        print("\nTest cases:")

        for test_case in artifact.test_cases:
            print(f"- {test_case}")

        print(
            "\nTests were generated but not executed. "
            "Docker isolation is required first."
        )

    except (
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
    ) as error:
        print(f"\nTest generation failed: {error}")


if __name__ == "__main__":
    main()