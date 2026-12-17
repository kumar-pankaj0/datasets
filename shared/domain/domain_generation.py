import argparse
import asyncio
import inspect
import json
import re
import sys
import time
from pathlib import Path

DOMAIN_DIR = Path(__file__).resolve().parent
DATASETS_DIR = DOMAIN_DIR.parents[1]
for path_entry in (DOMAIN_DIR, DATASETS_DIR):
    if str(path_entry) not in sys.path:
        sys.path.insert(0, str(path_entry))

from domain_prompts import (
    EVERYDAY_DOMAIN_RANGE,
    SUBDOMAIN_MIN_WORDS,
    SUBDOMAIN_RANGE,
    TECH_DOMAIN_RANGE,
    build_prompts,
)
from llm.factory import build_client, build_domain_schema

PHASES = ("domain-generation", "subdomain-generation")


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


def save_in_file(output_path: Path, domain_data: dict) -> None:
    """Write validated data to disk as formatted JSON."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(domain_data, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def domain_slug(domain_name: str) -> str:
    """Turn a domain name into a safe lowercase filename."""
    parts = re.split(r"[^a-z0-9]+", domain_name.strip().lower())
    return "_".join(part for part in parts if part) or "domain"


def validate_domains(content: dict) -> tuple[bool, str]:
    """Validate the phase-1 parent domain lists."""
    expected_keys = {"technical", "everyday"}
    actual_keys = set(content.keys())
    missing = sorted(expected_keys - actual_keys)
    if missing:
        return False, f"Missing top-level keys: {missing}"
    extra = sorted(actual_keys - expected_keys)
    if extra:
        return False, f"Unexpected top-level keys: {extra}"

    ranges = {
        "technical": TECH_DOMAIN_RANGE,
        "everyday": EVERYDAY_DOMAIN_RANGE,
    }
    seen: set[str] = set()
    for bucket, (min_dom, max_dom) in ranges.items():
        names = content[bucket]
        if not isinstance(names, list):
            return False, f"Expected '{bucket}' to be a list of domain names"
        if not (min_dom <= len(names) <= max_dom):
            return (
                False,
                f"Expected {min_dom}..{max_dom} domains in '{bucket}', got {len(names)}",
            )
        for name in names:
            if not isinstance(name, str) or not name.strip():
                return False, f"Invalid empty domain name in '{bucket}'"
            normalized = name.strip().lower()
            if normalized in seen:
                return False, f"Duplicate domain name '{name}'"
            seen.add(normalized)
    return True, ""


def validate_subdomains(
    content: dict,
    expected_domain: str | None,
    existing_scenarios: set[str],
) -> tuple[bool, str]:
    """Validate one phase-2 scenario list for a single domain."""
    expected_keys = {"domain", "subdomains"}
    actual_keys = set(content.keys())
    missing = sorted(expected_keys - actual_keys)
    if missing:
        return False, f"Missing top-level keys: {missing}"
    extra = sorted(actual_keys - expected_keys)
    if extra:
        return False, f"Unexpected top-level keys: {extra}"

    domain = content["domain"]
    if not isinstance(domain, str) or not domain.strip():
        return False, "Missing or empty 'domain'"
    if (
        expected_domain is not None
        and domain.strip().lower() != expected_domain.strip().lower()
    ):
        return False, f"Expected domain '{expected_domain}', got '{domain}'"

    scenarios = content["subdomains"]
    if not isinstance(scenarios, list):
        return False, "Expected 'subdomains' to be a list of scenarios"
    min_sub, max_sub = SUBDOMAIN_RANGE
    if not (min_sub <= len(scenarios) <= max_sub):
        return (
            False,
            f"Expected {min_sub}..{max_sub} subdomains, got {len(scenarios)}",
        )

    seen = {item.strip().lower() for item in existing_scenarios}
    for scenario in scenarios:
        if not isinstance(scenario, str) or not scenario.strip():
            return False, "Invalid empty subdomain scenario"
        if len(scenario.split()) < SUBDOMAIN_MIN_WORDS:
            return (
                False,
                f"Subdomain '{scenario}' is too short (need >= {SUBDOMAIN_MIN_WORDS} words)",
            )
        normalized = scenario.strip().lower()
        if normalized in seen:
            return False, f"Duplicate subdomain '{scenario}'"
        seen.add(normalized)
    return True, ""


def metrics_validation(
    content: dict,
    phase: str,
    expected_domain: str | None = None,
    existing_scenarios: set[str] | None = None,
) -> tuple[bool, str]:
    """Validate one generated result for the active phase."""
    if phase == "domain-generation":
        return validate_domains(content)
    return validate_subdomains(content, expected_domain, existing_scenarios or set())


def load_domains(domains_file: Path, only_domain: str | None = None) -> list[str]:
    """Load parent domains from the phase-1 file, optionally keeping one domain."""
    data = json.loads(domains_file.read_text(encoding="utf-8"))
    domains = list(data.get("technical", [])) + list(data.get("everyday", []))
    if only_domain is None:
        return domains

    wanted = only_domain.strip().lower()
    domains = [domain for domain in domains if domain.strip().lower() == wanted]
    if not domains:
        raise ValueError(f"Domain '{only_domain}' not found in {domains_file}")
    return domains


def load_existing_scenarios(subdomains_dir: Path) -> set[str]:
    """Collect normalized scenarios from already-saved subdomain files."""
    scenarios: set[str] = set()
    if not subdomains_dir.exists():
        return scenarios

    for path in sorted(subdomains_dir.glob("*.json")):
        try:
            content = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            log_banner(f"Skipping unreadable scenario file: {path}")
            continue
        for scenario in content.get("subdomains", []):
            if isinstance(scenario, str):
                scenarios.add(scenario.strip().lower())
    return scenarios


def build_messages(
    user_prompts: list[str], system_prompt: str
) -> list[list[dict[str, str]]]:
    """Wrap each user prompt with the system prompt as one conversation."""
    return [
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ]
        for prompt in user_prompts
    ]


def check_generation(
    text: str,
    finish_reason: str | None,
    args,
    expected_domain: str | None,
    existing_scenarios: set[str],
) -> tuple[dict | None, str]:
    """Parse and validate one raw model reply."""
    if finish_reason == "length":
        return (
            None,
            f"Output truncated at max_tokens={args.max_tokens}; keep output concise.",
        )

    content, error = parse_json(text)
    if content is None:
        return None, error

    is_valid, error = metrics_validation(
        content, args.phase, expected_domain, existing_scenarios
    )
    if not is_valid:
        return None, error
    return content, ""


def generate_batch(
    llm,
    conversations: list[list[dict[str, str]]],
    expected_domains: list[str | None],
    schema: dict,
    args,
    existing_scenarios: set[str],
) -> list[tuple[int, dict]]:
    """Generate, validate, and retry only the failed items in one batch."""
    pending = list(enumerate(conversations))
    valid: list[tuple[int, dict]] = []

    for attempt in range(1, args.retries + 1):
        if not pending:
            break

        started = time.perf_counter()
        generate_call = llm.generate(
            conversations=[conversation for _, conversation in pending],
            temperature=args.temperature,
            top_p=args.top_p,
            max_tokens=args.max_tokens,
            seed=attempt,
            json_schema=schema,
        )
        results = (
            asyncio.run(generate_call)
            if inspect.iscoroutinefunction(llm.generate)
            else generate_call
        )
        elapsed = time.perf_counter() - started
        log_banner(
            f"attempt {attempt}/{args.retries} | items={len(pending)} | {elapsed:.1f}s"
        )

        next_pending = []
        for (index, conversation), result in zip(pending, results):
            if isinstance(result, dict):
                text = result.get("output") or ""
                finish_reason = result.get("finish_reason")
                api_error = result.get("error") or ""
            else:
                text, finish_reason = result
                api_error = ""

            if api_error:
                content, error = None, api_error
            else:
                content, error = check_generation(
                    text,
                    finish_reason,
                    args,
                    expected_domains[index],
                    existing_scenarios,
                )
            if content is not None:
                valid.append((index, content))
                for scenario in content.get("subdomains", []):
                    existing_scenarios.add(scenario.strip().lower())
                continue

            log_banner(f"item {index} failed: {error}")
            if attempt < args.retries:
                conversation.append(
                    {
                        "role": "user",
                        "content": (
                            f"Your previous reply failed validation: {error}. "
                            "Fix it and return ONLY valid JSON."
                        ),
                    }
                )
            next_pending.append((index, conversation))
        pending = next_pending

    return valid


def save_phase_result(
    args, content: dict, domain_name: str | None = None
) -> None:
    """Save one validated result for the active phase."""
    if args.phase == "domain-generation":
        save_in_file(args.domains_file, content)
        log_banner(f"Saved parent domains to {args.domains_file}")
        return

    path = args.output.parent / "subdomains" / f"{domain_slug(domain_name or '')}.json"
    save_in_file(path, content)
    log_banner(f"Saved scenarios for {domain_name} to {path}")


def merge_subdomains(args) -> bool:
    """Merge the domains file and subdomain files into the final catalog."""
    domains_data = json.loads(args.domains_file.read_text(encoding="utf-8"))
    subdomains_dir = args.output.parent / "subdomains"
    merged: dict[str, dict[str, list[str]]] = {"technical": {}, "everyday": {}}
    missing: list[str] = []

    for bucket in ("technical", "everyday"):
        for domain in domains_data.get(bucket, []):
            path = subdomains_dir / f"{domain_slug(domain)}.json"
            if not path.exists():
                missing.append(domain)
                continue
            content = json.loads(path.read_text(encoding="utf-8"))
            merged[bucket][domain] = content.get("subdomains", [])

    if missing:
        log_banner(
            f"Merge failed: missing subdomain files for {len(missing)} domains: {missing}"
        )
        return False

    save_in_file(args.output, merged)
    log_banner(f"Saved merged catalog to {args.output}")
    return True


def build_parser() -> argparse.ArgumentParser:
    def add_common_args(command_parser) -> None:
        command_parser.add_argument(
            "--phase",
            choices=PHASES,
            required=True,
            help=(
                "domain-generation makes parent domains; "
                "subdomain-generation makes scenarios per domain."
            ),
        )
        command_parser.add_argument(
            "--domains-file",
            type=Path,
            default=DOMAIN_DIR / "domains.json",
            help="Phase 1 output and phase 2 input (parent domains only).",
        )
        command_parser.add_argument(
            "--output",
            type=Path,
            default=DOMAIN_DIR / "domain.json",
            help="Final merged catalog written after subdomain-generation.",
        )
        command_parser.add_argument(
            "--domain",
            default=None,
            help="Optional: subdomain-generation only for this domain.",
        )
        command_parser.add_argument(
            "--n-procs",
            type=int,
            default=4,
            help="Batch size: how many domains' conversations go in one generate call.",
        )
        command_parser.add_argument("--temperature", type=float, default=0.4)
        command_parser.add_argument("--top-p", type=float, default=0.95)
        command_parser.add_argument("--max-tokens", type=int, default=12288)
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
        help="API key (falls back to the OPENROUTER_API_KEY environment variable).",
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
    vllm_parser.add_argument("--max-model-len", type=int, default=16384)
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

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    if args.phase == "domain-generation" and args.domain is not None:
        parser.error("--domain is only used for subdomain-generation")
    if args.phase == "subdomain-generation" and not args.domains_file.exists():
        parser.error(f"--domains-file does not exist: {args.domains_file}")

    llm = build_client(args.service, args)
    schema = build_domain_schema(args.phase)

    domains = None
    if args.phase == "subdomain-generation":
        domains = load_domains(args.domains_file, args.domain)

    system_prompt, user_prompts = build_prompts(args.phase, domains)
    conversations = build_messages(user_prompts, system_prompt)

    subdomains_dir = args.output.parent / "subdomains"
    existing_scenarios: set[str] = set()
    if args.phase == "subdomain-generation":
        existing_scenarios = load_existing_scenarios(subdomains_dir)

    total_saved = 0
    for start in range(0, len(conversations), args.n_procs):
        batch = conversations[start : start + args.n_procs]
        batch_domains = (
            domains[start : start + args.n_procs]
            if domains is not None
            else [None] * len(batch)
        )
        results = generate_batch(
            llm=llm,
            conversations=batch,
            expected_domains=batch_domains,
            schema=schema,
            args=args,
            existing_scenarios=existing_scenarios,
        )
        for index, content in results:
            save_phase_result(args, content, batch_domains[index])
            total_saved += 1

    if total_saved == 0:
        log_banner(f"Failed ({args.phase}): no valid results")
        return 1

    if args.phase == "subdomain-generation":
        if not merge_subdomains(args):
            return 1

    log_banner(f"Done ({args.phase})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
