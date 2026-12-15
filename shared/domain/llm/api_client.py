import json
import os

from openai import OpenAI, OpenAIError

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

# Change if your key lists another name.
DEFAULT_MODEL = "gemini-4-hydrogen"

# Keep same counts as domain_prompts.py.
TECH_DOMAIN_RANGE = (8, 12)
EVERYDAY_DOMAIN_RANGE = (4, 6)
SUBDOMAIN_RANGE = (8, 12)


def load_json(text: str) -> dict:
    text = (text or "").strip()
    if not text:
        raise ValueError("Model returned empty output.")

    if text.startswith("```"):
        lines = text.splitlines()[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    try:
        data = json.loads(text)
    except json.JSONDecodeError as err:
        raise ValueError(f"Invalid JSON: {err}") from err

    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object, got {type(data).__name__}.")
    return data


def get_client(api_key: str | None = None, base_url: str | None = None) -> OpenAI:
    api_key = api_key or os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError(
            "No API key. Pass api_key, or set the GEMINI_API_KEY environment variable."
        )
    return OpenAI(api_key=api_key, base_url=base_url or GEMINI_BASE_URL)


def build_domain_schema() -> dict:
    str_list = {
        "type": "array",
        "items": {"type": "string"},
        "minItems": SUBDOMAIN_RANGE[0],
        "maxItems": SUBDOMAIN_RANGE[1],
    }
    return {
        "type": "object",
        "properties": {
            "technical": {
                "type": "object",
                "additionalProperties": str_list,
                "minProperties": TECH_DOMAIN_RANGE[0],
                "maxProperties": TECH_DOMAIN_RANGE[1],
            },
            "everyday": {
                "type": "object",
                "additionalProperties": str_list,
                "minProperties": EVERYDAY_DOMAIN_RANGE[0],
                "maxProperties": EVERYDAY_DOMAIN_RANGE[1],
            },
        },
        "required": ["technical", "everyday"],
        "additionalProperties": False,
    }


def generate(
    message: list[dict[str, str]],
    base_url: str | None = None,
    max_retry: int = 3,
    retry_no: int = 0,
    *,
    api_key: str | None = None,
    model: str = DEFAULT_MODEL,
    json_schema: dict | None = None,
    temperature: float = 0.4,
    max_tokens: int = 8192,
) -> dict:
    if max_retry < 1:
        raise ValueError("max_retry must be at least 1.")

    client = get_client(api_key=api_key, base_url=base_url)
    schema = json_schema if json_schema is not None else build_domain_schema()
    # Not strict: domain names are free text.
    response_format = {
        "type": "json_schema",
        "json_schema": {"name": "domain", "strict": False, "schema": schema},
    }

    messages = list(message)
    last_error: Exception | None = None

    for _ in range(retry_no, max_retry):
        response = client.chat.completions.create(
            model=model,
            messages=messages,
            response_format=response_format,
            temperature=temperature,
            max_tokens=max_tokens,
        )

        text = response.choices[0].message.content if response.choices else ""
        try:
            return load_json(text)
        except ValueError as err:
            last_error = err
            # Last try failed: no retry follows.
            if _ == max_retry - 1:
                break
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "Your last reply was not valid JSON. Error: "
                        f"{err}. Output ONLY valid JSON with top-level "
                        'keys "technical" and "everyday".'
                    ),
                }
            )

    raise OpenAIError(
        f"Model did not return valid JSON after {max_retry} tries: {last_error}"
    ) from last_error
