#!/usr/bin/env python3
"""Pull the next unfinished batch for Phase 1 (raw_asr) or Phase 2 (refined_text)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_PLAN_FILE = SCRIPT_DIR / "outputs" / "plan.json"
PHASE1_DIR = SCRIPT_DIR / "outputs" / "phase1"
PHASE2_DIR = SCRIPT_DIR / "outputs" / "phase2"
LOCKS_DIR = SCRIPT_DIR / "outputs" / "locks"


def batch_filename(batch_id: int) -> str:
    return f"batch_{batch_id:04d}.json"


def try_claim(phase: int, batch_id: int) -> bool:
    LOCKS_DIR.mkdir(parents=True, exist_ok=True)
    lock_path = LOCKS_DIR / f"phase{phase}_{batch_id:04d}.lock"
    try:
        fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
        return True
    except FileExistsError:
        return False


def format_phase1_batch(batch_id: int, rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "phase": 1,
        "batch_id": batch_id,
        "output_file": f"outputs/phase1/{batch_filename(batch_id)}",
        "samples": [
            {
                "sample_id": r["sample_id"],
                "size": r["size"],
                "sentence_count": r["sentence_count"],
                "category": r["category"],
                "domain": r["domain"],
                "scenario": r["scenario"],
                "total_noise_count": r["total_noise_count"],
                "noises": r["noises"],
            }
            for r in rows
        ],
    }


def format_phase2_batch(batch_id: int, phase1_file: Path) -> dict[str, Any]:
    p1_rows = json.loads(phase1_file.read_text(encoding="utf-8"))
    samples = []
    for r in p1_rows:
        raw_asr = " ".join(s.strip() for s in r["sentences"])
        samples.append({"sample_id": r["sample_id"], "raw_asr": raw_asr})
    return {
        "phase": 2,
        "batch_id": batch_id,
        "output_file": f"outputs/phase2/{batch_filename(batch_id)}",
        "samples": samples,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch the next unfinished SFT CLI batch.")
    parser.add_argument("--phase", type=int, choices=[1, 2], required=True)
    parser.add_argument("--plan-file", type=Path, default=DEFAULT_PLAN_FILE)
    parser.add_argument("--start", type=int, default=1, help="First batch ID to consider (inclusive).")
    parser.add_argument("--end", type=int, default=None, help="Last batch ID to consider (inclusive).")
    parser.add_argument("--claim", action="store_true", help="Use lockfiles so parallel agents never claim the same batch.")
    args = parser.parse_args()

    if not args.plan_file.exists():
        print(f"ERROR: Plan file not found: {args.plan_file}. Run build_plan.py first.")
        return 1

    plan = json.loads(args.plan_file.read_text(encoding="utf-8"))
    total_batches = plan["total_batches"]
    end_batch = args.end if args.end is not None else total_batches

    by_batch: dict[int, list[dict[str, Any]]] = {}
    for row in plan["rows"]:
        by_batch.setdefault(row["batch_id"], []).append(row)

    PHASE1_DIR.mkdir(parents=True, exist_ok=True)
    PHASE2_DIR.mkdir(parents=True, exist_ok=True)

    for bid in range(args.start, min(end_batch, total_batches) + 1):
        p1_file = PHASE1_DIR / batch_filename(bid)
        p2_file = PHASE2_DIR / batch_filename(bid)

        if args.phase == 1:
            if p1_file.exists():
                continue
            if args.claim and not try_claim(1, bid):
                continue
            payload = format_phase1_batch(bid, by_batch[bid])
            print(json.dumps(payload, indent=2, ensure_ascii=False))
            return 0
        else:
            if not p1_file.exists() or p2_file.exists():
                continue
            if args.claim and not try_claim(2, bid):
                continue
            payload = format_phase2_batch(bid, p1_file)
            print(json.dumps(payload, indent=2, ensure_ascii=False))
            return 0

    print(f"DONE: No remaining Phase {args.phase} batches in range {args.start}..{end_batch}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
