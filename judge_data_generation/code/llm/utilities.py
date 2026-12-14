from llm.api_client import APIClient
from llm.vllm_client import vLLMClient


async def build_llm_client(
    is_vllm,
    args,
    response_format,
    device_id=None,
):
    if is_vllm:
        return vLLMClient(
            device_id=device_id,
            model=args.model,
            response_format=response_format,
            temperature=args.temperature,
            max_tokens=args.max_tokens,
            dtype=args.dtype,
            tensor_parallel_size=args.tensor_parallel_size,
            gpu_memory_utilization=args.gpu_memory_utilization,
            max_model_len=args.max_model_len,
            quantization=args.quantization,
        )

    return APIClient(
        model=args.model,
        max_tokens=args.max_tokens,
        reasoning_effort=args.reasoning_effort,
        temperature=args.temperature,
        response_format=response_format,
    )
