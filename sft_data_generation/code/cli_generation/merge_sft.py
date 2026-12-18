#!/usr/bin/env python3
"""Validate all completed Phase 1 + Phase 2 batches and merge into generated_sft_dataset.json."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from validate import (
    DEFAULT_PLAN_FILE,
    PHASE1_DIR,
    PHASE2_DIR,
    load_plan_index,
    validate_phase1_file,
    validate_phase2_file,
)

SCRIPT_DIR = Path(__file__).resolve().parent
DATA_DIR = SCRIPT_DIR.parents[1] / "data"
DEFAULT_OUTPUT_FILE = DATA_DIR / "generated_sft_dataset.json"
DEFAULT_RAW_JSONL = DATA_DIR / "generated_raw_asr.jsonl"
DEFAULT_REFINED_JSONL = DATA_DIR / "generated_refined_text.jsonl"


def main() -> int:
    parser = argparse.ArgumentParser(description="Merge validated Phase 1 + Phase 2 SFT batches.")
    parser.add_argument("--plan-file", type=Path, default=DEFAULT_PLAN_FILE)
    parser.add_argument("--phase1-dir", type=Path, default=PHASE1_DIR)
    parser.add_argument("--phase2-dir", type=Path, default=PHASE2_DIR)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_FILE)
    parser.add_argument(
        "--write-jsonl",
        action="store_true",
        help="Also emit generated_raw_asr.jsonl and generated_refined_text.jsonl matching data_genertion_pipeline.py.",
    )
    args = parser.parse_args()

    plan, by_batch = load_plan_index(args.plan_file)
    all_errors: list[str] = []
    seen_raw: dict[str, str] = {}
    merged: list[dict[str, str]] = []
    raw_records: list[dict[str, Any]] = []
    refined_records: list[dict[str, Any]] = []

    for bid in range(1, plan["total_batches"] + 1):
        fname = f"batch_{bid:04d}.json"
        p1_file = args.phase1_dir / fname
        p2_file = args.phase2_dir / fname

        if not p1_file.exists():
            all_errors.append(f"Missing Phase 1 file: {fname}")
            continue
        if not p2_file.exists():
            all_errors.append(f"Missing Phase 2 file: {fname}")
            continue

        e1, acc = validate_phase1_file(p1_file, by_batch, seen_raw)
        e2 = validate_phase2_file(p2_file, by_batch, args.phase1_dir)
        all_errors.extend(e1)
        all_errors.extend(e2)
        if e1 or e2:
            continue

        for sid, norm in acc:
            seen_raw[norm] = f"{fname}:{sid}"

        p1_rows = {
            r["sample_id"]: " ".join(s.strip() for s in r["sentences"])
            for r in json.loads(p1_file.read_text(encoding="utf-8"))
        }
        p2_rows = {
            r["sample_id"]: r["refined_text"].strip()
            for r in json.loads(p2_file.read_text(encoding="utf-8"))
        }

        for spec in by_batch[bid]:
            sid = spec["sample_id"]
            raw_text = p1_rows[sid]
            refined_text = p2_rows[sid]
            merged.append({"raw_asr": raw_text, "refined_text": refined_text})
            raw_records.append(
                {
                    "sample_id": sid,
                    "size": spec["size"],
                    "sentence_count": spec["sentence_count"],
                    "category": spec["category"],
                    "domain": spec["domain"],
                    "scenario": spec["scenario"],
                    "raw_asr": raw_text,
                }
            )
            refined_records.append(
                {
                    "sample_id": sid,
                    "raw_asr": raw_text,
                    "refined_text": refined_text,
                }
            )

    if all_errors:
        print(f"MERGE FAILED ({len(all_errors)} errors):")
        for e in all_errors[:30]:
            print(f"  - {e}")
        return 1

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"MERGE PASS: wrote {len(merged)} unique (raw_asr, refined_text) rows to {args.output}")

    if args.write_jsonl:
        DEFAULT_RAW_JSONL.parent.mkdir(parents=True, exist_ok=True)
        DEFAULT_RAW_JSONL.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in raw_records) + "\n",
            encoding="utf-8",
        )
        DEFAULT_REFINED_JSONL.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in refined_records) + "\n",
            encoding="utf-8",
        )
        print(f"JSONL PASS: wrote {DEFAULT_RAW_JSONL.name} and {DEFAULT_REFINED_JSONL.name}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
