from config import OLLAMA_MODEL
from ollama_client import generate_response


def main() -> None:
    requirement = (
        "Write a Python function named is_prime that returns True "
        "when an integer is prime and False otherwise. "
        "Handle negative numbers, zero and one."
    )

    print(f"Selected model: {OLLAMA_MODEL}")
    print(f"Requirement: {requirement}")
    print("\nGenerating response...\n")

    try:
        result = generate_response(requirement)
        print(result)
    except RuntimeError as error:
        print(f"Error: {error}")


if __name__ == "__main__":
    main()