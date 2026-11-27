from agents.requirement_analyzer import analyze_requirement
from models.router import route_model


REQUIREMENTS = [
    "Create a Python function that adds two numbers.",
    (
        "Create a React and TypeScript expense tracker with a FastAPI "
        "backend, SQLite database, authentication and automated tests."
    ),
]


def main() -> None:
    for requirement in REQUIREMENTS:
        print("=" * 70)
        print(f"Requirement: {requirement}\n")

        try:
            profile = analyze_requirement(requirement)
            decision = route_model(profile)

            print("Task profile:")
            print(profile)

            print("\nRouting decision:")
            print(f"Model: {decision.selected_model.model_id}")
            print(f"Score: {decision.score}")
            print(f"Reason: {decision.reason}")

        except (RuntimeError, ValueError, KeyError) as error:
            print(f"Routing failed: {error}")


if __name__ == "__main__":
    main()