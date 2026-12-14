import asyncio
import json
import os


class vLLMClient:
    def __init__(
        self,
        model,
        device_id,
        response_format,
        temperature=0.7,
        top_p=1.0,
        max_tokens=3500,
        dtype="half",
        tensor_parallel_size=1,
        gpu_memory_utilization=0.90,
        max_model_len=16384,
        quantization="awq",
    ):

        os.environ["CUDA_VISIBLE_DEVICES"] = str(device_id)
        from vllm import LLM, SamplingParams
        from vllm.sampling_params import StructuredOutputsParams

        # Keep top_p at 1.0 so vLLM skips extra top-p sorting, and force valid JSON output.
        self.sampling_params = SamplingParams(
            temperature=temperature,
            top_p=top_p,
            max_tokens=max_tokens,
            structured_outputs=StructuredOutputsParams(json=response_format),
        )

        self.llm = LLM(
            model=model,
            dtype=dtype,
            tensor_parallel_size=tensor_parallel_size,
            gpu_memory_utilization=gpu_memory_utilization,
            max_model_len=max_model_len,
            quantization=quantization,
        )

    async def generate(self, messages):
        """Generate one batch of conversations. vLLM.chat is blocking, so offload it."""
        raw_response = await asyncio.to_thread(
            self.llm.chat,
            messages=messages,
            sampling_params=self.sampling_params,
            chat_template_kwargs={"enable_thinking": False},
        )

        responses = []
        for item in raw_response:
            raw_text = item.outputs[0].text if item.outputs else ""
            responses.append(self.parse_json(raw_text))
        return responses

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

        if isinstance(data, dict):
            data = data.get("rows")
        if not isinstance(data, list):
            return None, "Model output is not a rows array."
        return data, ""
