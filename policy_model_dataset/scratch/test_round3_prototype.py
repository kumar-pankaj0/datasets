import json
import re
import math
import difflib
import time
from collections import Counter
from typing import Dict, List, Tuple, Optional, Set

import sys
sys.path.insert(0, 'code')
import retry_acoustic_curator as rac

def test_prototype(samples, n_batches=5):
    print(f"Testing prototype on {len(samples)} samples across {n_batches} batches...")
    t0 = time.time()
    
    under_noised_sentences = 0
    pristine_sentences = 0
    total_sentences_checked = 0
    sample_wers = []
    sample_sims = []
    
    for b_idx in range(n_batches):
        batch = samples[b_idx*10 : (b_idx+1)*10]
        b_rule = Counter()
        b_mech = Counter()
        for item in batch:
            ref = item['refined_text']
            raw = rac.repair_raw_asr(ref, b_idx, b_rule, b_mech)
            wer = rac.compute_wer(ref, raw)
            sim = rac.char_similarity(ref, raw)
            sample_wers.append(wer)
            sample_sims.append(sim)
            
            cleaned = rac.clean_markdown_and_dictate(ref)
            ref_sents = [s.strip() for s in re.split(r'[.!?]+', cleaned) if s.strip()]
            raw_sents = [s.strip() for s in re.split(r'[.!?]+', raw) if s.strip()]

            for s_idx, s in enumerate(ref_sents):
                w_ref = re.findall(r'\b\w+\b', s.lower())
                n = len(w_ref)
                if n < 4:
                    continue
                total_sentences_checked += 1
                if n >= 6 and s.lower() in raw.lower():
                    pristine_sentences += 1
                    print(f"PRISTINE: {s}")
                if n >= 8:
                    # Corresponding sentence in raw
                    raw_s = raw_sents[s_idx] if s_idx < len(raw_sents) else raw
                    w_raw = re.findall(r'\b\w+\b', raw_s.lower())
                    sm = difflib.SequenceMatcher(None, w_ref, w_raw)
                    matches = sum(b.size for b in sm.get_matching_blocks())
                    mod_words = n - matches
                    mod_ratio = mod_words / n
                    if mod_ratio < 0.18:
                        under_noised_sentences += 1
                        print(f"UNDER-NOISED ({mod_ratio*100:.1f}%): {s}")

    t1 = time.time()
    print(f"\nResults in {t1-t0:.2f}s:")
    print(f"Total sents checked: {total_sentences_checked}")
    print(f"Under-noised sentences (<18%): {under_noised_sentences}")
    print(f"Pristine sentences (>=6 words): {pristine_sentences}")
    print(f"WER: min={min(sample_wers)*100:.1f}%, max={max(sample_wers)*100:.1f}%, mean={sum(sample_wers)/len(sample_wers)*100:.1f}%")
    print(f"Sim: min={min(sample_sims)*100:.1f}%, max={max(sample_sims)*100:.1f}%, mean={sum(sample_sims)/len(sample_sims)*100:.1f}%")
    print(f"Samples with WER in [25.0%, 40.0%]: {sum(1 for w in sample_wers if 0.25 <= w <= 0.40)} / {len(samples)}")
    print(f"Samples with Sim <= 92.0%: {sum(1 for s in sample_sims if s <= 0.920)} / {len(samples)}")

if __name__ == "__main__":
    with open("data/left_samples.json") as f:
        samples = json.load(f)[:50]
    test_prototype(samples)
