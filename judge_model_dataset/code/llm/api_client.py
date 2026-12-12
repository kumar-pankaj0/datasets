import asyncio
import json
import os

from openai import AsyncClient

from models.schema import PROMPT_OUTPUT_JSON_SCHEMA


class APIClient:
    def __init__(
        self,
        model="gemini-4-hydrogen",
        max_tokens=8192,
        reasoning_effort="high",
        response_format=PROMPT_OUTPUT_JSON_SCHEMA,
        temperature=0.7,
        api_key=None,
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
    ):
        self.client = AsyncClient(
            api_key=api_key or os.environ.get("GEMINI_API_KEY"),
            base_url=base_url,
        )
        self.model = model
        self.max_tokens = max_tokens
        self.reasoning_effort = reasoning_effort
        self.temperature = temperature
        # OpenAI wants the schema wrapped; vLLM gets the raw schema instead.
        self.response_format = {
            "type": "json_schema",
            "json_schema": {
                "name": "prompt_rows",
                "strict": True,
                "schema": response_format,
            },
        }

    async def generate(self, messages):
        """Run one completion per conversation, all concurrently."""
        return await asyncio.gather(
            *(self._generate_one(conversation) for conversation in messages)
        )

    async def _generate_one(self, messages):
        completion = await self.client.chat.completions.create(
            messages=messages,
            model=self.model,
            max_tokens=self.max_tokens,
            reasoning_effort=self.reasoning_effort,
            response_format=self.response_format,
            seed=42,
            temperature=self.temperature,
            top_p=1.0,
            timeout=120,
        )
        content = completion.choices[0].message.content if completion.choices else ""
        return self.parse_json(content or "")

    def parse_json(self, raw_data):
        text: str = raw_data.strip()
        if not text:
            return None, "Model returned empty output."

        if text.startswith("```"):
            lines = text.splitlines()
            lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]

            text = "\n".join(lines)

        try:
            data = json.loads(text)
        except json.JSONDecodeError as err:
            return None, f"Invalid JSON: {err}"

        return data, ""
