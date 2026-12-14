import json
import re
import math
import difflib
import sys
import time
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

# Load words from sft_train.json refined_text
with open("data/sft_train.json") as f:
    train = json.load(f)

vocab = set()
for item in train:
    vocab.update(re.findall(r"\b[a-zA-Z]+\b", item["refined_text"].lower()))

extra_words = {
    "thyme", "loch", "lochs", "cue", "cues", "colonel", "colonels", "faze", "fazes",
    "peace", "peaces", "scene", "scenes", "bin", "bins", "flock", "flocks", "leek", "leeks",
    "bare", "bear", "plane", "plain", "brake", "break", "brakes", "breaks", "hour", "our",
    "hours", "ours", "two", "too", "to", "four", "for", "fours", "inn", "in", "inns", "buy",
    "by", "buys", "weight", "wait", "weights", "waits", "write", "right", "writes", "rights",
    "sight", "site", "sights", "sites", "forty", "twelve", "eight", "sixteen", "thirty",
    "twenty", "fifty", "sixty", "seventy", "eighty", "ninety", "hundred", "thousand",
    "million", "zero", "one", "three", "five", "six", "seven", "nine", "ten", "eleven",
    "thirteen", "fourteen", "fifteen", "seventeen", "eighteen", "nineteen", "first",
    "second", "third", "fifth", "seventh", "eighth", "ninth", "tenth", "twelfth",
    "dot", "dash", "equals", "minus", "plus", "slash", "star", "hash", "percent",
    "true", "false", "null", "none", "void", "gnats", "lama", "laura", "she", "he", "it",
    "we", "they", "i", "you", "me", "him", "her", "us", "them", "my", "your", "his", "their",
    "our", "mine", "yours", "hers", "theirs", "ours", "this", "that", "these", "those",
    "where", "wear", "wears", "witch", "witches", "wile", "wiles", "steak", "steaks",
    "cis", "val", "hi", "rheum", "grate", "grates", "led", "red", "holed", "whirled",
    "cheque", "cheques", "bass", "rode", "rodes", "steal", "steals", "fare", "fares",
    "mane", "manes", "bored", "roll", "rolls", "waist", "waists", "peter", "troll", "trolls",
    "cloves", "lick", "crops", "plants", "stripes", "teems", "mod", "sauce", "sauces",
    "route", "routes", "rapper", "rappers", "tail", "tails", "principle", "principles",
    "weak", "weaks", "floor", "floors", "cord", "cords", "bell", "bells", "bark", "barks",
    "pat", "tie", "ties", "spoil", "spoils", "ear", "ears", "cable", "cables", "stir", "stirs",
    "cuts", "scent", "scents", "sales", "flame", "flames", "cup", "cups", "ship", "ships",
    "team", "teams", "partly", "oats", "oat", "five", "draft", "drafts", "pour", "pours",
    "packs", "legion", "legions", "quincy", "latter", "latters", "loch", "lochs",
    "door", "doors", "cur", "curs", "sure", "sures", "bunk", "bunks", "section", "sections",
    "hits", "tract", "tracts", "action", "actions", "back", "backs"
}
vocab.update(extra_words)

banned_non_words = {
    "minut", "automat", "releas", "terminat", "thinkin", "configur", "approv", "replacin",
    "stallin", "rollin", "addin", "improvin", "durin", "regardin", "processin", "runnin",
    "checkin", "routin", "testin", "streamin", "trackin", "trainin", "monitorin", "blockin"
}

def is_clean_real_words(s: str) -> bool:
    tokens = re.findall(r"\b[a-zA-Z]+\b", s.lower())
    for t in tokens:
        if t in banned_non_words or t not in vocab:
            return False
    return True

sys.path.insert(0, 'code')
import retry_acoustic_curator as rac
import generate_whisper_noise_batches as gwnb

# Build verified dictionaries
M1_RULES: List[Tuple[str, str]] = []
for p, r in rac.PHRASE_BOUNDARIES:
    if is_clean_real_words(r) and p.lower() != r.lower().replace(" ", ""):
        M1_RULES.append((p, r))

for k, v in rac.HYPHEN_COMPOUNDS.items():
    if is_clean_real_words(v) and k.lower().replace("-", "") != v.lower().replace(" ", ""):
        M1_RULES.append((k, v))

for k, v in rac.COMPOUND_SPLITS.items():
    if is_clean_real_words(v) and k.lower() != v.lower().replace(" ", ""):
        M1_RULES.append((k, v))

for p, r in rac.SYLLABLE_EXPANSIONS:
    if is_clean_real_words(r):
        clean_p = p.replace(r"\b", "").replace("\\", "")
        M1_RULES.append((clean_p, r))

