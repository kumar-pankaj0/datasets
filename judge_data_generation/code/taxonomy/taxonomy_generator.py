import argparse
import json
import math
import re
import sys
from pathlib import Path

LENGTH_SPECS = {
    "short": {
        "share": 0.25,
        "sentence_range": [1, 2],
        "clean_ratio_range": (0.05, 0.10),
        "noise_types_range": [1, 2],
        "total_errors_range": [1, 3],
        "per_noise_range": [1, 2],
        "complexity": {
            "light": {
                "share": 0.25,
                "noise_types_range": [1, 1],
                "total_errors_range": [1, 1],
                "per_noise_range": [1, 1],
            },
            "medium": {
                "share": 0.45,
                "noise_types_range": [1, 2],
                "total_errors_range": [2, 2],
                "per_noise_range": [1, 2],
            },
            "hard": {
                "share": 0.30,
                "noise_types_range": [2, 2],
                "total_errors_range": [2, 3],
                "per_noise_range": [1, 2],
            },
        },
    },
    "medium": {
        "share": 0.50,
        "sentence_range": [2, 5],
        "clean_ratio_range": (0.05, 0.08),
        "noise_types_range": [1, 3],
        "total_errors_range": [2, 6],
        "per_noise_range": [1, 2],
        "complexity": {
            "light": {
                "share": 0.25,
                "noise_types_range": [1, 2],
                "total_errors_range": [2, 3],
                "per_noise_range": [1, 2],
            },
            "medium": {
                "share": 0.45,
                "noise_types_range": [2, 3],
                "total_errors_range": [3, 5],
                "per_noise_range": [1, 2],
            },
            "hard": {
                "share": 0.30,
                "noise_types_range": [2, 3],
                "total_errors_range": [4, 6],
                "per_noise_range": [1, 2],
            },
        },
    },
    "long": {
        "share": 0.25,
        "sentence_range": [6, 10],
        "clean_ratio_range": (0.05, 0.08),
        "noise_types_range": [2, 4],
        "total_errors_range": [4, 10],
        "per_noise_range": [1, 3],
        "complexity": {
            "light": {
                "share": 0.25,
                "noise_types_range": [2, 3],
                "total_errors_range": [4, 6],
                "per_noise_range": [1, 2],
            },
            "medium": {
                "share": 0.45,
                "noise_types_range": [2, 4],
                "total_errors_range": [5, 8],
                "per_noise_range": [1, 3],
            },
            "hard": {
                "share": 0.30,
                "noise_types_range": [3, 4],
                "total_errors_range": [6, 10],
                "per_noise_range": [2, 3],
            },
        },
    },
}

EVERYDAY_NOISE_SCALES = {
    "domain_jargon_collapse": 0.45,
    "proper_noun_accent_drift": 0.75,
    "acronyms_and_spoken_symbols": 0.30,
    "spoken_formatting_triggers": 0.35,
}

SCORE_SHARES = {
    "1": 0.16,
    "3": 0.16,
    "5": 0.16,
    "7": 0.17,
    "9": 0.35,
}


def slugify(text: str) -> str:
    """Convert a domain name into a clean snake_case identifier."""
    cleaned = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return cleaned or "domain"


def allocate_counts(total: int, weights: list[float]) -> list[int]:
    """Allocate integer counts summing strictly to total using largest remainder."""
    if total < 0:
        raise ValueError(f"total must be non-negative, got {total}")
    if not weights:
        raise ValueError("weights must not be empty")

    weight_sum = sum(weights)
    if weight_sum <= 0:
        raise ValueError("sum of weights must be positive")

    exact = [(w / weight_sum) * total for w in weights]
    floors = [math.floor(val) for val in exact]
    remainder = total - sum(floors)

    order = sorted(
        range(len(weights)),
        key=lambda idx: (exact[idx] - floors[idx], weights[idx]),
        reverse=True,
    )
    for idx in order[:remainder]:
        floors[idx] += 1
    return floors


def make_range(min_val: int, max_slack: float, min_upper_pad: int = 0) -> list[int]:
    """Build an inclusive [min, max] integer range where max >= min."""
    upper = max(min_val + min_upper_pad, math.ceil(min_val * max_slack))
    return [min_val, upper]


