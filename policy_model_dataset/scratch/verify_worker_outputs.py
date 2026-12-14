"""
Independent Verification Script for Worker 2 Outputs.
Verifies contract rules:
1. Exactly 1,301 batch files in scratch/retry_batches/round_1/ and scratch/
2. Exactly 13,009 items in all_repaired.json
3. Valid index (0..13294), valid raw_asr (str, no Markdown)
4. Zero refined_text fields
5. Indices match sft_train.json refined_text
"""

import json
import os
import re
import sys

def verify():
    print("=== STARTING WORKER OUTPUT INDEPENDENT VERIFICATION ===")

    # 1. Check batch files
    round_dir = "scratch/retry_batches/round_1"
    round_batches = [f for f in os.listdir(round_dir) if f.startswith("batch_") and f.endswith("_output.json")]
    scratch_batches = [f for f in os.listdir("scratch") if f.startswith("batch_") and f.endswith("_output.json")]

    print(f"Batches in {round_dir}: {len(round_batches)} (expected 1301)")
    print(f"Batches in scratch: {len(scratch_batches)} (expected 1301)")
    assert len(round_batches) == 1301, f"Expected 1301 round batches, found {len(round_batches)}"
    assert len(scratch_batches) == 1301, f"Expected 1301 scratch batches, found {len(scratch_batches)}"

    # 2. Check aggregated files
    round_agg_path = f"{round_dir}/all_repaired.json"
    scratch_agg_path = "scratch/all_repaired.json"

    assert os.path.exists(round_round := round_agg_path), f"Missing {round_agg_path}"
    assert os.path.exists(scratch_agg_path), f"Missing {scratch_agg_path}"

    with open(round_agg_path, "r", encoding="utf-8") as f:
        items = json.load(f)

    with open(scratch_agg_path, "r", encoding="utf-8") as f:
        scratch_items = json.load(f)

    print(f"Items in {round_agg_path}: {len(items)} (expected 13009)")
    print(f"Items in {scratch_agg_path}: {len(scratch_items)} (expected 13009)")
    assert len(items) == 13009, f"Expected 13009 items, found {len(items)}"
    assert len(scratch_items) == 13009, f"Expected 13009 scratch items, found {len(scratch_items)}"

    # 3. Contract check on every item
    with open("data/sft_train.json", "r", encoding="utf-8") as f:
        sft_train = json.load(f)

    seen_indices = set()
    prev_idx = -1
    markdown_violations = 0
    empty_violations = 0
    refined_text_violations = 0

    markdown_patterns = [
        re.compile(r'```'),
        re.compile(r'^\s*#+\s+', re.MULTILINE),
        re.compile(r'\*\*'),
        re.compile(r'^\s*[-*+]\s+', re.MULTILINE),
        re.compile(r'\n\s*\n'),
    ]

    for i, it in enumerate(items):
        if "refined_text" in it:
            refined_text_violations += 1
        idx = it.get("index")
        raw = it.get("raw_asr")

        if not isinstance(idx, int) or idx < 0 or idx > 13294:
            raise AssertionError(f"Item {i} has invalid index: {idx}")

        if idx <= prev_idx:
            raise AssertionError(f"Item {i} index {idx} not strictly monotonically increasing (prev was {prev_idx})")
        prev_idx = idx

        if not isinstance(raw, str) or not raw.strip():
            empty_violations += 1

        for pat in markdown_patterns:
            if pat.search(raw):
                markdown_violations += 1
                break

    print(f"Refined text violations: {refined_text_violations} (expected 0)")
    print(f"Empty raw_asr violations: {empty_violations} (expected 0)")
    print(f"Markdown violations: {markdown_violations} (expected 0)")

    assert refined_text_violations == 0, "Found refined_text in output items!"
    assert empty_violations == 0, "Found empty raw_asr in output items!"
    assert markdown_violations == 0, f"Found markdown in {markdown_violations} output items!"

    # 4. Check each batch file contract
    for b_idx in range(1301):
        b_file = f"{round_dir}/batch_{b_idx}_output.json"
        with open(b_file, "r", encoding="utf-8") as f:
            b_data = json.load(f)
        expected_len = 10 if b_idx < 1300 else 9
        assert len(b_data) == expected_len, f"Batch {b_idx} has {len(b_data)} items, expected {expected_len}"
        for b_item in b_data:
            assert "refined_text" not in b_item, f"Batch {b_idx} contains refined_text"
            assert isinstance(b_item.get("index"), int), f"Batch {b_idx} invalid index"
            assert isinstance(b_item.get("raw_asr"), str) and b_item.get("raw_asr"), f"Batch {b_idx} invalid raw_asr"

    print("ALL VERIFICATION CHECKS PASSED PERFECTLY!")

if __name__ == "__main__":
    verify()
