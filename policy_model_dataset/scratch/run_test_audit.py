import json
import re
import math
import difflib
import time
import os
import tempfile
from collections import Counter
from typing import Dict, List, Tuple, Optional, Set

def compute_wer(ref: str, hyp: str) -> float:
    ref_words = re.findall(r"\b\w+\b", ref.lower())
    hyp_words = re.findall(r"\b\w+\b", hyp.lower())
    n = len(ref_words)
    m = len(hyp_words)
    if n == 0: return 0.0 if m == 0 else 1.0
    if m == 0: return 1.0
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

def _calc_dissim(src: str, dst: str) -> float:
    ratio = difflib.SequenceMatcher(None, src.lower(), dst.lower()).ratio()
    return (1.0 - ratio) * max(len(src), len(dst))

tmp_dir = tempfile.gettempdir()
dict_path = os.path.join(tmp_dir, 'words_alpha.txt')
with open(dict_path) as f:
    DICT_WORDS = set(w.strip().lower() for w in f)
DICT_WORDS.update({'http', 'tls', 'ssh', 'api', 'rpc', 'gpu', 'cpu', 'ip', 'tcp', 'udp', 'json', 'yaml', 'cli', 'uri', 'url'})

def is_clean_pair(src: str, dst: str) -> bool:
    src_words = [w.lower() for w in re.findall(r'\b[a-zA-Z0-9_-]+\b', src)]
    dst_words = [w.lower() for w in re.findall(r'\b[a-zA-Z0-9_-]+\b', dst)]
    if not dst_words: return False
    for dw in dst_words:
        if not dw.isdigit() and dw not in DICT_WORDS: return False
        for sw in src_words:
            if len(dw) >= 3 and sw.startswith(dw) and 1 <= len(sw) - len(dw) <= 4:
                return False
            if len(dw) >= 3 and sw.endswith(dw) and 1 <= len(sw) - len(dw) <= 4:
                if sw not in {'database', 'databases', 'pipeline', 'pipelines', 'timeout', 'timeouts', 'throughput', 'throughputs'}:
                    return False
    return True

print("Base setup completed successfully")
