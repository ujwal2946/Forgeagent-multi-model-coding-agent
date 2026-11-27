from agents.coder import create_code, save_artifact
from agents.planner import create_plan
from agents.requirement_analyzer import analyze_requirement
from models.router import route_model


REQUIREMENT = """
Create a Python command-line expense tracker.

The user should be able to add an expense with a name and amount,
list all expenses and calculate the total. Store expenses in a
local JSON file. Handle invalid and negative amounts.
"""


def main() -> None:
    try:
        print("1. Analyzing requirement...")
        profile = analyze_requirement(REQUIREMENT)
        print(profile)

        print("\n2. Selecting model...")
        decision = route_model(profile)
        print(f"Selected: {decision.selected_model.model_id}")
        print(f"Reason: {decision.reason}")

        print("\n3. Creating plan...")
        plan = create_plan(
            requirement=REQUIREMENT,
            profile=profile,
            model_id=decision.selected_model.model_id,
        )

        for number, step in enumerate(
            plan.implementation_steps,
            start=1,
        ):
            print(f"{number}. {step}")

        print("\n4. Generating code...")
        artifact = create_code(
            requirement=REQUIREMENT,
            profile=profile,
            plan=plan,
            model_id=decision.selected_model.model_id,
        )

        print("\nGenerated files:")

        for generated_file in artifact.files:
            print(f"- {generated_file.path}")

        output_directory = save_artifact(artifact)

        print(
            f"\nFiles saved inside: {output_directory}"
        )

        if artifact.notes:
            print("\nNotes:")

            for note in artifact.notes:
                print(f"- {note}")

    except (
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
    ) as error:
        print(f"\nCode generation failed: {error}")


if __name__ == "__main__":
    main()