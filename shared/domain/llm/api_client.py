import os

from openai import OpenAI

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

# Change if your key lists another name.
DEFAULT_MODEL = "z-ai/glm-5.3:free"


class APIClient:
    def __init__(self, model: str | None = None, base_url: str | None = None, api_key: str | None = None):
        api_key = api_key or os.environ.get("OPENROUTER_API_KEY")
        if not api_key:
            raise RuntimeError(
                "No API key. Pass --api-key, or set the OPENROUTER_API_KEY environment variable."
            )
        self.client = OpenAI(api_key=api_key, base_url=base_url or OPENROUTER_BASE_URL)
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
            stream = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                response_format=response_format,
                temperature=temperature,
                top_p=top_p,
                max_tokens=max_tokens,
                stream=True,
            )
            parts: list[str] = []
            finish_reason: str | None = None
            for chunk in stream:
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                if choice.delta and choice.delta.content:
                    parts.append(choice.delta.content)
                if choice.finish_reason is not None:
                    finish_reason = choice.finish_reason

            results.append(("".join(parts), finish_reason))
        return results
