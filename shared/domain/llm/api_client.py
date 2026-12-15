import os

from openai import OpenAI

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

# Change if your key lists another name.
DEFAULT_MODEL = "gemini-4-hydrogen"


class APIClient:
    def __init__(self, model: str | None = None, base_url: str | None = None, api_key: str | None = None):
        api_key = api_key or os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "No API key. Pass --api-key, or set the GEMINI_API_KEY environment variable."
            )
        self.client = OpenAI(api_key=api_key, base_url=base_url or GEMINI_BASE_URL)
        self.model = model or DEFAULT_MODEL

    def generate(
        self,
        conversations: list[list[dict[str, str]]],
        temperature: float,
        top_p: float,
        max_tokens: int,
        seed: int | None = None,
        json_schema: dict | None = None,
    ) -> list[tuple[str, str | None]]:
        """Run one chat completion per conversation and return (raw_text, finish_reason) list."""
        response_format = None
        if json_schema is not None:
            # Not strict: domain names are free text.
            response_format = {
                "type": "json_schema",
                "json_schema": {
                    "name": "domain",
                    "strict": False,
                    "schema": json_schema,
                },
            }

        results: list[tuple[str, str | None]] = []
        for messages in conversations:
            completion = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                response_format=response_format,
                temperature=temperature,
                top_p=top_p,
                max_tokens=max_tokens,
            )
            if not completion.choices:
                results.append(("", None))
                continue

            choice = completion.choices[0]
            results.append((choice.message.content or "", choice.finish_reason))
        return results