M2_RULES: List[Tuple[str, str]] = []
for k, v in rac.TECH_ACRONYMS.items():
    if is_clean_real_words(v):
        M2_RULES.append((k, v))
for k, v in gwnb.JARGON_SUBSTITUTIONS.items():
    if is_clean_real_words(v) and (k, v) not in M2_RULES:
        M2_RULES.append((k, v))

M3_RULES: List[Tuple[str, str]] = []
for k, v in rac.GERUND_SPLITS.items():
    if is_clean_real_words(v):
        M3_RULES.append((k, v))
for k, v in gwnb.PLURAL_EROSIONS.items():
    if is_clean_real_words(v):
        M3_RULES.append((k, v))
for k, v in gwnb.PAST_TENSE_EROSIONS.items():
    if is_clean_real_words(v):
        M3_RULES.append((k, v))
for k, v in gwnb.ADVERB_EROSIONS.items():
    if is_clean_real_words(v):
        M3_RULES.append((k, v))
for k, v in gwnb.FUNCTION_WORDS.items():
    if is_clean_real_words(v):
        M3_RULES.append((k, v))

M4_RULES: List[Tuple[str, str]] = []
for k, v in rac.NUMBERS.items():
    if is_clean_real_words(v):
        M4_RULES.append((k, v))
for k, v in gwnb.DIGIT_WORDS.items():
    if is_clean_real_words(v) and (k, v) not in M4_RULES:
        M4_RULES.append((k, v))

M6_RULES: List[Tuple[str, str]] = []
for k, v in rac.HOMOPHONES.items():
    if is_clean_real_words(v):
        M6_RULES.append((k, v))
for k, v in gwnb.HOMOPHONES.items():
    if is_clean_real_words(v) and (k, v) not in M6_RULES:
        M6_RULES.append((k, v))
for s, d in rac.EXPANDED_HOMOPHONES:
    if is_clean_real_words(d) and (s, d) not in M6_RULES:
        M6_RULES.append((s, d))

# Universal real-word homophones / phonetic shifts for under-noised sentences
UNIVERSAL_FALLBACKS: List[Tuple[str, str]] = [
    ("to", "too"), ("for", "four"), ("in", "inn"), ("our", "hour"),
    ("by", "buy"), ("there", "their"), ("see", "sea"), ("new", "knew"),
    ("right", "write"), ("site", "sight"), ("wait", "weight"), ("way", "weigh"),
    ("know", "no"), ("and", "an"), ("of", "have"), ("at", "in"), ("on", "in"),
    ("write", "right"), ("tests", "test"), ("test", "taste"), ("unit", "you knit"),
    ("furthermore", "father more"), ("system", "cis team"), ("memory", "memory"),
    ("throughout", "threw out"), ("using", "use sing"), ("during", "stir in"),
    ("before", "bee four"), ("under", "wonder"), ("through", "threw"),
    ("while", "wile"), ("where", "wear"), ("which", "witch"), ("all", "awl"),
    ("any", "any won"), ("some", "sum"), ("no", "know"), ("not", "knot"),
    ("more", "moor"), ("first", "fur st"), ("good", "could"), ("great", "grate"),
    ("high", "hi"), ("large", "lodge"), ("the", "a"), ("a", "the"),
    ("is", "are"), ("are", "our"), ("can", "may"), ("into", "in two")
]
UNIVERSAL_FALLBACKS = [(s, d) for s, d in UNIVERSAL_FALLBACKS if is_clean_real_words(d)]

