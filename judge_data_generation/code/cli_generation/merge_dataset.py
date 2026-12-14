#!/usr/bin/env python3
"""Merge validated Pass 1 + Pass 2 batch files with plan.json into judge_dataset.json."""

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PLAN_PATH = ROOT / "plan.json"
RAW_DIR = ROOT / "outputs" / "raw"
REFINED_DIR = ROOT / "outputs" / "refined"
OUT_PATH = ROOT / "outputs" / "judge_dataset.json"
METRICS = ["faithfulness", "noise_removed", "errors_fixed", "formatting"]


def load_jsonl_map(folder: Path) -> dict[str, dict]:
    merged: dict[str, dict] = {}
    for p in sorted(folder.glob("batch_*.jsonl")):
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            merged[obj["row_id"]] = obj
    return merged


def print_audit(dataset: list[dict]) -> None:
    n = len(dataset)
    if n == 0:
        print("No completed rows to audit yet.")
        return

    scores = {m: [row["output"][m] for row in dataset] for m in METRICS}
    means = {m: sum(scores[m]) / n for m in METRICS}
    variances = {m: sum((x - means[m]) ** 2 for x in scores[m]) / n for m in METRICS}

    print(f"\n=== DATASET AUDIT ({n} rows) ===")
    print(f"{'Metric':<15} | {'Mean':<8} | {'Variance':<10} | {'Entropy (bits)'}")
    print("-" * 55)
    for m in METRICS:
        counts = [scores[m].count(s) / n for s in (1, 3, 5, 7, 9)]
        ent = -sum(p * math.log2(p) for p in counts if p > 0)
        print(f"{m:<15} | {means[m]:<8.3f} | {variances[m]:<10.4f} | {ent:.4f}")

    print("\n=== PEARSON CORRELATION ===")
    print(" " * 15 + "".join(f"{m[:5]:>8}" for m in METRICS))
    for m1 in METRICS:
        line = f"{m1:<15}"
        for m2 in METRICS:
            if variances[m1] == 0 or variances[m2] == 0:
                r = 0.0
            else:
                cov = (
                    sum(
                        (scores[m1][i] - means[m1]) * (scores[m2][i] - means[m2])
                        for i in range(n)
                    )
                    / n
                )
                r = cov / math.sqrt(variances[m1] * variances[m2])
            line += f"{r:>8.3f}"
        print(line)


def main() -> None:
    plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
    raw_map = load_jsonl_map(RAW_DIR)
    refined_map = load_jsonl_map(REFINED_DIR)

    dataset = []
    seen_pairs: set[tuple[str, str]] = set()
    duplicates = 0
    missing = 0

    for batch in plan["batches"]:
        for row in batch["rows"]:
            rid = row["row_id"]
            if rid not in raw_map or rid not in refined_map:
                missing += 1
                continue
            raw_obj = raw_map[rid]
            raw_asr = (
                raw_obj["raw_asr"].strip()
                if "raw_asr" in raw_obj
                else " ".join(s.strip() for s in raw_obj["sentences"] if s.strip())
            )
            refined_text = refined_map[rid]["refined_text"].strip()
            pair = (raw_asr, refined_text)
            if pair in seen_pairs:
                duplicates += 1
                continue
            seen_pairs.add(pair)
            dataset.append(
                {
                    "input": {
                        "raw_asr": raw_asr,
                        "refined_text": refined_text,
                    },
                    "output": {m: int(row["scores"][m]) for m in METRICS},
                }
            )

    OUT_PATH.write_text(
        json.dumps(dataset, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"Saved {len(dataset)} rows to {OUT_PATH.relative_to(ROOT)}")
    print(f"Missing rows: {missing} | Exact duplicates skipped: {duplicates}")
    print_audit(dataset)


if __name__ == "__main__":
    main()
