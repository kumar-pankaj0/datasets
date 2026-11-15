"""
Acoustic Generation Pipeline - Round 4.
Milestone 2: Read remaining failed samples from data/left_samples.json,
chunk into batches of 10, invoke repair_raw_asr with mechanism rotation,
and write individual batch outputs and aggregated outputs.
"""

import glob
import json
import os
import shutil
import sys
import time
from collections import Counter
import multiprocessing

sys.path.insert(0, 'code')
from retry_acoustic_curator import repair_raw_asr

def load_left_samples(left_path="data/left_samples.json", sft_path="data/sft_train.json"):
    with open(left_path, "r", encoding="utf-8") as f:
        left_samples = json.load(f)

    # If items already contain master index, verify and use directly
    if len(left_samples) > 0 and "index" in left_samples[0]:
        indexed_samples = []
        for item in left_samples:
            indexed_samples.append({
                "index": int(item["index"]),
                "refined_text": item["refined_text"]
            })
        print(f"Loaded {len(indexed_samples)} samples directly with master indices from {left_path}.")
        return indexed_samples

    # Fallback to sequential two-pointer scan
    with open(sft_path, "r", encoding="utf-8") as f:
        sft_train = json.load(f)

    sft_idx = 0
    indexed_samples = []
    for left_idx, left_item in enumerate(left_samples):
        target_ref = left_item["refined_text"]
        while sft_idx < len(sft_train) and sft_train[sft_idx]["refined_text"] != target_ref:
            sft_idx += 1
        if sft_idx >= len(sft_train):
            raise ValueError(f"Could not find matching refined_text for left_sample at index {left_idx}")
        indexed_samples.append({
            "index": sft_idx,
            "refined_text": target_ref
        })
        sft_idx += 1

    print(f"Mapped {len(indexed_samples)} samples from {left_path} to master indices in {sft_path}.")
    return indexed_samples

def _batch_worker(args):
    b_idx, batch = args
    b_rule_counts = Counter()
    b_mech_counts = Counter()
    repaired_batch = []
    for item in batch:
        idx = item["index"]
        ref_text = item["refined_text"]
        noisy_asr = repair_raw_asr(ref_text, b_idx, b_rule_counts, b_mech_counts)
        repaired_batch.append({"index": idx, "raw_asr": noisy_asr})
    return b_idx, repaired_batch

def generate_batches():
    indexed_samples = load_left_samples()
    total_samples = len(indexed_samples)

    chunk_size = 10
    raw_batches = [indexed_samples[i:i + chunk_size] for i in range(0, total_samples, chunk_size)]
    batch_args = [(b_idx, b) for b_idx, b in enumerate(raw_batches)]
    total_batches = len(batch_args)
    print(f"Chunked {total_samples} samples into {total_batches} batches of 10.")

    round_dir = "scratch/retry_batches/round_4"
    os.makedirs(round_dir, exist_ok=True)
    os.makedirs("scratch", exist_ok=True)
    shutil.copy("data/left_samples.json", f"{round_dir}/input_left_samples.json")

    # Clean old batch files in scratch/ to avoid stale batches from previous rounds
    old_scratch_batches = glob.glob("scratch/batch_*_output.json")
    for f in old_scratch_batches:
        try:
            os.remove(f)
        except OSError:
            pass

    try:
        multiprocessing.set_start_method("fork")
    except RuntimeError:
        pass

    num_workers = min(6, os.cpu_count() or 4)
    print(f"Launching Round 4 batch generation with {num_workers} parallel workers...")

    t0 = time.time()
    all_repaired_samples = [None] * total_samples
    completed_batches = 0

    with multiprocessing.Pool(processes=num_workers) as pool:
        for b_idx, repaired_batch in pool.imap_unordered(_batch_worker, batch_args, chunksize=4):
            # Save batch files to round_3 and scratch
            b_path_round = f"{round_dir}/batch_{b_idx}_output.json"
            b_path_scratch = f"scratch/batch_{b_idx}_output.json"

            with open(b_path_round, "w", encoding="utf-8") as f:
                json.dump(repaired_batch, f, indent=2, ensure_ascii=False)
            with open(b_path_scratch, "w", encoding="utf-8") as f:
                json.dump(repaired_batch, f, indent=2, ensure_ascii=False)

            start_sample_idx = b_idx * chunk_size
            for offset, sample in enumerate(repaired_batch):
                all_repaired_samples[start_sample_idx + offset] = sample

            completed_batches += 1
            if completed_batches % 100 == 0 or completed_batches == total_batches:
                elapsed = time.time() - t0
                pct = completed_batches / total_batches * 100
                print(f"Progress: {completed_batches}/{total_batches} batches ({pct:.1f}%) in {elapsed:.1f}s")

    assert None not in all_repaired_samples, "Incomplete generation: found None in output samples"
    assert len(all_repaired_samples) == total_samples, f"Sample count mismatch: {len(all_repaired_samples)} vs {total_samples}"

    # Save aggregated output files
    agg_round_path = f"{round_dir}/all_repaired.json"
    agg_scratch_path = "scratch/all_repaired.json"

    with open(agg_round_path, "w", encoding="utf-8") as f:
        json.dump(all_repaired_samples, f, indent=2, ensure_ascii=False)
    with open(agg_scratch_path, "w", encoding="utf-8") as f:
        json.dump(all_repaired_samples, f, indent=2, ensure_ascii=False)

    total_time = time.time() - t0
    print(f"\nSuccessfully generated {total_batches} batch files and {len(all_repaired_samples)} samples in {total_time:.1f}s.")
    print(f"Saved aggregated output to {agg_round_path} and {agg_scratch_path}.")

run_retry_loop = generate_batches

if __name__ == "__main__":
    generate_batches()
