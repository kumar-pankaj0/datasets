import argparse
import json
import sys
from pathlib import Path
import time

DOMAIN_DIR = Path(__file__).resolve().parent
if str(DOMAIN_DIR) not in sys.path:
    sys.path.insert(0, str(DOMAIN_DIR))

LLM_DIR = DOMAIN_DIR / "llm"
if str(LLM_DIR) not in sys.path:
    sys.path.insert(0, str(LLM_DIR))

from domain_prompts import (
    EVERYDAY_DOMAIN_RANGE,
    SUBDOMAIN_MIN_WORDS,
    SUBDOMAIN_RANGE,
    SYSTEM_PROMPT,
    TECH_DOMAIN_RANGE,
    USER_PROMPT,
)
from llm.factory import build_client, build_domain_schema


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
    def add_common_args(command_parser) -> None:
        command_parser.add_argument(
            "--output",
            type=Path,
            default=DOMAIN_DIR / "domain.json",
        )
        command_parser.add_argument("--temperature", type=float, default=0.4)
        command_parser.add_argument("--top-p", type=float, default=0.95)
        command_parser.add_argument("--max-tokens", type=int, default=6500)
        command_parser.add_argument("--retries", type=int, default=3)

    parser = argparse.ArgumentParser(
        description="Generate shared/domain/domain.json via the API or a local vLLM model."
    )
    subparser = parser.add_subparsers(dest="service", required=True)

    api_parser = subparser.add_parser(
        "api", help="Generate through an OpenAI-compatible API."
    )
    api_parser.add_argument(
        "--model",
        default=None,
        help="API model name (uses the client default when omitted).",
    )
    api_parser.add_argument(
        "--base-url",
        default=None,
        help="API base URL (uses the client default when omitted).",
    )
    api_parser.add_argument(
        "--api-key",
        default=None,
        help="API key (falls back to the GEMINI_API_KEY environment variable).",
    )
    add_common_args(api_parser)

    vllm_parser = subparser.add_parser(
        "vllm", help="Generate with a local vLLM model."
    )
    vllm_parser.add_argument(
        "--model",
        default="Qwen/Qwen3-8B-AWQ",
        help="Hugging Face model ID for the 7B model (or AWQ/GPTQ variant).",
    )
    vllm_parser.add_argument("--cpu_kv_cache_gb", type=float, default=4.0)
    vllm_parser.add_argument("--tensor-parallel-size", type=int, default=1)
    vllm_parser.add_argument("--max-model-len", type=int, default=8192)
    vllm_parser.add_argument("--gpu-memory-utilization", type=float, default=0.80)
    vllm_parser.add_argument(
        "--dtype", default="half", help="half (T4/V100) or bfloat16 (L4/A100)"
    )
    vllm_parser.add_argument(
        "--quantization", default="awq", help="Optional: awq, gptq, bitsandbytes, none"
    )
    vllm_parser.add_argument(
        "--enforce-eager",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Skip torch.compile and CUDA graph capture to save CPU RAM and startup time.",
    )
    add_common_args(vllm_parser)

    args = parser.parse_args()
    llm = build_client(args.service, args)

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
        raw_domain, finish_reason = llm.generate(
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