def load_and_validate_inputs(
    domain_path: Path, raw_noise_path: Path, failure_path: Path
) -> tuple[dict[str, dict[str, list[str]]], list[dict], list[dict]]:
    """Load domain, raw_asr noise, and refined_text failure catalogs."""
    if not domain_path.exists():
        raise FileNotFoundError(f"Domain file not found: {domain_path}")
    if not raw_noise_path.exists():
        raise FileNotFoundError(f"Raw ASR noise file not found: {raw_noise_path}")
    if not failure_path.exists():
        raise FileNotFoundError(f"Failure file not found: {failure_path}")

    domain_data = json.loads(domain_path.read_text(encoding="utf-8"))
    for bucket in ("technical", "everyday"):
        entries = domain_data.get(bucket)
        if not isinstance(entries, dict) or not entries:
            raise ValueError(f"'{bucket}' in {domain_path} must be a non-empty object")
        for dom_name, subs in entries.items():
            if not isinstance(subs, list) or not subs:
                raise ValueError(
                    f"Domain '{dom_name}' in '{bucket}' must have a non-empty subdomain list"
                )

    noise_data = json.loads(raw_noise_path.read_text(encoding="utf-8"))
    noises = noise_data.get("noises")
    if not isinstance(noises, list) or not noises:
        raise ValueError(f"'noises' in {raw_noise_path} must be a non-empty list")

    noise_ids: set[str] = set()
    for item in noises:
        for key in ("idx", "id", "title", "weight", "gen_rule"):
            if key not in item:
                raise ValueError(f"Noise entry missing required key '{key}': {item}")
        if float(item["weight"]) <= 0:
            raise ValueError(f"Noise '{item['id']}' must have positive weight")
        if item["id"] in noise_ids:
            raise ValueError(f"Duplicate noise id '{item['id']}'")
        if "refiner" in item["gen_rule"].lower():
            raise ValueError(f"Noise '{item['id']}' gen_rule mentions the refiner")
        noise_ids.add(item["id"])

    failure_data = json.loads(failure_path.read_text(encoding="utf-8"))
    failures = failure_data.get("failures")
    if not isinstance(failures, list) or not failures:
        raise ValueError(f"'failures' in {failure_path} must be a non-empty list")

    dimensions = {"faithfulness", "noise_removed", "errors_fixed", "formatting"}
    failure_ids: set[str] = set()
    for item in failures:
        for key in ("id", "dimension", "eligible_scores", "weight", "instructions"):
            if key not in item:
                raise ValueError(f"Failure entry missing required key '{key}': {item}")
        if item["id"] in failure_ids:
            raise ValueError(f"Duplicate failure id '{item['id']}'")
        if item["dimension"] not in dimensions:
            raise ValueError(
                f"Failure '{item['id']}' has invalid dimension '{item['dimension']}'"
            )
        if float(item["weight"]) <= 0:
            raise ValueError(f"Failure '{item['id']}' must have positive weight")
        eligible = item["eligible_scores"]
        if not eligible or any(score not in (1, 3, 5, 7) for score in eligible):
            raise ValueError(
                f"Failure '{item['id']}' eligible_scores must be drawn from 1, 3, 5, 7"
            )
        if set(map(str, eligible)) != set(item["instructions"]):
            raise ValueError(
                f"Failure '{item['id']}' instructions must cover exactly {eligible}"
            )
        required_raw = item.get("required_raw")
        if required_raw:
            for noise_id in required_raw.get("noise_ids", []):
                if noise_id not in noise_ids:
                    raise ValueError(
                        f"Failure '{item['id']}' references unknown noise '{noise_id}'"
                    )
        failure_ids.add(item["id"])

    return domain_data, noises, failures


