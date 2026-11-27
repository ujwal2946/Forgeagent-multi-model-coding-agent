from agents.planner import create_plan
from agents.requirement_analyzer import analyze_requirement
from models.router import route_model


REQUIREMENT = """
Create a Python command-line expense tracker.

The user should be able to add an expense with a name and amount,
list all expenses and calculate the total amount. Store the data
in a local JSON file and include automated tests.
"""


def main() -> None:
    print("Requirement:")
    print(REQUIREMENT)

    try:
        print("\n1. Analyzing requirement...")
        profile = analyze_requirement(REQUIREMENT)

        print("\nTask profile:")
        print(profile)

        print("\n2. Selecting model...")
        decision = route_model(profile)

        print(f"Selected model: {decision.selected_model.model_id}")
        print(f"Routing score: {decision.score}")
        print(f"Reason: {decision.reason}")

        print("\n3. Creating implementation plan...")
        plan = create_plan(
            requirement=REQUIREMENT,
            profile=profile,
            model_id=decision.selected_model.model_id,
        )

        print("\nImplementation plan")
        print("-" * 60)
        print(f"Summary: {plan.summary}")

        print("\nComponents:")
        for component in plan.components:
            print(f"- {component}")

        print("\nSteps:")
        for number, step in enumerate(
            plan.implementation_steps,
            start=1,
        ):
            print(f"{number}. {step}")

        print("\nFiles:")
        for file_path in plan.files:
            print(f"- {file_path}")

        print("\nEdge cases:")
        for edge_case in plan.edge_cases:
            print(f"- {edge_case}")

        print("\nTest strategy:")
        for test in plan.test_strategy:
            print(f"- {test}")

    except (
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
    ) as error:
        print(f"\nPlanning failed: {error}")


if __name__ == "__main__":
    main()