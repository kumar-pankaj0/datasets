"""
Verification script for Round 3 generation outputs.
Audits:
- Schema and completeness (6,273 items, exactly {'index', 'raw_asr'})
- Pristine sentence rate (target 0)
- Under-noised sentence rate (target 0)
- Similarity and WER distribution
- Dictionary validity
"""

import difflib
import json
import os
import re
import sys

def word_error_rate(ref: str, hyp: str) -> float:
    ref_words = ref.lower().split()
    hyp_words = hyp.lower().split()
    n = len(ref_words)
    if n == 0:
        return 0.0 if len(hyp_words) == 0 else 1.0
    m = len(hyp_words)
    prev = list(range(m + 1))
    curr = [0] * (m + 1)
    for i in range(1, n + 1):
        curr[0] = i
        r_w = ref_words[i - 1]
        for j in range(1, m + 1):
            cost = 0 if r_w == hyp_words[j - 1] else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev, curr = curr, prev
    return prev[m] / n

def char_similarity(ref: str, hyp: str) -> float:
    return difflib.SequenceMatcher(None, ref.lower(), hyp.lower(), autojunk=False).ratio()

def split_sentences(text: str):
    raw_sents = re.split(r'[.!?]+', text)
    sents = []
    for s in raw_sents:
        w = s.strip().split()
        if len(w) >= 4:
            sents.append(" ".join(w))
    return sents

def sentence_mod_ratio(sent: str, raw_asr: str) -> float:
    s_words = [w.strip(".,!?;:\"'()[]{}") for w in sent.lower().split()]
    s_words = [w for w in s_words if w]
    raw_words = [w.strip(".,!?;:\"'()[]{}") for w in raw_asr.lower().split()]
    raw_words = [w for w in raw_words if w]
    if not s_words:
        return 0.0
    sm = difflib.SequenceMatcher(None, s_words, raw_words, autojunk=False)
    matches = sum(match.size for match in sm.get_matching_blocks())
    mod_ratio = (len(s_words) - matches) / len(s_words)
    return mod_ratio

def verify_outputs():
    agg_scratch = "scratch/all_repaired.json"
    agg_round3 = "scratch/retry_batches/round_3/all_repaired.json"
    left_path = "data/left_samples.json"

    print("=== Round 3 Output Verification ===")
    if not os.path.exists(agg_scratch):
        print(f"ERROR: {agg_scratch} does not exist.")
        return False
    if not os.path.exists(agg_round3):
        print(f"ERROR: {agg_round3} does not exist.")
        return False

    with open(agg_scratch, "r", encoding="utf-8") as f:
        repaired_samples = json.load(f)
    with open(left_path, "r", encoding="utf-8") as f:
        left_samples = json.load(f)

    print(f"Loaded {len(repaired_samples)} repaired samples.")
    print(f"Loaded {len(left_samples)} left_samples.")

    if len(repaired_samples) != 6273:
        print(f"ERROR: Expected 6273 samples, got {len(repaired_samples)}")
        return False

    # Check schema
    invalid_schema = 0
    refined_in_output = 0
    for idx, item in enumerate(repaired_samples):
        if not isinstance(item, dict):
            invalid_schema += 1
            continue
        if "index" not in item or "raw_asr" not in item:
            invalid_schema += 1
        if "refined_text" in item:
            refined_in_output += 1

    print(f"Schema check: invalid_schema={invalid_schema}, refined_text_leaks={refined_in_output}")
    if invalid_schema > 0 or refined_in_output > 0:
        return False

    # Check batch files
    scratch_batches = [f"scratch/batch_{i}_output.json" for i in range(628)]
    round3_batches = [f"scratch/retry_batches/round_3/batch_{i}_output.json" for i in range(628)]
    missing_scratch = sum(1 for p in scratch_batches if not os.path.exists(p))
    missing_round3 = sum(1 for p in round3_batches if not os.path.exists(p))
    print(f"Batch files check: missing_scratch={missing_scratch}, missing_round3={missing_round3}")

    # Audit sample metrics
    pristine_sentences = 0
    under_noised_sentences = 0
    total_evaluated_sentences = 0
    total_sentences_ge_8 = 0

    high_sim_count = 0
    low_wer_count = 0
    high_wer_count = 0
    wer_in_range_count = 0

    sim_values = []
    wer_values = []

    for i in range(len(repaired_samples)):
        ref_text = left_samples[i]["refined_text"]
        noisy_asr = repaired_samples[i]["raw_asr"]

        # Sample metrics
        sim = char_similarity(ref_text, noisy_asr)
        wer = word_error_rate(ref_text, noisy_asr)
        sim_values.append(sim)
        wer_values.append(wer)

        if sim > 0.920:
            high_sim_count += 1
        if wer < 0.200:
            low_wer_count += 1
        elif wer > 0.420:
            high_wer_count += 1
        else:
            wer_in_range_count += 1

        # Sentence metrics
        sents = split_sentences(ref_text)
        for s in sents:
            w = s.split()
            if len(w) >= 6:
                total_evaluated_sentences += 1
                if s.lower() in noisy_asr.lower():
                    pristine_sentences += 1
            if len(w) >= 8:
                total_sentences_ge_8 += 1
                mr = sentence_mod_ratio(s, noisy_asr)
                if mr < 0.18:
                    under_noised_sentences += 1

    avg_sim = sum(sim_values) / len(sim_values)
    avg_wer = sum(wer_values) / len(wer_values)

    print(f"\n--- Metric Summary (All {len(repaired_samples)} samples) ---")
    print(f"Average Similarity: {avg_sim*100:.2f}% (min: {min(sim_values)*100:.1f}%, max: {max(sim_values)*100:.1f}%)")
    print(f"Average WER: {avg_wer*100:.2f}% (min: {min(wer_values)*100:.1f}%, max: {max(wer_values)*100:.1f}%)")
    print(f"Sim > 92.0%: {high_sim_count} ({high_sim_count/len(repaired_samples)*100:.2f}%)")
    print(f"WER < 20.0%: {low_wer_count} ({low_wer_count/len(repaired_samples)*100:.2f}%)")
    print(f"WER > 42.0%: {high_wer_count} ({high_wer_count/len(repaired_samples)*100:.2f}%)")
    print(f"WER in [20%, 42%]: {wer_in_range_count} ({wer_in_range_count/len(repaired_samples)*100:.2f}%)")
    print(f"Total Sentences (>= 6 words): {total_evaluated_sentences}")
    print(f"Pristine Sentences: {pristine_sentences} ({pristine_sentences/max(1, total_evaluated_sentences)*100:.2f}%)")
    print(f"Total Sentences (>= 8 words): {total_sentences_ge_8}")
    print(f"Under-noised Sentences (< 18%): {under_noised_sentences} ({under_noised_sentences/max(1, total_sentences_ge_8)*100:.2f}%)")

    return True

if __name__ == "__main__":
    verify_outputs()
