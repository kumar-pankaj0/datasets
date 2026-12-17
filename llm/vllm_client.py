import torch
from vllm import LLM, SamplingParams

try:
    from vllm.sampling_params import StructuredOutputsParams
except ImportError:
    StructuredOutputsParams = None
    from vllm.sampling_params import GuidedDecodingParams


class vLLMClient:
    def __init__(
        self,
        model: str,
        dtype: str = "half",
        tensor_parallel_size: int = 1,
        max_model_len: int = 8192,
        gpu_memory_utilization: float = 0.80,
        quantization: str | None = "awq",
        enforce_eager: bool = True,
        cpu_kv_cache_gb: float = 4.0,
    ):
        """Initialize the vLLM engine once, before the retry loop."""
        gpu_count = torch.cuda.device_count() if torch.cuda.is_available() else 0

        vllm_kwargs = {
            "model": model,
            "dtype": dtype,
            "tensor_parallel_size": tensor_parallel_size,
            "max_model_len": max_model_len,
            "gpu_memory_utilization": gpu_memory_utilization,
            "enforce_eager": enforce_eager,
        }

        if gpu_count == 0:
            if dtype == "half" and (
                torch.cpu._is_avx512_bf16_supported()
                or torch.cpu._is_amx_tile_supported()
            ):
                vllm_kwargs["dtype"] = "bfloat16"
            if "awq" in vllm_kwargs["model"].lower():
                vllm_kwargs["model"] = "Qwen/Qwen3-4B"
            vllm_kwargs["tensor_parallel_size"] = 1
            vllm_kwargs["kv_cache_memory_bytes"] = int(cpu_kv_cache_gb * (1024**3))
            if quantization and quantization.lower() in ("awq", "gptq", "bitsandbytes"):
                quantization = None
        else:
            vllm_kwargs["tensor_parallel_size"] = max(
                1, min(tensor_parallel_size, gpu_count)
            )

        if quantization and quantization.lower() != "none":
            vllm_kwargs["quantization"] = quantization
        self.llm = LLM(**vllm_kwargs)

    def generate(
        self,
        conversations: list[list[dict[str, str]]],
        temperature: float,
        top_p: float,
        max_tokens: int,
        seed: int,
        json_schema: dict | None = None,
    ) -> list[tuple[str, str | None]]:
        """Run one chat completion per conversation and return (raw_text, finish_reason) list."""
        sampling_kwargs = {
            "temperature": temperature,
            "top_p": top_p,
            "max_tokens": max_tokens,
            "seed": seed,
        }
        if json_schema is not None:
            if StructuredOutputsParams is not None:
                sampling_kwargs["structured_outputs"] = StructuredOutputsParams(
                    json=json_schema
                )
            else:
                sampling_kwargs["guided_decoding"] = GuidedDecodingParams(
                    json=json_schema
                )
        sampling_params = SamplingParams(**sampling_kwargs)
        outputs = self.llm.chat(
            messages=conversations,
            sampling_params=sampling_params,
            chat_template_kwargs={"enable_thinking": False},
        )
        results: list[tuple[str, str | None]] = []
        for item in outputs:
            if not item.outputs:
                results.append(("", None))
                continue
            completion = item.outputs[0]
            results.append((completion.text, completion.finish_reason))
        return results