def build_domain_noises(noises: list[dict], group: str) -> list[dict]:
    """Return weighted noise items normalized to sum to 1.0 for the domain group."""
    raw_weights: list[float] = []
    for item in noises:
        scale = EVERYDAY_NOISE_SCALES.get(item["id"], 1.0) if group == "everyday" else 1.0
        raw_weights.append(float(item["weight"]) * scale)

    total_w = sum(raw_weights)
    normalized = [round(w / total_w, 4) for w in raw_weights]
    # Correct rounding drift on the heaviest noise so weights sum strictly to 1.0000
    drift = round(1.0 - sum(normalized), 4)
    if drift != 0:
        max_idx = max(range(len(normalized)), key=lambda idx: normalized[idx])
        normalized[max_idx] = round(normalized[max_idx] + drift, 4)

    return [
        {
            "idx": item["idx"],
            "id": item["id"],
            "title": item["title"],
            "weight": normalized[idx],
            "gen_rule": item["gen_rule"],
        }
        for idx, item in enumerate(noises)
    ]


def build_lengths_block(min_samples: int, max_slack: float) -> dict:
    """Build per-length sample ranges, complexity splits, and noise budgets."""
    length_names = list(LENGTH_SPECS.keys())
    length_counts = allocate_counts(
        min_samples, [LENGTH_SPECS[name]["share"] for name in length_names]
    )

    lengths_block: dict[str, dict] = {}
    for name, length_min in zip(length_names, length_counts):
        spec = LENGTH_SPECS[name]
        low_ratio, high_ratio = spec["clean_ratio_range"]
        clean_min = max(1, round(length_min * low_ratio)) if length_min >= 10 else 0
        clean_max = max(clean_min, math.ceil(length_min * high_ratio))

        comp_names = list(spec["complexity"].keys())
        comp_counts = allocate_counts(
            length_min, [spec["complexity"][c]["share"] for c in comp_names]
        )
        complexity_block = {}
        for comp_name, comp_min in zip(comp_names, comp_counts):
            comp_spec = spec["complexity"][comp_name]
            complexity_block[comp_name] = {
                "sample_range": make_range(comp_min, max_slack),
                "noise_types_range": list(comp_spec["noise_types_range"]),
                "total_errors_range": list(comp_spec["total_errors_range"]),
                "per_noise_range": list(comp_spec["per_noise_range"]),
            }

        lengths_block[name] = {
            "sample_range": make_range(length_min, max_slack),
            "sentence_range": list(spec["sentence_range"]),
            "clean_range": [clean_min, clean_max],
            "noise_types_range": list(spec["noise_types_range"]),
            "total_errors_range": list(spec["total_errors_range"]),
            "per_noise_range": list(spec["per_noise_range"]),
            "complexity": complexity_block,
        }
    return lengths_block


def build_score_ranges(min_samples: int, max_slack: float) -> dict[str, list[int]]:
    """Allocate per-score floor and ceiling counts across {1, 3, 5, 7, 9}."""
    keys = list(SCORE_SHARES.keys())
    counts = allocate_counts(min_samples, [SCORE_SHARES[k] for k in keys])
    return {
        key: make_range(count, max_slack, min_upper_pad=1 if count > 0 else 0)
        for key, count in zip(keys, counts)
    }


def build_failure_modes(
    min_samples: int,
    failure_share: float,
    max_slack: float,
    failure_weights: dict[str, float],
) -> dict[str, list[int]]:
    """Allocate compact [min, max] ranges across all failure categories."""
    return allocate_domain_failure_chunks(
        domain_min=min_samples,
        part_mins=[min_samples],
        failure_share=failure_share,
        max_slack=max_slack,
        failure_weights=failure_weights,
    )[0]


