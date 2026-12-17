#!/usr/bin/env python3
"""Initialize domain.json after Phase 1 or merge all Phase 2 scenarios into domain.json."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from validate import (
    DEFAULT_DOMAINS_FILE,
    DEFAULT_MAX_SIMILARITY,
    DEFAULT_MIN_WORDS,
    DEFAULT_SUBDOMAINS_DIR,
    load_json,
    load_known_domains,
    slugify,
    validate_phase1,
    validate_subdomain_file,
)

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_FILE = SCRIPT_DIR.parent / "domain.json"


def init_domain_json(domains_file: Path, output_file: Path) -> int:
    errors = validate_phase1(domains_file)
    if errors:
        print("INIT FAILED: domains.json has errors:")
        for err in errors:
            print(f"  - {err}")
        return 1

    domains_data = load_json(domains_file)
    skeleton = {
        "technical": {domain: [] for domain in domains_data["technical"]},
        "everyday": {domain: [] for domain in domains_data["everyday"]},
    }
    output_file.parent.mkdir(parents=True, exist_ok=True)
    output_file.write_text(json.dumps(skeleton, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"INIT PASS: wrote {len(skeleton['technical'])} technical and "
        f"{len(skeleton['everyday'])} everyday empty domain keys to {output_file}"
    )
    return 0


def merge_into_domain_json(
    domains_file: Path,
    subdomains_dir: Path,
    output_file: Path,
    min_count: int | None,
    max_count: int | None,
    min_words: int,
    max_similarity: float,
) -> int:
    p1_errors = validate_phase1(domains_file)
    if p1_errors:
        print("MERGE FAILED: domains.json has errors:")
        for err in p1_errors:
            print(f"  - {err}")
        return 1

    domains_data = load_json(domains_file)
    known_domains = load_known_domains(domains_file)
    seen_global: dict[str, str] = {}
    global_tokens: list[tuple[str, str, set[str]]] = []
    all_errors: list[str] = []
    merged: dict[str, dict[str, list[str]]] = {"technical": {}, "everyday": {}}
    total_scenarios = 0

    for bucket in ("technical", "everyday"):
        for domain in domains_data[bucket]:
            fpath = subdomains_dir / f"{slugify(domain)}.json"
            if not fpath.exists():
                all_errors.append(f"Missing subdomain file for '{domain}': {fpath.name}")
                continue
            errs, accepted = validate_subdomain_file(
                fpath,
                seen_global,
                global_tokens,
                known_domains,
                min_count,
                max_count,
                min_words,
                max_similarity,
            )
            if errs:
                all_errors.extend(errs)
                continue
            for norm, toks in accepted:
                seen_global[norm] = fpath.name
                global_tokens.append((fpath.name, norm, toks))
            sub_data = load_json(fpath)
            scenarios = [s.strip() for s in sub_data["subdomains"]]
            merged[bucket][domain] = scenarios
            total_scenarios += len(scenarios)

    if all_errors:
        print(f"MERGE FAILED ({len(all_errors)} errors). Fix these before updating {output_file}:")
        for err in all_errors:
            print(f"  - {err}")
        return 1

    output_file.parent.mkdir(parents=True, exist_ok=True)
    output_file.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"MERGE PASS: updated {output_file} with {len(merged['technical'])} technical domains, "
        f"{len(merged['everyday'])} everyday domains, and {total_scenarios} unique scenarios."
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize or merge domain.json.")
    parser.add_argument("--init", action="store_true", help="Write empty domain keys from domains.json into domain.json.")
    parser.add_argument("--domains-file", type=Path, default=DEFAULT_DOMAINS_FILE)
    parser.add_argument("--subdomains-dir", type=Path, default=DEFAULT_SUBDOMAINS_DIR)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_FILE)
    parser.add_argument("--min-count", type=int, default=None)
    parser.add_argument("--max-count", type=int, default=None)
    parser.add_argument("--min-words", type=int, default=DEFAULT_MIN_WORDS)
    parser.add_argument("--max-similarity", type=float, default=DEFAULT_MAX_SIMILARITY)
    args = parser.parse_args()

    if args.init:
        return init_domain_json(args.domains_file, args.output)
    return merge_into_domain_json(
        args.domains_file,
        args.subdomains_dir,
        args.output,
        args.min_count,
        args.max_count,
        args.min_words,
        args.max_similarity,
    )


if __name__ == "__main__":
    sys.exit(main())
