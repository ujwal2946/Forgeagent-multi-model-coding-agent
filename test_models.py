from time import perf_counter

from models.registry import list_models
from ollama_client import generate_response


PROMPT = """
Write only executable Python code.

Create a function named reverse_words that accepts a string and returns
the words in reverse order.

Example:
reverse_words("AI coding agent") should return "agent coding AI".
"""


def main() -> None:
    for model in list_models():
        print("=" * 70)
        print(f"Testing: {model.display_name}")
        print(f"Model ID: {model.model_id}")

        started_at = perf_counter()

        try:
            response = generate_response(
                prompt=PROMPT,
                model_id=model.model_id,
            )

            duration = perf_counter() - started_at

            print(f"Response time: {duration:.2f} seconds")
            print("\nResponse:")
            print(response)

        except RuntimeError as error:
            print(f"Failed: {error}")


if __name__ == "__main__":
    main()