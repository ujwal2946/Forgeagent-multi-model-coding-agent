import json
import re
from dataclasses import dataclass

from ollama_client import generate_response


ANALYZER_MODEL = "qwen2.5-coder:1.5b"


@dataclass(frozen=True)
class TaskProfile:
    task_type: str
    languages: list[str]
    frameworks: list[str]
    complexity: int
    reasoning_required: int
    number_of_components: int
    requires_database: bool
    requires_testing: bool
    requires_debugging: bool


def extract_json(text: str) -> dict:
    cleaned = text.strip()

    fenced_match = re.search(
        r"```(?:json)?\s*(\{.*?\})\s*```",
        cleaned,
        flags=re.DOTALL,
    )

    if fenced_match:
        cleaned = fenced_match.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")

        if start == -1 or end == -1:
            raise ValueError("The analyzer did not return a JSON object.")

        cleaned = cleaned[start : end + 1]

    return json.loads(cleaned)


def analyze_requirement(requirement: str) -> TaskProfile:
    prompt = f"""
Analyze the following software requirement.

Requirement:
{requirement}

Return only one valid JSON object using this exact structure:

{{
  "task_type": "string",
  "languages": ["string"],
  "frameworks": ["string"],
  "complexity": 1,
  "reasoning_required": 1,
  "number_of_components": 1,
  "requires_database": false,
  "requires_testing": true,
  "requires_debugging": false
}}

Rules:
- complexity must be an integer from 1 to 5.
- reasoning_required must be an integer from 1 to 5.
- number_of_components must be at least 1.
- Do not include Markdown or explanations.
"""

    response = generate_response(
    prompt=prompt,
    model_id=ANALYZER_MODEL,
    system_prompt=(
        "You are a software requirement analyzer. "
        "Return only valid JSON."
    ),
    response_format="json",
    )

    data = extract_json(response)

    complexity = max(1, min(5, int(data["complexity"])))
    reasoning = max(1, min(5, int(data["reasoning_required"])))
    components = max(1, int(data["number_of_components"]))

    return TaskProfile(
        task_type=str(data["task_type"]),
        languages=list(data.get("languages", [])),
        frameworks=list(data.get("frameworks", [])),
        complexity=complexity,
        reasoning_required=reasoning,
        number_of_components=components,
        requires_database=bool(data.get("requires_database", False)),
        requires_testing=bool(data.get("requires_testing", True)),
        requires_debugging=bool(data.get("requires_debugging", False)),
    )