#!/usr/bin/env python3
"""Validate Phase 1 domain lists and Phase 2 per-domain scenario files."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_DOMAINS_FILE = SCRIPT_DIR / "outputs" / "domains.json"
DEFAULT_SUBDOMAINS_DIR = SCRIPT_DIR / "outputs" / "subdomains"
DEFAULT_MIN_WORDS = 10
DEFAULT_MAX_SIMILARITY = 0.65

STOPWORDS = {
    "a", "an", "the", "to", "for", "of", "in", "on", "at", "by", "with",
    "from", "about", "after", "before", "during", "and", "or", "her",
    "his", "their", "into", "over", "using", "while",
}


def slugify(domain: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", domain.strip().lower()).strip("_")


def normalize_text(text: str) -> str:
    return " ".join(text.strip().lower().split())


def content_tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower())) - STOPWORDS


def jaccard_similarity(a: set[str], b: set[str]) -> float:
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def load_json(path: Path) -> Any:
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def validate_phase1(
    domains_file: Path,
    tech_min: int | None = None,
    tech_max: int | None = None,
    everyday_min: int | None = None,
    everyday_max: int | None = None,
) -> list[str]:
    errors: list[str] = []
    try:
        data = load_json(domains_file)
    except Exception as exc:
        return [f"Failed to load {domains_file}: {exc}"]

    if not isinstance(data, dict):
        return ["domains.json must be a JSON object."]

    expected_keys = {"technical", "everyday"}
    if set(data.keys()) != expected_keys:
        return [f"Expected exact keys {sorted(expected_keys)}, got {sorted(data.keys())}"]

    seen: dict[str, str] = {}
    bounds = {
        "technical": (tech_min, tech_max),
        "everyday": (everyday_min, everyday_max),
    }

    for bucket, (low, high) in bounds.items():
        items = data[bucket]
        if not isinstance(items, list) or len(items) == 0:
            errors.append(f"'{bucket}' must be a non-empty JSON array.")
            continue
        if low is not None and len(items) < low:
            errors.append(f"'{bucket}' has {len(items)} domains; minimum is {low}.")
        if high is not None and len(items) > high:
            errors.append(f"'{bucket}' has {len(items)} domains; maximum is {high}.")

        for idx, name in enumerate(items):
            if not isinstance(name, str) or not name.strip():
                errors.append(f"{bucket}[{idx}] must be a non-empty string.")
                continue
            norm = normalize_text(name)
            if norm in seen:
                errors.append(f"Duplicate domain '{name}' in '{bucket}' (already in '{seen[norm]}').")
            else:
                seen[norm] = bucket

    return errors


def load_known_domains(domains_file: Path) -> dict[str, str]:
    """Return {normalized_domain: original_domain} if domains.json exists."""
    if not domains_file.exists():
        return {}
    data = load_json(domains_file)
    known: dict[str, str] = {}
    for bucket in ("technical", "everyday"):
        for name in data.get(bucket, []):
            if isinstance(name, str) and name.strip():
                known[normalize_text(name)] = name.strip()
    return known


def validate_subdomain_file(
    file_path: Path,
    other_scenarios: dict[str, str],
    other_tokens: list[tuple[str, str, set[str]]],
    known_domains: dict[str, str],
    min_count: int | None = None,
    max_count: int | None = None,
    min_words: int = DEFAULT_MIN_WORDS,
    max_similarity: float = DEFAULT_MAX_SIMILARITY,
) -> tuple[list[str], list[tuple[str, set[str]]]]:
    """Validate one subdomain file. Returns (errors, [(norm_text, token_set), ...])."""
    errors: list[str] = []
    accepted: list[tuple[str, set[str]]] = []

    try:
        data = load_json(file_path)
    except Exception as exc:
        return [f"{file_path.name}: failed to parse JSON ({exc})"], []

    if not isinstance(data, dict):
        return [f"{file_path.name}: root must be a JSON object."], []

    expected_keys = {"domain", "subdomains"}
    if set(data.keys()) != expected_keys:
        return [f"{file_path.name}: expected exact keys {sorted(expected_keys)}, got {sorted(data.keys())}"], []

    domain = data["domain"]
    subdomains = data["subdomains"]

    if not isinstance(domain, str) or not domain.strip():
        errors.append(f"{file_path.name}: 'domain' must be a non-empty string.")
    else:
        expected_slug = f"{slugify(domain)}.json"
        if file_path.name != expected_slug:
            errors.append(f"{file_path.name}: filename does not match domain '{domain}' (expected {expected_slug}).")
        if known_domains and normalize_text(domain) not in known_domains:
            errors.append(f"{file_path.name}: domain '{domain}' is not listed in domains.json.")

    if not isinstance(subdomains, list) or len(subdomains) == 0:
        errors.append(f"{file_path.name}: 'subdomains' must be a non-empty JSON array.")
        return errors, []

    if min_count is not None and len(subdomains) < min_count:
        errors.append(f"{file_path.name}: has {len(subdomains)} scenarios; minimum is {min_count}.")
    if max_count is not None and len(subdomains) > max_count:
        errors.append(f"{file_path.name}: has {len(subdomains)} scenarios; maximum is {max_count}.")

    local_seen: set[str] = set()
    local_tokens: list[tuple[int, str, set[str]]] = []

    for idx, scenario in enumerate(subdomains):
        if not isinstance(scenario, str) or not scenario.strip():
            errors.append(f"{file_path.name}[{idx}]: scenario must be a non-empty string.")
            continue

        wc = len(scenario.split())
        if wc < min_words:
            errors.append(f"{file_path.name}[{idx}]: only {wc} words (min {min_words}): '{scenario}'")

        norm = normalize_text(scenario)
        toks = content_tokens(scenario)

        if norm in local_seen:
            errors.append(f"{file_path.name}[{idx}]: exact duplicate inside same file: '{scenario}'")
            continue
        if norm in other_scenarios:
            errors.append(
                f"{file_path.name}[{idx}]: exact duplicate of scenario in {other_scenarios[norm]}: '{scenario}'"
            )
            continue

        near_dup = False
        if max_similarity < 1.0:
            for prev_idx, prev_text, prev_toks in local_tokens:
                sim = jaccard_similarity(toks, prev_toks)
                if sim >= max_similarity:
                    errors.append(
                        f"{file_path.name}[{idx}]: near-duplicate ({sim:.2f}) of [{prev_idx}] in same file: '{scenario}'"
                    )
                    near_dup = True
                    break
            if not near_dup:
                for other_file, other_text, other_toks in other_tokens:
                    sim = jaccard_similarity(toks, other_toks)
                    if sim >= max_similarity:
                        errors.append(
                            f"{file_path.name}[{idx}]: near-duplicate ({sim:.2f}) of {other_file}: '{scenario}' <-> '{other_text}'"
                        )
                        near_dup = True
                        break

        if not near_dup:
            local_seen.add(norm)
            local_tokens.append((idx, scenario, toks))
            accepted.append((norm, toks))

    return errors, accepted


def collect_other_scenarios(
    subdomains_dir: Path, exclude_file: Path | None = None
) -> tuple[dict[str, str], list[tuple[str, str, set[str]]]]:
    seen: dict[str, str] = {}
    tokens: list[tuple[str, str, set[str]]] = []
    if not subdomains_dir.exists():
        return seen, tokens
    for path in sorted(subdomains_dir.glob("*.json")):
        if exclude_file is not None and path.resolve() == exclude_file.resolve():
            continue
        try:
            data = load_json(path)
        except Exception:
            continue
        if isinstance(data, dict) and isinstance(data.get("subdomains"), list):
            for s in data["subdomains"]:
                if isinstance(s, str) and s.strip():
                    norm = normalize_text(s)
                    seen.setdefault(norm, path.name)
                    tokens.append((path.name, s.strip(), content_tokens(s)))
    return seen, tokens


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Phase 1 domains or Phase 2 scenarios.")
    parser.add_argument("--phase", type=int, choices=[1, 2], required=True)
    parser.add_argument("--domains-file", type=Path, default=DEFAULT_DOMAINS_FILE)
    parser.add_argument("--subdomains-dir", type=Path, default=DEFAULT_SUBDOMAINS_DIR)
    parser.add_argument("--file", type=Path, default=None, help="Single Phase 2 subdomain JSON file to validate.")
    parser.add_argument("--all", action="store_true", help="Validate all Phase 2 subdomain files and cross-file duplicates.")
    parser.add_argument("--tech-min", type=int, default=None)
    parser.add_argument("--tech-max", type=int, default=None)
    parser.add_argument("--everyday-min", type=int, default=None)
    parser.add_argument("--everyday-max", type=int, default=None)
    parser.add_argument("--min-count", type=int, default=None)
    parser.add_argument("--max-count", type=int, default=None)
    parser.add_argument("--min-words", type=int, default=DEFAULT_MIN_WORDS)
    parser.add_argument(
        "--max-similarity",
        type=float,
        default=DEFAULT_MAX_SIMILARITY,
        help="Max allowed Jaccard word overlap between two scenarios (default 0.65; set 1.0 to disable).",
    )
    args = parser.parse_args()

    if args.phase == 1:
        errors = validate_phase1(
            args.domains_file, args.tech_min, args.tech_max, args.everyday_min, args.everyday_max
        )
        if errors:
            print("PHASE 1 VALIDATION FAILED:")
            for err in errors:
                print(f"  - {err}")
            return 1
        data = load_json(args.domains_file)
        print(
            f"PHASE 1 PASS: {len(data['technical'])} technical domains, "
            f"{len(data['everyday'])} everyday domains, 0 duplicates."
        )
        return 0

    if not args.file and not args.all:
        print("ERROR: For --phase 2, pass either --file <path> or --all.")
        return 1

    known_domains = load_known_domains(args.domains_file)

    if args.file:
        other_exact, other_toks = collect_other_scenarios(args.subdomains_dir, exclude_file=args.file)
        errors, accepted = validate_subdomain_file(
            args.file,
            other_exact,
            other_toks,
            known_domains,
            args.min_count,
            args.max_count,
            args.min_words,
            args.max_similarity,
        )
        if errors:
            print(f"PHASE 2 VALIDATION FAILED ({args.file.name}):")
            for err in errors:
                print(f"  - {err}")
            return 1
        print(
            f"PHASE 2 PASS ({args.file.name}): {len(accepted)} unique scenarios, "
            f"0 exact or near-duplicates (threshold {args.max_similarity})."
        )
        return 0

    p1_errors = validate_phase1(
        args.domains_file, args.tech_min, args.tech_max, args.everyday_min, args.everyday_max
    )
    if p1_errors:
        print("PHASE 1 FILE INVALID:")
        for err in p1_errors:
            print(f"  - {err}")
        return 1

    domains_data = load_json(args.domains_file)
    expected_domains = domains_data["technical"] + domains_data["everyday"]
    all_errors: list[str] = []
    seen_global: dict[str, str] = {}
    global_tokens: list[tuple[str, str, set[str]]] = []
    total_scenarios = 0

    for domain in expected_domains:
        fpath = args.subdomains_dir / f"{slugify(domain)}.json"
        if not fpath.exists():
            all_errors.append(f"Missing subdomain file for '{domain}': {fpath.name}")
            continue
        errs, accepted = validate_subdomain_file(
            fpath,
            seen_global,
            global_tokens,
            known_domains,
            args.min_count,
            args.max_count,
            args.min_words,
            args.max_similarity,
        )
        all_errors.extend(errs)
        for norm, toks in accepted:
            seen_global[norm] = fpath.name
            global_tokens.append((fpath.name, norm, toks))
        total_scenarios += len(accepted)

    if all_errors:
        print(f"PHASE 2 FULL VALIDATION FAILED ({len(all_errors)} errors):")
        for err in all_errors:
            print(f"  - {err}")
        return 1

    print(
        f"PHASE 2 ALL PASS: {len(expected_domains)} domains, "
        f"{total_scenarios} total scenarios, 0 exact or near-duplicates (threshold {args.max_similarity})."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