def allocate_domain_failure_chunks(
    domain_min: int,
    part_mins: list[int],
    failure_share: float,
    max_slack: float,
    failure_weights: dict[str, float],
) -> list[dict[str, list[int]]]:
    """Allocate weighted failure modes at domain scale, then deal across batch chunks."""
    keys = list(failure_weights.keys())
    num_parts = len(part_mins)
    if num_parts == 0:
        return []
    if domain_min <= 0 or failure_share <= 0.0:
        return [{k: [0, 0] for k in keys} for _ in part_mins]

    domain_failure_total = min(domain_min, max(1, round(domain_min * failure_share)))
    domain_mode_counts = allocate_counts(
        domain_failure_total, [failure_weights[k] for k in keys]
    )
    chunk_targets = allocate_counts(
        domain_failure_total, [float(p) for p in part_mins]
    )

    chunk_counts = [[0] * len(keys) for _ in range(num_parts)]
    remaining = list(chunk_targets)

    for mode_idx, mode_total in enumerate(domain_mode_counts):
        for _ in range(mode_total):
            best_chunk = max(
                range(num_parts),
                key=lambda c: (
                    remaining[c],
                    -chunk_counts[c][mode_idx],
                    -((c - mode_idx) % num_parts),
                ),
            )
            chunk_counts[best_chunk][mode_idx] += 1
            remaining[best_chunk] -= 1

    return [
        {
            key: make_range(
                chunk_counts[c][m],
                max_slack,
                min_upper_pad=1 if chunk_counts[c][m] > 0 else 0,
            )
            for m, key in enumerate(keys)
        }
        for c in range(num_parts)
    ]


def rotate_subdomains_for_chunks(
    subdomains: list[str], num_chunks: int, window_size: int
) -> list[list[str]]:
    """Slice rotated subdomain windows across chunks so every scenario leads evenly."""
    n = len(subdomains)
    if num_chunks <= 1 or window_size <= 0 or window_size >= n:
        return [list(subdomains) for _ in range(max(1, num_chunks))]

    # Choose a step coprime to n so successive chunks cover all starting offsets.
    step = next(
        (cand for cand in range(window_size, 0, -1) if math.gcd(cand, n) == 1),
        1,
    )
    return [
        [subdomains[(chunk_idx * step + offset) % n] for offset in range(window_size)]
        for chunk_idx in range(num_chunks)
    ]


def build_batch_object(
    batch_id: str,
    domain_name: str,
    group: str,
    subdomains: list[str],
    min_samples: int,
    noises: list[dict],
    failure_share: float,
    max_slack: float,
    failure_weights: dict[str, float],
    failure_modes: dict[str, list[int]] | None = None,
) -> dict:
    """Construct one self-contained two-pass batch JSON block."""
    if failure_modes is None:
        failure_modes = build_failure_modes(
            min_samples, failure_share, max_slack, failure_weights
        )
    return {
        "id": batch_id,
        "raw_asr": {
            "domain": domain_name,
            "group": group,
            "subdomains": subdomains,
            "sample_range": make_range(min_samples, max_slack),
            "lengths": build_lengths_block(min_samples, max_slack),
            "noises": build_domain_noises(noises, group),
        },
        "refined_text": {
            "score_ranges": build_score_ranges(min_samples, max_slack),
            "failure_modes": failure_modes,
        },
    }


