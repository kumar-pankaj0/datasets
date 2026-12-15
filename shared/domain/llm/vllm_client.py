import sys
from pathlib import Path

import torch
from vllm import LLM, SamplingParams

try:
    from vllm.sampling_params import StructuredOutputsParams
except ImportError:
    StructuredOutputsParams = None
    from vllm.sampling_params import GuidedDecodingParams

DOMAIN_DIR = Path(__file__).resolve().parent.parent
if str(DOMAIN_DIR) not in sys.path:
    sys.path.insert(0, str(DOMAIN_DIR))

from domain_prompts import (
    EVERYDAY_DOMAIN_RANGE,
    SUBDOMAIN_RANGE,
    TECH_DOMAIN_RANGE,
)


def build_llm(
    model: str,
    dtype: str,
    tensor_parallel_size: int,
    max_model_len: int,
    gpu_memory_utilization: float,
    quantization: str | None,
    enforce_eager: bool,
    cpu_kv_cache_gb: float,
) -> LLM:
    """Initialize the vLLM engine once before the retry loop."""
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
            torch.cpu._is_avx512_bf16_supported() or torch.cpu._is_amx_tile_supported()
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
    return LLM(**vllm_kwargs)


def build_domain_schema() -> dict:
    """Build JSON Schema enforcing Variant 2 structure and domain/subdomain ranges."""
    min_sub, max_sub = SUBDOMAIN_RANGE
    subdomain_list_schema = {
        "type": "array",
        "items": {"type": "string"},
        "minItems": min_sub,
        "maxItems": max_sub,
    }
    return {
        "type": "object",
        "properties": {
            "technical": {
                "type": "object",
                "additionalProperties": subdomain_list_schema,
                "minProperties": TECH_DOMAIN_RANGE[0],
                "maxProperties": TECH_DOMAIN_RANGE[1],
            },
            "everyday": {
                "type": "object",
                "additionalProperties": subdomain_list_schema,
                "minProperties": EVERYDAY_DOMAIN_RANGE[0],
                "maxProperties": EVERYDAY_DOMAIN_RANGE[1],
            },
        },
        "required": ["technical", "everyday"],
        "additionalProperties": False,
    }


def generate(
    llm: LLM,
    messages: list[dict],
    temperature: float,
    top_p: float,
    max_tokens: int,
    seed: int,
    json_schema: dict | None = None,
) -> tuple[str, str | None]:
    """Run one chat generation turn on an already-loaded vLLM engine."""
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
            sampling_kwargs["guided_decoding"] = GuidedDecodingParams(json=json_schema)
    sampling_params = SamplingParams(**sampling_kwargs)
    outputs = llm.chat(
        messages=[messages],
        sampling_params=sampling_params,
        chat_template_kwargs={"enable_thinking": False},
    )
    completion = outputs[0].outputs[0]
    return completion.text, completion.finish_reason
