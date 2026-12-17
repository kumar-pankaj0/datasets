import json
import os
import random

import logging
import asyncio
from openai import APIError, AsyncOpenAI

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

# Change if your key lists another name.
DEFAULT_MODEL = "z-ai/glm-5.3:free"
DEFAULT_REASONING_EFFORT = "low"
MAX_PARALLEL_CALLS = 8
MAX_RETRIES = 3
RETRY_BASE_DELAY_SECONDS = 1.0
REQUEST_TIMEOUT_SECONDS = 300.0

logger = logging.getLogger(__name__)


async def load_json(raw_text: str | None) -> str:
    """Parse JSON from raw_text and return it as a clean JSON string."""
    text = (raw_text or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 2 and lines[-1].strip() == "```":
            text = "\n".join(lines[1:-1]).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return text
    return json.dumps(parsed)


class APIClient:
    def __init__(
        self,
        model: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        max_parallel_calls: int = MAX_PARALLEL_CALLS,
        timeout_seconds: float = REQUEST_TIMEOUT_SECONDS,
        reasoning_effort: str | None = DEFAULT_REASONING_EFFORT,
    ):
        api_key = api_key or os.environ.get("OPENROUTER_API_KEY")
        if not api_key:
            raise RuntimeError(
                "No API key. Pass --api-key, or set the OPENROUTER_API_KEY environment variable."
            )
        self.async_client = AsyncOpenAI(
            api_key=api_key,
            base_url=base_url or OPENROUTER_BASE_URL,
            timeout=timeout_seconds,
        )
        self.model = model or DEFAULT_MODEL
        self.max_parallel_calls = max_parallel_calls
        self.timeout_seconds = timeout_seconds
        self.reasoning_effort = reasoning_effort
        self.total_input_tokens = 0
        self.total_output_tokens = 0

    async def _generate_one(
        self,
        messages: list[dict[str, str]],
        semaphore: asyncio.Semaphore,
        response_format: dict | None,
        temperature: float,
        top_p: float,
        max_tokens: int,
        seed: int | None,
    ) -> dict[str, str | None]:
        """Run one chat completion with a parallel call limit, timeout, and retry backoff."""
        request_args: dict = {
            "model": self.model,
            "messages": messages,
            "response_format": response_format,
            "temperature": temperature,
            "top_p": top_p,
            "max_tokens": max_tokens,
        }
        if seed is not None:
            request_args["seed"] = seed
        if self.reasoning_effort is not None:
            request_args["reasoning_effort"] = self.reasoning_effort

        for attempt in range(MAX_RETRIES + 1):
            try:
                async with semaphore:
                    out = await asyncio.wait_for(
                        self.async_client.chat.completions.create(**request_args),
                        timeout=self.timeout_seconds,
                    )
                    if out.usage is not None:
                        self.total_input_tokens += out.usage.prompt_tokens or 0
                        self.total_output_tokens += out.usage.completion_tokens or 0
                        logger.info(
                            "Tokens for call: input=%s, output=%s",
                            out.usage.prompt_tokens,
                            out.usage.completion_tokens,
                        )
                choice = out.choices[0]
                output = await load_json(choice.message.content)
                return {
                    "output": output,
                    "error": "",
                    "finish_reason": choice.finish_reason,
                }
            except (APIError, asyncio.TimeoutError) as err:
                error_text = str(err) or type(err).__name__
                if attempt == MAX_RETRIES:
                    logger.warning(
                        "API call failed after %d tries: %s",
                        MAX_RETRIES + 1,
                        error_text,
                    )
                    return {
                        "output": "",
                        "error": error_text,
                        "finish_reason": "error",
                    }
                wait_seconds = RETRY_BASE_DELAY_SECONDS * (2**attempt) + random.uniform(
                    0, 0.5
                )
                logger.warning(
                    "API call error on try %d/%d (%s). Retrying in %.2fs.",
                    attempt + 1,
                    MAX_RETRIES + 1,
                    error_text,
                    wait_seconds,
                )

                await asyncio.sleep(wait_seconds)

    async def generate(
        self,
        conversations: list[list[dict[str, str]]],
        temperature: float,
        top_p: float,
        max_tokens: int,
        seed: int | None = None,
        json_schema: dict | None = None,
    ) -> list[dict[str, str | None]]:
        """Run one chat completion per conversation and return result dicts."""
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

        semaphore = asyncio.Semaphore(self.max_parallel_calls)
        tasks = [
            self._generate_one(
                messages=messages,
                semaphore=semaphore,
                response_format=response_format,
                temperature=temperature,
                top_p=top_p,
                max_tokens=max_tokens,
                seed=seed,
            )
            for messages in conversations
        ]

        results = list(await asyncio.gather(*tasks))
        logger.info(
            "Tokens used so far: input=%s, output=%s",
            self.total_input_tokens,
            self.total_output_tokens,
        )
        return results
