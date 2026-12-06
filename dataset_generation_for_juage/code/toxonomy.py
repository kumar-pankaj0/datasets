import argparse
import json
import sys
from pathlib import Path
from vllm import LLM, SamplingParams
from prompts.toxonomy_prompts import (
    SCORE_DIMS,
    SYSTEM_PROMPT,
    USER_PROMPT,
    VALID_SCORES,
)


def build_llm(
    model: str,
    dtype: str,
    max_model_len: int,
    gpu_memory_utilization: float,
    quantization: str | None,
) -> LLM:
    """Initialize the vLLM engine once before the retry loop."""
    vllm_kwargs = {
        "model": model,
        "dtype": dtype,
        "tensor_parallel_size": 1,
        "max_model_len": max_model_len,
        "gpu_memory_utilization": gpu_memory_utilization,
    }
    if quantization:
        vllm_kwargs["quantization"] = quantization
    return LLM(**vllm_kwargs)


def generate(
    llm: LLM, messages: list[dict], temperature: float, max_tokens: int
) -> str:
    """Run one chat generation turn on an already-loaded vLLM engine."""
    sampling_params = SamplingParams(
        temperature=temperature, top_p=0.9, max_tokens=max_tokens
    )
    outputs = llm.chat(
        messages=[messages],
        sampling_params=sampling_params,
        chat_template_kwargs={"enable_thinking": False},
    )
    return outputs[0].outputs[0].text


def parse_json(raw_taxonomy: str) -> tuple[dict | None, str]:
    """Strip optional markdown fences and parse raw LLM text into a dict."""
    text = (raw_taxonomy or "").strip()
    if not text:
        return None, "Model returned empty output."

    if text.startswith("```"):
        lines = text.splitlines()[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    try:
        taxonomy = json.loads(text)
    except json.JSONDecodeError as err:
        return None, f"Invalid JSON: {err}"

    if not isinstance(taxonomy, dict):
        return None, f"Expected a JSON object, got {type(taxonomy).__name__}."

    return taxonomy, ""


def validate_taxonomy_fields(taxonomy: dict) -> tuple[bool, str]:
    """Validate required keys, counts, and score_rule values."""
    required = {
        "schema_version",
        "spec_reference",
        "target_dataset_file",
        "total_rows",
        "batch_size",
        "total_batches",
        "agent_usage_guide",
        "domains",
        "lengths",
        "input_noise_taxonomy",
        "output_behavior_taxonomy",
        "score_distribution_summary",
    }
    missing = sorted(required - taxonomy.keys())
    if missing:
        return False, f"Missing top-level keys: {missing}"

    if taxonomy.get("total_rows") != 6000:
        return False, f"Expected total_rows=6000, got {taxonomy.get('total_rows')}"
    if taxonomy.get("batch_size") != 50:
        return False, f"Expected batch_size=50, got {taxonomy.get('batch_size')}"
    if taxonomy.get("total_batches") != 120:
        return False, f"Expected total_batches=120, got {taxonomy.get('total_batches')}"

    expected_counts = {
        "domains": 12,
        "lengths": 3,
        "input_noise_taxonomy": 11,
        "output_behavior_taxonomy": 16,
    }
    for key, count in expected_counts.items():
        val = taxonomy.get(key)
        if not isinstance(val, list) or len(val) != count:
            got = len(val) if isinstance(val, list) else type(val).__name__
            return False, f"Expected {count} items in {key}, got {got}"

    for key in ("domains", "lengths", "output_behavior_taxonomy"):
        share_sum = sum(float(item.get("share", 0.0)) for item in taxonomy[key])
        if abs(share_sum - 1.0) > 1e-3:
            return False, f"Shares in {key} must sum to 1.00, got {share_sum:.4f}"

    for behavior in taxonomy["output_behavior_taxonomy"]:
        rule = behavior.get("score_rule", {})
        for dim in SCORE_DIMS:
            vals = rule.get(dim)
            if (
                not isinstance(vals, list)
                or not vals
                or any(v not in VALID_SCORES for v in vals)
            ):
                return False, f"Invalid score_rule.{dim} in {behavior.get('id')}"

    return True, ""


def save_in_file(output_path: Path, taxonomy: dict) -> None:
    """Write validated taxonomy dictionary to disk as formatted JSON."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(taxonomy, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate taxonomy.json using a 7B model via vLLM."
    )
    parser.add_argument(
        "--model",
        default="Qwen/Qwen3-8B-AWQ",
        help="Hugging Face model ID for the 7B model (or AWQ/GPTQ variant).",
    )
    parser.add_argument("--output", type=Path, default=Path("taxonomy.json"))
    parser.add_argument("--temperature", type=float, default=0.2)
    parser.add_argument("--max-tokens", type=int, default=6000)
    parser.add_argument("--max-model-len", type=int, default=16384)
    parser.add_argument("--gpu-memory-utilization", type=float, default=0.90)
    parser.add_argument(
        "--dtype", default="half", help="half (T4/V100) or bfloat16 (L4/A100)"
    )
    parser.add_argument(
        "--quantization", default="awq", help="Optional: awq, gptq, bitsandbytes"
    )
    parser.add_argument("--retries", type=int, default=3)
    args = parser.parse_args()

    llm = build_llm(
        model=args.model,
        dtype=args.dtype,
        max_model_len=args.max_model_len,
        gpu_memory_utilization=args.gpu_memory_utilization,
        quantization=args.quantization,
    )

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": USER_PROMPT},
    ]
    raw_taxonomy = ""
    failure_reason = ""
    taxonomy_content = None

    for i in range(1, args.retries + 1):
        print(f"try : {i}/{args.retries}")
        if failure_reason:
            messages.append({"role": "assistant", "content": raw_taxonomy})
            messages.append(
                {
                    "role": "user",
                    "content": f"Previous JSON failed validation: {failure_reason}. Fix and output ONLY valid JSON.",
                }
            )

        raw_taxonomy = generate(
            llm=llm,
            messages=messages,
            temperature=args.temperature,
            max_tokens=args.max_tokens,
        )
        taxonomy_content, failure_reason = parse_json(raw_taxonomy)
        if taxonomy_content is None:
            continue

        is_valid, failure_reason = validate_taxonomy_fields(taxonomy_content)
        if is_valid:
            break
    else:
        print(f"Failed after {args.retries} retries. Last error: {failure_reason}")
        return 1

    save_in_file(args.output, taxonomy_content)
    print(f"Saved taxonomy to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