def clean_markdown_and_dictate(text: str) -> str:
    text = re.sub(r'```[a-zA-Z]*\n?', ' ', text)
    text = text.replace('```', ' ')
    text = re.sub(r'^\s*#+\s*', '', text, flags=re.MULTILINE)
    text = re.sub(r'#+\s*', '', text)
    text = re.sub(r'^\s*[-*+]\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'\n\s*[-*+]\s+', '. ', text)
    text = re.sub(r'^\s*\d+\.\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'\n\s*\d+\.\s+', '. ', text)
    text = text.replace('**', '').replace('*', '').replace('`', '').replace('~~', '')
    text = re.sub(r'\[([^\]]+)\]\([^\)]+\)', r'\1', text)
    text = re.sub(r'!\[([^\]]*)\]\([^\)]+\)', r'\1', text)
    text = re.sub(r'^\s*>\s*', '', text, flags=re.MULTILINE)
    text = text.replace('|', ' ')
    text = re.sub(r'<[^>]+>', ' ', text)
    text = text.replace('->', ' to ')
    text = text.replace('==', ' equals equals ')
    text = text.replace('!=', ' not equals ')
    text = text.replace('<=', ' less than or equal ')
    text = text.replace('>=', ' greater than or equal ')
    text = text.replace('.py', ' dot pie')
    text = text.replace('.sh', ' dot ess aitch')
    text = text.replace('.json', ' dot jay son')
    text = text.replace('.yaml', ' dot yam el')
    text = text.replace('.yml', ' dot yam el')
    text = re.sub(r'\n+', ' ', text)
    return re.sub(r'\s+', ' ', text).strip()

def transform_sample(
    refined_text: str,
    batch_idx: int,
    batch_rule_counts: Counter,
    batch_mech_counts: Counter
) -> str:
    cleaned = clean_markdown_and_dictate(refined_text)
    rotated_mech_id = 2 + (batch_idx % 4)  # 2, 3, 4, or 5

    # Determine candidate pools
    active_m_pool: List[Tuple[str, str, int]] = []
    
    # Mechanism 1 (Multi-Word Boundary Shifts) - Always active & prioritized
    for src, dst in M1_RULES:
        active_m_pool.append((src, dst, 1))

    # Rotated Mechanism
    if rotated_mech_id == 2:
        for src, dst in M2_RULES:
            active_m_pool.append((src, dst, 2))
    elif rotated_mech_id == 3:
        for src, dst in M3_RULES:
            active_m_pool.append((src, dst, 3))
    elif rotated_mech_id == 4:
        for src, dst in M4_RULES:
            active_m_pool.append((src, dst, 4))

    # Mechanism 6 (Homophones) - Always active
    for src, dst in M6_RULES:
        active_m_pool.append((src, dst, 6))

    # Split into sentences
    segments = re.split(r'((?<=[a-zA-Z0-9])[\.\?!]\s+)', cleaned)
    transformed_segments = []

    for i in range(0, len(segments), 2):
        sent = segments[i]
        delim = segments[i+1] if i+1 < len(segments) else ""
        if not sent.strip():
            transformed_segments.append(sent + delim)
            continue

        words = re.findall(r'\b\w+\b', sent)
        n_words = len(words)
        if n_words == 0:
            transformed_segments.append(sent + delim)
            continue

        if n_words >= 8:
            min_mod_target = max(2, int(math.ceil(0.20 * n_words)))
            ideal_mod_target = max(min_mod_target, int(round(0.30 * n_words)))
        elif n_words >= 6:
            min_mod_target = 1
            ideal_mod_target = 2
        else:
            min_mod_target = 1 if n_words >= 3 else 0
            ideal_mod_target = 1

        t_sent = sent
        mod_words_count = 0
        applied_rules_in_sent = []

        # Find matching candidates in this sentence
        matching = []
        for src, dst, mech in active_m_pool:
            if batch_rule_counts[(src, dst)] >= 2:
                continue
            pat = r'\b' + re.escape(src) + r'\b'
            if re.search(pat, t_sent, flags=re.IGNORECASE):
                # Priority: M1 first (pri 0), rotated next (pri 1), M6 (pri 2)
                pri = 0 if mech == 1 else (1 if mech == rotated_mech_id else 2)
                src_word_len = len(re.findall(r'\b\w+\b', src))
                matching.append((pri, -src_word_len, src, dst, mech, pat))

        matching.sort(key=lambda x: (x[0], x[1]))

        # Apply matching rules
        for pri, neg_len, src, dst, mech, pat in matching:
            if mod_words_count >= ideal_mod_target:
                break
            if batch_rule_counts[(src, dst)] >= 2:
                continue
            if re.search(pat, t_sent, flags=re.IGNORECASE):
                new_sent, cnt = re.subn(pat, dst, t_sent, count=1, flags=re.IGNORECASE)
                if cnt > 0 and new_sent != t_sent:
                    t_sent = new_sent
                    src_w_cnt = len(re.findall(r'\b\w+\b', src))
                    mod_words_count += src_w_cnt
                    applied_rules_in_sent.append((src, dst, mech))
                    batch_rule_counts[(src, dst)] += 1
                    batch_mech_counts[mech] += 1

        # If sentence has not reached min_mod_target, use UNIVERSAL_FALLBACKS
        if mod_words_count < min_mod_target:
            for src, dst in UNIVERSAL_FALLBACKS:
                if mod_words_count >= min_mod_target:
                    break
                if batch_rule_counts[(src, dst)] >= 2:
                    continue
                pat = r'\b' + re.escape(src) + r'\b'
                if re.search(pat, t_sent, flags=re.IGNORECASE):
                    new_sent, cnt = re.subn(pat, dst, t_sent, count=1, flags=re.IGNORECASE)
                    if cnt > 0 and new_sent != t_sent:
                        t_sent = new_sent
                        mod_words_count += 1
                        applied_rules_in_sent.append((src, dst, 6))
                        batch_rule_counts[(src, dst)] += 1
                        batch_mech_counts[6] += 1

        transformed_segments.append(t_sent + delim)

    result = "".join(transformed_segments)
    result = re.sub(r'\s+', ' ', result).strip()

    # Density & similarity calibration check
    cur_wer = compute_wer(refined_text, result)
    cur_sim = char_similarity(refined_text, result)

    adjust_iter = 0
    # Stop as soon as sim <= 0.920 and wer >= 0.25 (or wer is in [0.25, 0.40])
    while (cur_sim > 0.920 or cur_wer < 0.250) and cur_wer < 0.380 and adjust_iter < 8:
        adjust_iter += 1
        substituted = False
        # Try M1 and M6 rules
        for src, dst in M1_RULES + M6_RULES + UNIVERSAL_FALLBACKS:
            if batch_rule_counts[(src, dst)] >= 2:
                continue
            pat = r'\b' + re.escape(src) + r'\b'
            if re.search(pat, result, flags=re.IGNORECASE):
                cand = re.sub(pat, dst, result, count=1, flags=re.IGNORECASE)
                cand_wer = compute_wer(refined_text, cand)
                if cand_wer <= 0.400:
                    result = cand
                    batch_rule_counts[(src, dst)] += 1
                    batch_mech_counts[1 if (src, dst) in M1_RULES else 6] += 1
                    cur_wer = cand_wer
                    cur_sim = char_similarity(refined_text, result)
                    substituted = True
                    if cur_sim <= 0.920 and 0.250 <= cur_wer <= 0.400:
                        break
        if not substituted:
            break

    return result

# Test on first 100 samples
with open("data/left_samples.json") as f:
    test_samples = json.load(f)[:100]

print(f"\nRunning test on 100 samples across 10 batches...")
t0 = time.time()
all_wers = []
all_sims = []
pristine_violations = 0
multi_sent_violations = 0
batch_m1_ratios = []
batch_max_rule_pcts = []

for b in range(10):
    b_batch = test_samples[b*10 : (b+1)*10]
    b_rule_counts = Counter()
    b_mech_counts = Counter()

    for idx, item in enumerate(b_batch):
        ref = item["refined_text"]
        raw = transform_sample(ref, b, b_rule_counts, b_mech_counts)

        wer = compute_wer(ref, raw)
        sim = char_similarity(ref, raw)
        all_wers.append(wer)
        all_sims.append(sim)

        # Sentence-level check
        ref_sents = [s.strip() for s in re.split(r'[.!?]+', clean_markdown_and_dictate(ref)) if s.strip()]
        for s in ref_sents:
            w_s = re.findall(r'\b\w+\b', s)
            if len(w_s) >= 6 and s.lower() in raw.lower():
                pristine_violations += 1
            if len(w_s) >= 8 and s.lower() in raw.lower():
                multi_sent_violations += 1

    total_edits = sum(b_mech_counts.values())
    m1_edits = b_mech_counts[1]
    m1_ratio = (m1_edits / max(1, total_edits)) * 100
    batch_m1_ratios.append(m1_ratio)

    max_rule_count = max(b_rule_counts.values()) if b_rule_counts else 0
    max_rule_pct = (max_rule_count / max(1, total_edits)) * 100
    batch_max_rule_pcts.append(max_rule_pct)

t1 = time.time()
print(f"Completed 100 samples in {t1-t0:.2f}s ({(t1-t0)/100*1000:.1f}ms/sample)")
print(f"WER stats: min={min(all_wers)*100:.1f}%, max={max(all_wers)*100:.1f}%, mean={sum(all_wers)/len(all_wers)*100:.1f}%")
print(f"Sim stats: min={min(all_sims)*100:.1f}%, max={max(all_sims)*100:.1f}%, mean={sum(all_sims)/len(all_sims)*100:.1f}%")
print(f"Samples with WER in [25.0%, 40.0%]: {sum(1 for w in all_wers if 0.25 <= w <= 0.40)} / 100")
print(f"Samples with WER >= 20.0%: {sum(1 for w in all_wers if w >= 0.20)} / 100")
print(f"Samples with Sim <= 92.0%: {sum(1 for s in all_sims if s <= 0.920)} / 100")
print(f"Pristine sentence violations (>= 6 words): {pristine_violations}")
print(f"Multi-sentence violations (>= 8 words): {multi_sent_violations}")
print(f"Batch M1 (boundary shift) ratio min={min(batch_m1_ratios):.1f}%, max={max(batch_m1_ratios):.1f}%, mean={sum(batch_m1_ratios)/len(batch_m1_ratios):.1f}% (target >= 15%)")
print(f"Batch max single-rule pct min={min(batch_max_rule_pcts):.1f}%, max={max(batch_max_rule_pcts):.1f}%, mean={sum(batch_max_rule_pcts)/len(batch_max_rule_pcts):.1f}% (target <= 12%)")
