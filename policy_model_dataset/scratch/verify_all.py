import glob
import json
import os
import re
import difflib
import sys
import multiprocessing

sys.path.insert(0, 'code')
from retry_acoustic_curator import compute_wer, char_similarity, clean_markdown_and_dictate

def check_sample(args):
    idx, ref, raw = args
    wer = compute_wer(ref, raw)
    sim = char_similarity(ref, raw)
    
    ref_clean = clean_markdown_and_dictate(ref)
    raw_clean = clean_markdown_and_dictate(raw)
    ref_sents = [s.strip() for s in re.split(r'[.!?]+', ref_clean) if s.strip()]
    raw_sents = [s.strip() for s in re.split(r'[.!?]+', raw_clean) if s.strip()]

    p_viols = 0
    s_viols = 0
    for s_idx, s in enumerate(ref_sents):
        w_s = re.findall(r'\b\w+\b', s.lower())
        if len(w_s) >= 6 and s.lower() in raw.lower():
            p_viols += 1
        if len(w_s) >= 8 and s_idx < len(raw_sents):
            w_r = re.findall(r'\b\w+\b', raw_sents[s_idx].lower())
            sm = difflib.SequenceMatcher(None, w_s, w_r)
            m = sum(block.size for block in sm.get_matching_blocks())
            mod_ratio = (len(w_s) - m) / len(w_s)
            if mod_ratio < 0.25:
                s_viols += 1
    return idx, wer, sim, p_viols, s_viols

def main():
    with open('scratch/all_repaired.json') as f:
        scratch_repaired = json.load(f)
    with open('data/left_samples.json') as f:
        left_samples = json.load(f)

    items = [(i, left_samples[i]['refined_text'], scratch_repaired[i]['raw_asr']) for i in range(len(left_samples))]

    try:
        multiprocessing.set_start_method("fork")
    except RuntimeError:
        pass

    with multiprocessing.Pool(processes=min(6, os.cpu_count() or 4)) as pool:
        results = pool.map(check_sample, items)

    all_wers = [r[1] for r in results]
    all_sims = [r[2] for r in results]
    total_p = sum(r[3] for r in results)
    total_s = sum(r[4] for r in results)

    print(f'Total Samples Verified: {len(results)}')
    print(f'WER: min={min(all_wers)*100:.2f}%, max={max(all_wers)*100:.2f}%, mean={sum(all_wers)/len(all_wers)*100:.2f}%')
    print(f'Sim: min={min(all_sims)*100:.2f}%, max={max(all_sims)*100:.2f}%, mean={sum(all_sims)/len(all_sims)*100:.2f}%')
    print(f'Samples with Sim <= 91.0%: {sum(1 for s in all_sims if s <= 0.910)} / {len(results)} ({sum(1 for s in all_sims if s <= 0.910)/len(results)*100:.1f}%)')
    print(f'Samples with Sim <= 88.0%: {sum(1 for s in all_sims if s <= 0.880)} / {len(results)} ({sum(1 for s in all_sims if s <= 0.880)/len(results)*100:.1f}%)')
    print(f'Samples with WER in [25.0%, 40.0%]: {sum(1 for w in all_wers if 0.250 <= w <= 0.400)} / {len(results)} ({sum(1 for w in all_wers if 0.250 <= w <= 0.400)/len(results)*100:.1f}%)')
    print(f'Samples with WER in [20.0%, 42.0%]: {sum(1 for w in all_wers if 0.200 <= w <= 0.420)} / {len(results)} ({sum(1 for w in all_wers if 0.200 <= w <= 0.420)/len(results)*100:.1f}%)')
    print(f'Pristine sentence violations (>= 6 words): {total_p}')
    print(f'Multi-sentence violations (< 25% modified for >= 8 words): {total_s}')

if __name__ == '__main__':
    main()
