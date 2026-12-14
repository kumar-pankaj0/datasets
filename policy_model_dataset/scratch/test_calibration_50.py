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

def test_samples_range(samples):
    print("Testing 50 samples...")
    wers = []
    sims = []
    under_noised = 0
    pristine = 0
    total_sents = 0
    
    for i, s in enumerate(samples):
        ref = s['refined_text']
        raw = rac.repair_raw_asr(ref, i // 10)
        wer = rac.compute_wer(ref, raw)
        sim = rac.char_similarity(ref, raw)
        wers.append(wer)
        sims.append(sim)
        
        cleaned = rac.clean_markdown_and_dictate(ref)
        ref_sents = [x.strip() for x in re.split(r'[.!?]+', cleaned) if x.strip()]
        raw_sents = [x.strip() for x in re.split(r'[.!?]+', raw) if x.strip()]
        for s_idx, r_s in enumerate(ref_sents):
            w_ref = re.findall(r'\b\w+\b', r_s.lower())
            n = len(w_ref)
            if n < 4:
                continue
            total_sents += 1
            if n >= 6 and r_s.lower() in raw.lower():
                pristine += 1
            if n >= 8:
                raw_s = raw_sents[s_idx] if s_idx < len(raw_sents) else raw
                w_raw = re.findall(r'\b\w+\b', raw_s.lower())
                sm = difflib.SequenceMatcher(None, w_ref, w_raw)
                matches = sum(b.size for b in sm.get_matching_blocks())
                mod_ratio = (n - matches) / n
                if mod_ratio < 0.18:
                    under_noised += 1

    print(f"Total sentences: {total_sents}")
    print(f"Under-noised sentences (< 18%): {under_noised}")
    print(f"Pristine sentences (>= 6 words): {pristine}")
    print(f"WER stats: min={min(wers)*100:.1f}%, max={max(wers)*100:.1f}%, mean={sum(wers)/len(wers)*100:.1f}%")
    print(f"Sim stats: min={min(sims)*100:.1f}%, max={max(sims)*100:.1f}%, mean={sum(sims)/len(sims)*100:.1f}%")
    print(f"Samples with WER in [25.0%, 40.0%]: {sum(1 for w in wers if 0.25 <= w <= 0.40)} / {len(samples)}")
    print(f"Samples with WER in [20.0%, 42.0%]: {sum(1 for w in wers if 0.20 <= w <= 0.42)} / {len(samples)}")
    print(f"Samples with Sim <= 92.0%: {sum(1 for s in sims if s <= 0.920)} / {len(samples)}")

if __name__ == "__main__":
    with open("data/left_samples.json") as f:
        samples = json.load(f)[:50]
    test_samples_range(samples)
