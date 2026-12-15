from domain_prompts import (
    EVERYDAY_DOMAIN_RANGE,
    SUBDOMAIN_RANGE,
    TECH_DOMAIN_RANGE,
)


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


def build_client(service: str, args):
    """Create the API or vLLM client selected by the service subcommand."""
    if service == "api":
        from llm.api_client import APIClient

        return APIClient(
            model=args.model,
            base_url=args.base_url,
            api_key=args.api_key,
        )

    if service == "vllm":
        from llm.vllm_client import vLLMClient

        return vLLMClient(
            model=args.model,
            dtype=args.dtype,
            tensor_parallel_size=args.tensor_parallel_size,
            max_model_len=args.max_model_len,
            gpu_memory_utilization=args.gpu_memory_utilization,
            quantization=args.quantization,
            enforce_eager=args.enforce_eager,
            cpu_kv_cache_gb=args.cpu_kv_cache_gb,
        )

    raise ValueError(f"Unknown service '{service}'. Choose 'api' or 'vllm'.")
