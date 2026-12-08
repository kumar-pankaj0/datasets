import argparse
import json
import sys
from pathlib import Path
import time
from vllm import LLM, SamplingParams

try:
    from vllm.sampling_params import StructuredOutputsParams
except ImportError:
    StructuredOutputsParams = None
    from vllm.sampling_params import GuidedDecodingParams

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from prompts.domain_prompts import (
    EVERYDAY_DOMAIN_RANGE,
    SUBDOMAIN_MIN_WORDS,
    SUBDOMAIN_RANGE,
    SYSTEM_PROMPT,
    TECH_DOMAIN_RANGE,
    USER_PROMPT,
)

import torch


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


def log_banner(content: str) -> None:
    """Print a visual divider line around status messages."""
    print(f"--------------------------{content}---------------------------")


def parse_json(raw_domain: str) -> tuple[dict | None, str]:
    """Strip optional markdown fences and parse raw LLM text into a dict."""
    text = (raw_domain or "").strip()
    if not text:
        return None, "Model returned empty output."

    if text.startswith("```"):
        lines = text.splitlines()[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    try:
        domain_data = json.loads(text)
    except json.JSONDecodeError as err:
        return None, f"Invalid JSON: {err}"

    if not isinstance(domain_data, dict):
        return None, f"Expected a JSON object, got {type(domain_data).__name__}."

    return domain_data, ""


def validate_domain_fields(domain_data: dict) -> tuple[bool, str]:
    """Validate Variant 2 buckets ('technical', 'everyday'), ranges, and uniqueness."""
    expected_keys = {"technical", "everyday"}
    actual_keys = set(domain_data.keys())
    missing = sorted(expected_keys - actual_keys)
    if missing:
        return False, f"Missing top-level keys: {missing}"
    extra = sorted(actual_keys - expected_keys)
    if extra:
        return False, f"Unexpected top-level keys: {extra}"

    bucket_ranges = {
        "technical": TECH_DOMAIN_RANGE,
        "everyday": EVERYDAY_DOMAIN_RANGE,
    }
    min_sub, max_sub = SUBDOMAIN_RANGE
    seen_domains: set[str] = set()
    seen_subs: set[str] = set()

    for bucket, (min_dom, max_dom) in bucket_ranges.items():
        domains = domain_data.get(bucket)
        if not isinstance(domains, dict):
            return (
                False,
                f"Expected '{bucket}' to be a JSON object, got {type(domains).__name__}",
            )
        if not (min_dom <= len(domains) <= max_dom):
            return (
                False,
                f"Expected {min_dom}..{max_dom} domains in '{bucket}', got {len(domains)}",
            )

        for domain_name, subdomains in domains.items():
            if not isinstance(domain_name, str) or not domain_name.strip():
                return False, f"Invalid empty domain name in '{bucket}'"
            norm_domain = domain_name.strip().lower()
            if norm_domain in seen_domains:
                return False, f"Duplicate domain name '{domain_name}'"
            seen_domains.add(norm_domain)

            if not isinstance(subdomains, list) or not (
                min_sub <= len(subdomains) <= max_sub
            ):
                got = (
                    len(subdomains)
                    if isinstance(subdomains, list)
                    else type(subdomains).__name__
                )
                return (
                    False,
                    f"Expected {min_sub}..{max_sub} subdomains for '{domain_name}', got {got}",
                )

            for sub in subdomains:
                if not isinstance(sub, str) or not sub.strip():
                    return False, f"Invalid empty subdomain under '{domain_name}'"
                if len(sub.split()) < SUBDOMAIN_MIN_WORDS:
                    return (
                        False,
                        f"Subdomain '{sub}' under '{domain_name}' is too short "
                        f"(need >= {SUBDOMAIN_MIN_WORDS} words describing a concrete spoken scenario)",
                    )
                norm_sub = sub.strip().lower()
                if norm_sub in seen_subs:
                    return False, f"Duplicate subdomain '{sub}' across catalog"
                seen_subs.add(norm_sub)

    return True, ""


def save_in_file(output_path: Path, domain_data: dict) -> None:
    """Write validated domain dictionary to disk as formatted JSON."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(domain_data, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate data/taxonomy/domain.json using a 7B model via vLLM."
    )
    parser.add_argument(
        "--model",
        default="Qwen/Qwen3-8B-AWQ",
        help="Hugging Face model ID for the 7B model (or AWQ/GPTQ variant).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "data" / "taxonomy" / "domain.json",
    )
    parser.add_argument("--temperature", type=float, default=0.4)
    parser.add_argument("--top-p", type=float, default=0.95)
    parser.add_argument("--cpu_kv_cache_gb", type=float, default=4.0)
    parser.add_argument("--max-tokens", type=int, default=6500)
    parser.add_argument("--tensor-parallel-size", type=int, default=1)
    parser.add_argument("--max-model-len", type=int, default=8192)
    parser.add_argument("--gpu-memory-utilization", type=float, default=0.80)
    parser.add_argument(
        "--dtype", default="half", help="half (T4/V100) or bfloat16 (L4/A100)"
    )
    parser.add_argument(
        "--quantization", default="awq", help="Optional: awq, gptq, bitsandbytes, none"
    )
    parser.add_argument(
        "--enforce-eager",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Skip torch.compile and CUDA graph capture to save CPU RAM and startup time.",
    )
    parser.add_argument("--retries", type=int, default=3)
    args = parser.parse_args()

    llm = build_llm(
        model=args.model,
        dtype=args.dtype,
        tensor_parallel_size=args.tensor_parallel_size,
        max_model_len=args.max_model_len,
        gpu_memory_utilization=args.gpu_memory_utilization,
        quantization=args.quantization,
        enforce_eager=args.enforce_eager,
        cpu_kv_cache_gb=args.cpu_kv_cache_gb,
    )

    domain_schema = build_domain_schema()
    past_errors: list[str] = []
    failure_reason = ""
    domain_content = None

    for i in range(1, args.retries + 1):
        log_banner(f"try : {i}/{args.retries}")
        user_content = USER_PROMPT
        if past_errors:
            mistakes = "\n".join(f"- {err}" for err in past_errors)
            user_content = (
                f"{USER_PROMPT}\n\n"
                "IMPORTANT: Previous attempts failed validation with these errors. "
                "Prevent ALL of these mistakes and output ONLY valid JSON:\n"
                f"{mistakes}"
            )

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]

        sos = time.perf_counter()
        raw_domain, finish_reason = generate(
            llm=llm,
            messages=messages,
            temperature=args.temperature,
            top_p=args.top_p,
            max_tokens=args.max_tokens,
            seed=i,
            json_schema=domain_schema,
        )
        generation_time = time.perf_counter() - sos
        log_banner(
            f"try {i} finished in {generation_time:.1f}s (finish_reason={finish_reason})"
        )

        if finish_reason == "length":
            print(
                f"[debug] truncated chars={len(raw_domain)}, tail={raw_domain[-300:]!r}"
            )
            failure_reason = (
                f"Output truncated at max_tokens={args.max_tokens}; "
                "keep string descriptions concise so the full JSON fits."
            )
        else:
            domain_content, failure_reason = parse_json(raw_domain)
            if domain_content is not None:
                is_valid, failure_reason = validate_domain_fields(domain_content)
                if is_valid:
                    break

        log_banner(f"try {i} failed: {failure_reason}")
        if failure_reason not in past_errors:
            past_errors.append(failure_reason)
    else:
        log_banner(f"Failed after {args.retries} retries. Last error: {failure_reason}")
        return 1

    save_in_file(args.output, domain_content)
    log_banner(f"Saved domain catalog to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