def generate_taxonomy(
    domain_data: dict[str, dict[str, list[str]]],
    noises: list[dict],
    failures: list[dict],
    min_total_samples: int = 6000,
    tech_share: float = 0.70,
    failure_share: float = 0.45,
    max_slack: float = 1.20,
    max_batch_samples: int = 0,
    subdomains_per_batch: int = 4,
) -> list[dict]:
    """Build the ordered list of two-pass batch objects from all catalogs."""
    if not (0.0 < tech_share < 1.0):
        raise ValueError(f"tech_share must be between 0 and 1, got {tech_share}")
    if max_slack < 1.0:
        raise ValueError(f"max_slack must be >= 1.0, got {max_slack}")

    failure_weights = {item["id"]: float(item["weight"]) for item in failures}
    tech_total = round(min_total_samples * tech_share)
    everyday_total = min_total_samples - tech_total
    bucket_totals = {"technical": tech_total, "everyday": everyday_total}

    batches: list[dict] = []
    batch_counter = 1

    for group in ("technical", "everyday"):
        domains = domain_data[group]
        domain_names = list(domains.keys())
        # Weight each domain gently by subdomain count so richer domains get more samples
        subdomain_weights = [float(len(domains[name])) for name in domain_names]
        domain_mins = allocate_counts(bucket_totals[group], subdomain_weights)

        for domain_name, domain_min in zip(domain_names, domain_mins):
            slug = slugify(domain_name)
            subdomains = domains[domain_name]

            if max_batch_samples > 0 and domain_min > max_batch_samples:
                num_parts = math.ceil(domain_min / max_batch_samples)
                part_mins = allocate_counts(domain_min, [1.0] * num_parts)
                part_failures = allocate_domain_failure_chunks(
                    domain_min, part_mins, failure_share, max_slack, failure_weights
                )
                part_subdomains = rotate_subdomains_for_chunks(
                    subdomains, num_parts, subdomains_per_batch
                )
                for part_idx, (part_min, part_subs, part_fail) in enumerate(
                    zip(part_mins, part_subdomains, part_failures), start=1
                ):
                    batch_id = f"batch_{batch_counter:02d}_{slug}_p{part_idx:02d}"
                    batches.append(
                        build_batch_object(
                            batch_id=batch_id,
                            domain_name=domain_name,
                            group=group,
                            subdomains=part_subs,
                            min_samples=part_min,
                            noises=noises,
                            failure_share=failure_share,
                            max_slack=max_slack,
                            failure_weights=failure_weights,
                            failure_modes=part_fail,
                        )
                    )
                    batch_counter += 1
            else:
                batch_id = f"batch_{batch_counter:02d}_{slug}"
                batches.append(
                    build_batch_object(
                        batch_id=batch_id,
                        domain_name=domain_name,
                        group=group,
                        subdomains=subdomains,
                        min_samples=domain_min,
                        noises=noises,
                        failure_share=failure_share,
                        max_slack=max_slack,
                        failure_weights=failure_weights,
                    )
                )
                batch_counter += 1

    total_floor = sum(batch["raw_asr"]["sample_range"][0] for batch in batches)
    if total_floor < min_total_samples:
        raise RuntimeError(
            f"Allocated floor {total_floor} is below min_total_samples {min_total_samples}"
        )

    return batches


def main() -> int:
    shared_dir = Path(__file__).resolve().parents[3] / "shared"
    data_taxonomy_dir = Path(__file__).resolve().parents[2] / "data" / "taxonomy"
    parser = argparse.ArgumentParser(
        description="Combine domain and catalog files into per-batch taxonomy.json."
    )
    parser.add_argument(
        "--domain-path", type=Path, default=shared_dir / "domain" / "domain.json"
    )
    parser.add_argument(
        "--raw-noise-path",
        type=Path,
        default=data_taxonomy_dir / "raw_asr_noise.json",
    )
    parser.add_argument(
        "--failure-path",
        type=Path,
        default=shared_dir / "refined_text_failure.json",
    )
    parser.add_argument(
        "--output", type=Path, default=data_taxonomy_dir / "taxonomy.json"
    )
    parser.add_argument("--min-total-samples", type=int, default=6000)
    parser.add_argument("--tech-share", type=float, default=0.70)
    parser.add_argument("--failure-share", type=float, default=0.45)
    parser.add_argument("--max-slack", type=float, default=1.20)
    parser.add_argument(
        "--max-batch-samples",
        type=int,
        default=0,
        help="0 = one batch object per domain; >0 splits domains into chunks of at most N min samples.",
    )
    parser.add_argument(
        "--subdomains-per-batch",
        type=int,
        default=4,
        help="Rotated scenarios per chunked batch (0 keeps full domain list).",
    )
    args = parser.parse_args()

    domain_data, noises, failures = load_and_validate_inputs(
        args.domain_path, args.raw_noise_path, args.failure_path
    )
    batches = generate_taxonomy(
        domain_data=domain_data,
        noises=noises,
        failures=failures,
        min_total_samples=args.min_total_samples,
        tech_share=args.tech_share,
        failure_share=args.failure_share,
        max_slack=args.max_slack,
        max_batch_samples=args.max_batch_samples,
        subdomains_per_batch=args.subdomains_per_batch,
    )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(batches, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    floor_sum = sum(b["raw_asr"]["sample_range"][0] for b in batches)
    ceil_sum = sum(b["raw_asr"]["sample_range"][1] for b in batches)
    print(
        f"Saved {len(batches)} batches to {args.output} "
        f"(total sample_range=[{floor_sum}, {ceil_sum}])"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
