#!/usr/bin/env python3
"""Build outputs/plan.json directly from sft_data_generation/taxonomy/taxonomy.json."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parents[1]
DEFAULT_TAXONOMY_FILE = PROJECT_DIR / "taxonomy" / "taxonomy.json"
DEFAULT_PLAN_FILE = SCRIPT_DIR / "outputs" / "plan.json"

ONE_TIME_NOISE_IDS = {
    "vad_clipping_and_loops",
    "phantom_broadcast_outros",
    "unrecoverable_cutoffs",
    "spoken_formatting_triggers",
    "prompt_injection_traps",
}

# Agreed high-signal caps: (max_noise_types, max_total_noises) per size tier.
NOISE_CAPS: dict[str, tuple[int, int]] = {
    "short": (3, 4),
    "medium": (4, 12),
    "large": (5, 20),
}


def cap_row_noises(noises: list[dict[str, Any]], size: str) -> list[dict[str, Any]]:
    """Trim noise types and counts to NOISE_CAPS[size] while keeping higher-weight noises."""
    if not noises or size not in NOISE_CAPS:
        return noises

    max_types, max_total = NOISE_CAPS[size]
    # Keep higher-weight/higher-count noises first when trimming type count.
    trimmed = [dict(item) for item in noises]
    if len(trimmed) > max_types:
        trimmed.sort(key=lambda x: (x.get("count", 1), x.get("weight", 0.0)), reverse=True)
        trimmed = trimmed[:max_types]

    # Enforce 1-time cap on whole-text/rare noises.
    for item in trimmed:
        if item.get("id") in ONE_TIME_NOISE_IDS:
            item["count"] = 1
        else:
            item["count"] = max(1, int(item.get("count", 1)))

    current_total = sum(item["count"] for item in trimmed)
    if current_total <= max_total:
        return trimmed

    # Reduce counts on repeatable noises proportionally down to max_total.
    while current_total > max_total:
        candidates = [
            item for item in trimmed
            if item.get("id") not in ONE_TIME_NOISE_IDS and item["count"] > 1
        ]
        if not candidates:
            break
        candidates.sort(key=lambda x: (x["count"], -x.get("weight", 0.0)), reverse=True)
        candidates[0]["count"] -= 1
        current_total -= 1

    # If still above max_total because every remaining noise has count == 1, drop lowest-weight entries.
    if current_total > max_total:
        trimmed.sort(key=lambda x: x.get("weight", 0.0), reverse=True)
        trimmed = trimmed[:max_total]

    return trimmed


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build outputs/plan.json from sft_data_generation/taxonomy/taxonomy.json."
    )
    parser.add_argument(
        "--taxonomy-file",
        type=Path,
        default=DEFAULT_TAXONOMY_FILE,
        help="Path to sft_data_generation/taxonomy/taxonomy.json.",
    )
    parser.add_argument(
        "--start-index",
        type=int,
        default=0,
        help="0-based starting index in taxonomy.json (preserves exact sample_XXXXX IDs).",
    )
    parser.add_argument(
        "--total",
        type=int,
        default=None,
        help="Number of rows to include from start-index (default: all remaining rows).",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=10,
        help="Number of rows per batch.",
    )
    parser.add_argument(
        "--no-cap-noises",
        action="store_true",
        help="Keep raw taxonomy.json noise counts without applying short(2-4)/medium(6-12)/large(12-20) caps.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_PLAN_FILE,
        help="Output path for plan.json.",
    )
    args = parser.parse_args()

    if not args.taxonomy_file.exists():
        print(f"ERROR: Taxonomy file not found: {args.taxonomy_file}")
        return 1
    if args.start_index < 0:
        print("ERROR: --start-index must be >= 0.")
        return 1
    if args.batch_size < 1:
        print("ERROR: --batch-size must be >= 1.")
        return 1

    raw_samples: list[dict[str, Any]] = json.loads(
        args.taxonomy_file.read_text(encoding="utf-8")
    )
    end_index = (
        len(raw_samples)
        if args.total is None
        else min(len(raw_samples), args.start_index + args.total)
    )
    if args.start_index >= len(raw_samples) or end_index <= args.start_index:
        print(
            f"ERROR: Slice [{args.start_index}:{end_index}] is empty (taxonomy has {len(raw_samples)} rows)."
        )
        return 1

    plan_rows: list[dict[str, Any]] = []
    for offset, orig_idx in enumerate(range(args.start_index, end_index)):
        src = raw_samples[orig_idx]
        sample_id = src.get("sample_id") or f"sample_{orig_idx:05d}"
        size = src["size"]
        src_noises = src.get("noises", [])
        if args.no_cap_noises:
            noises = [dict(item) for item in src_noises]
        else:
            noises = cap_row_noises(src_noises, size)

        total_noise_count = sum(int(item.get("count", 0)) for item in noises)
        is_clean = total_noise_count == 0
        batch_id = (offset // args.batch_size) + 1

        plan_rows.append(
            {
                "sample_id": sample_id,
                "batch_id": batch_id,
                "category": src["category"],
                "domain": src["domain"],
                "scenario": src["scenario"],
                "size": size,
                "sentence_count": int(src["sentence_count"]),
                "is_clean": is_clean,
                "total_noise_count": total_noise_count,
                "noises": noises,
            }
        )

    total_batches = math.ceil(len(plan_rows) / args.batch_size)
    tech_count = sum(1 for r in plan_rows if r["category"] == "technical")
    everyday_count = sum(1 for r in plan_rows if r["category"] == "everyday")
    clean_count = sum(1 for r in plan_rows if r["is_clean"])

    plan = {
        "source_taxonomy": str(args.taxonomy_file),
        "start_index": args.start_index,
        "total_rows": len(plan_rows),
        "batch_size": args.batch_size,
        "total_batches": total_batches,
        "tech_rows": tech_count,
        "everyday_rows": everyday_count,
        "clean_rows": clean_count,
        "noise_caps_applied": not args.no_cap_noises,
        "rows": plan_rows,
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    cap_label = "caps=ON (short<=4, medium<=12, large<=20)" if not args.no_cap_noises else "caps=OFF (raw taxonomy)"
    print(
        f"PLAN BUILT: {len(plan_rows)} rows in {total_batches} batches "
        f"({tech_count} technical, {everyday_count} everyday, {clean_count} clean, {cap_label}) -> {args.output}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
