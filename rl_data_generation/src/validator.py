"""6-gate black-box validator and batch filter for GRPO raw_asr generation."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import difflib
import json
from pathlib import Path
import re
import string
from typing import Any, Dict, List, Optional, Set, Tuple


DEFAULT_ROOT = Path(__file__).resolve().parent.parent
TRIM_CHARS = string.punctuation + "`\"'“”‘’"
REQUIRED_FIELDS = ("index", "trajectory", "applied_errors", "raw_asr", "refined_text")

# Standard English inflectional/derivational suffix drops valid for Cat 1e real words.
VALID_INFLECTION_DROPS = {
    "s",
    "es",
    "d",
    "ed",
    "ing",
    "er",
    "ers",
    "ly",
    "bed",
    "ded",
    "ged",
    "med",
    "ned",
    "ped",
    "red",
    "ted",
}


def load_config(config_path: Optional[Path] = None) -> Tuple[Path, Dict[str, Any]]:
    """Load config.json and return (root_dir, config_dict)."""
    path = Path(config_path) if config_path else DEFAULT_ROOT / "config.json"
    path = path.resolve()
    return path.parent, json.loads(path.read_text(encoding="utf-8"))


def tokenize_words(text: str) -> List[str]:
    """Split text into lowercased punctuation-stripped word tokens."""
    tokens = []
    for raw_tok in text.split():
        cleaned = raw_tok.strip(TRIM_CHARS).lower()
        if cleaned:
            tokens.append(cleaned)
    return tokens


def normalize_text(text: str) -> str:
    """Normalize text for near-duplicate and exact comparison."""
    cleaned = re.sub(r"[`*_~]", "", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip().lower()
    return cleaned


def compute_distortion_ratio(refined_text: str, raw_asr: str) -> float:
    """Compute symmetric token distortion ratio in [0.0, 1.0]."""
    ref_w = tokenize_words(refined_text)
    raw_w = tokenize_words(raw_asr)
    if not ref_w and not raw_w:
        return 0.0
    matcher = difflib.SequenceMatcher(None, ref_w, raw_w, autojunk=False)
    matched = sum(block.size for block in matcher.get_matching_blocks())
    return 1.0 - (2.0 * matched / (len(ref_w) + len(raw_w)))


def compute_max_clean_run(refined_text: str, raw_asr: str) -> int:
    """Return longest contiguous run of unchanged reference tokens."""
    ref_w = tokenize_words(refined_text)
    raw_w = tokenize_words(raw_asr)
    matcher = difflib.SequenceMatcher(None, ref_w, raw_w, autojunk=False)
    matched_ref = {
        idx
        for block in matcher.get_matching_blocks()
        for idx in range(block.a, block.a + block.size)
    }
    best = cur = 0
    for i in range(len(ref_w)):
        if i in matched_ref:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return best


SILENT_ONSET_PAIRS = ("kn", "wr", "wh", "sc", "gn", "ps")


def is_mechanical_truncation(ref_w: str, raw_w: str) -> bool:
    """Detect non-word character chopping while allowing valid 1e shifts and homophones."""
    if ref_w == raw_w or len(ref_w) < 4 or len(raw_w) < 3:
        return False

    # Classic '-ing' -> '-in' mechanical g-drop ('during' -> 'durin')
    if ref_w.endswith("ing") and raw_w == ref_w[:-1]:
        return True

    # Prefix truncation where dropped tail is not a valid inflection ending
    if ref_w.startswith(raw_w):
        dropped = ref_w[len(raw_w) :]
        if dropped not in VALID_INFLECTION_DROPS:
            return True

    # Front consonant chop ('server' -> 'erver'), allowing English silent-onset homophones
    if (
        ref_w.endswith(raw_w)
        and len(ref_w) - len(raw_w) == 1
        and len(ref_w) >= 5
        and ref_w[0] not in "aeiou"
        and ref_w[:2] not in SILENT_ONSET_PAIRS
    ):
        return True

    # Single internal char deletion on long stems, allowing 'ea'/'ae' -> 'e' homophones
    if (
        len(ref_w) >= 6
        and len(ref_w) - len(raw_w) == 1
        and not ref_w.startswith(raw_w)
        and ref_w.replace("ea", "e", 1) != raw_w
        and ref_w.replace("ae", "e", 1) != raw_w
    ):
        it = iter(ref_w)
        if all(ch in it for ch in raw_w):
            return True

    return False


def is_lazy_orthographic_split(ref_str: str, raw_str: str) -> bool:
    """Detect space-only compound splits ('database' -> 'data base') and '-ing -> in'."""
    ref_clean = ref_str.replace(" ", "").replace("-", "").lower()
    raw_clean = raw_str.replace(" ", "").replace("-", "").lower()
    if not ref_clean or not raw_clean:
        return False
    if ref_clean == raw_clean and (" " in raw_str or " " in ref_str):
        return True
    if ref_clean.endswith("ing") and raw_clean.endswith("in"):
        ref_stem = ref_clean[:-3]
        raw_stem = raw_clean[:-2].rstrip("e")
        if ref_stem == raw_stem:
            return True
    return False


def analyze_word_edits(ref_words: List[str], raw_words: List[str]) -> Dict[str, Any]:
    """Inspect word-level diff ops for truncations, lazy splits, and edit patterns."""
    matcher = difflib.SequenceMatcher(None, ref_words, raw_words, autojunk=False)
    total_ops = 0
    trunc_examples: List[str] = []
    lazy_examples: List[str] = []
    edit_pairs: List[str] = []

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        total_ops += 1
        ref_chunk = ref_words[i1:i2]
        raw_chunk = raw_words[j1:j2]
        ref_str = " ".join(ref_chunk)
        raw_str = " ".join(raw_chunk)
        if ref_str and raw_str:
            edit_pairs.append(f"{ref_str}->{raw_str}")

        if len(ref_chunk) == len(raw_chunk):
            for rw, aw in zip(ref_chunk, raw_chunk):
                if is_mechanical_truncation(rw, aw):
                    trunc_examples.append(f"{rw}->{aw}")

        if is_lazy_orthographic_split(ref_str, raw_str):
            lazy_examples.append(f"{ref_str}->{raw_str}")

    return {
        "total_edit_ops": total_ops,
        "truncation_count": len(trunc_examples),
        "truncated_examples": trunc_examples,
        "lazy_split_count": len(lazy_examples),
        "lazy_split_ratio": len(lazy_examples) / max(1, total_ops),
        "lazy_split_examples": lazy_examples,
        "edit_pairs": edit_pairs,
    }


def _has_forbidden_markdown(raw_asr: str, forbidden_tokens: List[str]) -> Optional[str]:
    for tok in forbidden_tokens:
        if tok in raw_asr:
            return tok
    for line in raw_asr.splitlines():
        stripped = line.lstrip()
        if stripped.startswith(("- ", "* ")):
            return "bullet_marker"
    return None


def _parse_category(cat: str) -> Tuple[str, Optional[str]]:
    if len(cat) == 2 and cat[0] == "1" and cat[1].isalpha():
        return "1", cat
    return cat, None


def validate_sample(
    record: Dict[str, Any],
    config: Dict[str, Any],
    check_field_order: bool = True,
) -> Tuple[bool, List[str], Dict[str, Any]]:
    """Run Gates 1, 2 (sample-level), and 3 on a single scratch record."""
    reasons: List[str] = []
    metrics: Dict[str, Any] = {}

    if not isinstance(record, dict):
        return False, ["record is not a JSON object"], metrics

    missing = [k for k in REQUIRED_FIELDS if k not in record]
    if missing:
        return False, [f"missing required keys: {missing}"], metrics

    if check_field_order:
        keys = list(record.keys())
        pos_err = keys.index("applied_errors")
        pos_raw = keys.index("raw_asr")
        pos_ref = keys.index("refined_text")
        if not (pos_err < pos_raw < pos_ref):
            reasons.append(
                f"invalid field order: expected applied_errors -> raw_asr -> refined_text, got {keys}"
            )

    raw_asr = record["raw_asr"]
    refined_text = record["refined_text"]
    trajectory = record["trajectory"]
    applied_errors = record["applied_errors"]

    if not isinstance(raw_asr, str) or not raw_asr.strip():
        return False, ["raw_asr must be a non-empty string"], metrics
    if not isinstance(refined_text, str) or not refined_text.strip():
        return False, ["refined_text must be a non-empty string"], metrics
    if not isinstance(trajectory, dict):
        return False, ["trajectory must be a dict"], metrics
    if not isinstance(applied_errors, list):
        return False, ["applied_errors must be a list"], metrics

    # Gate 1: Markdown syntax prohibited in raw_asr
    bad_md = _has_forbidden_markdown(raw_asr, config["validation"]["forbidden_markdown_tokens"])
    if bad_md:
        reasons.append(f"Gate 1 markdown leak in raw_asr ({bad_md!r})")

    # Trajectory fields check
    lt = trajectory.get("length_tier")
    dt = trajectory.get("difficulty")
    if lt not in config["length_tiers"]:
        reasons.append(f"invalid length_tier {lt!r}")
        return False, reasons, metrics
    if dt not in config["difficulty_tiers"]:
        reasons.append(f"invalid difficulty {dt!r}")
        return False, reasons, metrics

    # Gate 3: Word count, distortion ratio, clean run, core errors, spans
    wc = len(raw_asr.split())
    metrics["word_count"] = wc
    lt_cfg = config["length_tiers"][lt]
    if not (lt_cfg["min_words"] <= wc <= lt_cfg["max_words"]):
        reasons.append(
            f"Gate 3 word count {wc} outside {lt} [{lt_cfg['min_words']}, {lt_cfg['max_words']}]"
        )

    distortion = compute_distortion_ratio(refined_text, raw_asr)
    metrics["word_distortion_ratio"] = round(distortion, 4)
    dt_cfg = config["difficulty_tiers"][dt]
    if not (dt_cfg["min_word_distortion_ratio"] <= distortion <= dt_cfg["max_word_distortion_ratio"]):
        reasons.append(
            f"Gate 3 distortion {distortion:.3f} outside {dt} "
            f"[{dt_cfg['min_word_distortion_ratio']}, {dt_cfg['max_word_distortion_ratio']}]"
        )

    clean_run = compute_max_clean_run(refined_text, raw_asr)
    metrics["max_clean_run_words"] = clean_run
    max_run_cap = dt_cfg.get("max_clean_run_words")
    if max_run_cap is not None and clean_run > max_run_cap:
        reasons.append(f"Gate 3 max_clean_run {clean_run} > {max_run_cap} ({dt})")

    # Gate 2 (per-sample): Truncations & lazy splits
    edit_info = analyze_word_edits(tokenize_words(refined_text), tokenize_words(raw_asr))
    metrics.update(
        {
            "truncation_count": edit_info["truncation_count"],
            "lazy_split_ratio": round(edit_info["lazy_split_ratio"], 3),
            "edit_pairs": edit_info["edit_pairs"],
        }
    )
    if not config["validation"]["allow_non_word_truncations"] and edit_info["truncation_count"] > 0:
        reasons.append(
            f"Gate 2 mechanical truncation detected: {edit_info['truncated_examples'][:3]}"
        )

    lazy_spans_in_errors = 0
    core_cats = set(config["core_word_error_categories"])
    core_count = 0
    used_cats: Set[str] = set()
    used_subs: Set[str] = set()
    actual_counts: Counter[str] = Counter()

    for err in applied_errors:
        if not isinstance(err, dict):
            reasons.append("applied_errors element must be a dict")
            continue
        cat_raw = str(err.get("category", ""))
        clean_span = err.get("clean_span", "")
        noisy_span = err.get("noisy_span", "")
        parent_cat, sub = _parse_category(cat_raw)
        used_cats.add(parent_cat)
        actual_counts[parent_cat] += 1
        if sub:
            used_subs.add(sub)
        if parent_cat in core_cats:
            core_count += 1

        if clean_span and clean_span not in refined_text:
            reasons.append(f"Gate 3 clean_span {clean_span!r} not found in refined_text")
        if noisy_span and noisy_span not in raw_asr:
            reasons.append(f"Gate 3 noisy_span {noisy_span!r} not found in raw_asr")
        if cat_raw in ("1b", "1c") and clean_span and noisy_span:
            if is_lazy_orthographic_split(clean_span, noisy_span):
                lazy_spans_in_errors += 1

    planned_counts = trajectory.get("category_counts")
    if isinstance(planned_counts, dict) and planned_counts:
        planned = {str(k): int(v) for k, v in planned_counts.items() if int(v) > 0}
        actual = {k: v for k, v in actual_counts.items() if v > 0}
        if actual != planned:
            reasons.append(
                f"Gate 3 category_counts {dict(sorted(actual.items()))} != planned "
                f"{dict(sorted(planned.items()))}"
            )

    max_lazy = config["validation"]["max_lazy_split_ratio_per_sample"]
    span_lazy_ratio = lazy_spans_in_errors / max(1, len(applied_errors))
    if edit_info["lazy_split_ratio"] > max_lazy or span_lazy_ratio > max_lazy:
        reasons.append(
            f"Gate 2 lazy space split ratio exceeded ({edit_info['lazy_split_examples'][:3]})"
        )

    metrics["core_errors"] = core_count
    c_lo, c_hi = dt_cfg["core_errors_range"][lt]
    if not (c_lo <= core_count <= c_hi):
        reasons.append(f"Gate 3 core_errors {core_count} outside [{c_lo}, {c_hi}] ({lt}/{dt})")

    expected_mix = set(trajectory.get("error_mix", []))
    expected_subs = set(trajectory.get("acoustic_subtypes", []))
    if dt == "clean":
        if expected_mix != {"10"} or applied_errors or normalize_text(raw_asr) != normalize_text(refined_text):
            reasons.append("Gate 3 clean sample must have error_mix=['10'], applied_errors=[], and unchanged text")
        used_cats = {"10"}
    else:
        if used_cats != expected_mix:
            reasons.append(
                f"Gate 3 used categories {sorted(used_cats)} != trajectory error_mix {sorted(expected_mix)}"
            )
        if used_subs != expected_subs:
            reasons.append(
                f"Gate 3 used subtypes {sorted(used_subs)} != trajectory acoustic_subtypes {sorted(expected_subs)}"
            )

    metrics["used_categories"] = sorted(used_cats)
    metrics["used_subtypes"] = sorted(used_subs)
    metrics["category_counts"] = dict(sorted(actual_counts.items()))
    return len(reasons) == 0, reasons, metrics


class DedupIndex:
    """Fast token-gram index for checking >= 0.85 exact/near-duplicate collisions."""

    def __init__(self, texts: List[str]):
        self.norm_texts: List[str] = []
        self.token_sets: List[Set[str]] = []
        self.exact_set: Set[str] = set()
        self.inv_index: Dict[str, List[int]] = defaultdict(list)
        for text in texts:
            norm = normalize_text(text)
            if not norm:
                continue
            idx = len(self.norm_texts)
            self.norm_texts.append(norm)
            self.exact_set.add(norm)
            toks = set(tokenize_words(norm))
            self.token_sets.append(toks)
            for tok in toks:
                if len(tok) >= 4:
                    self.inv_index[tok].append(idx)

    def find_match(self, query_text: str, threshold: float = 0.85) -> Optional[Tuple[int, float]]:
        norm = normalize_text(query_text)
        if not norm:
            return None
        if norm in self.exact_set:
            return (-1, 1.0)

        q_toks = set(tokenize_words(norm))
        if not q_toks:
            return None

        cand_counts: Counter[int] = Counter()
        for tok in q_toks:
            if len(tok) >= 4:
                for doc_id in self.inv_index.get(tok, ()):
                    cand_counts[doc_id] += 1

        min_shared = max(2, int(len(q_toks) * 0.45))
        for doc_id, shared in cand_counts.most_common(12):
            if shared < min_shared:
                break
            d_toks = self.token_sets[doc_id]
            jaccard = shared / max(1, len(q_toks | d_toks))
            if jaccard < 0.50:
                continue
            sim = difflib.SequenceMatcher(None, norm, self.norm_texts[doc_id], autojunk=False).ratio()
            if sim >= threshold:
                return (doc_id, round(sim, 3))
        return None


_DEDUP_CACHE: Dict[Tuple[str, Tuple[Tuple[str, float], ...]], DedupIndex] = {}


def load_sft_dedup_index(root_dir: Path, config: Dict[str, Any]) -> DedupIndex:
    """Load and cache exact + near-duplicate index from configured SFT files."""
    resolved_files: List[Tuple[Path, float]] = []
    for rel_path in config["paths"]["dedup_sources"]:
        full = (root_dir / rel_path).resolve()
        if full.exists():
            resolved_files.append((full, full.stat().st_mtime))

    cache_key = (str(root_dir.resolve()), tuple((str(p), mt) for p, mt in resolved_files))
    if cache_key in _DEDUP_CACHE:
        return _DEDUP_CACHE[cache_key]

    texts: List[str] = []
    for full, _ in resolved_files:
        data = json.loads(full.read_text(encoding="utf-8"))
        for row in data:
            if isinstance(row, dict):
                texts.append(row.get("refined_text") or row.get("output") or "")
                texts.append(row.get("raw_asr") or "")
            elif isinstance(row, str):
                texts.append(row)

    idx = DedupIndex(texts)
    _DEDUP_CACHE[cache_key] = idx
    return idx


def _check_balance(
    records: List[Dict[str, Any]], config: Dict[str, Any]
) -> Tuple[List[str], Dict[str, Any]]:
    """Gate 4: Check aggregate distributions vs config.json within tolerance."""
    warnings: List[str] = []
    n = len(records)
    if n == 0:
        return ["Empty dataset"], {}

    tol = float(config["validation"]["balance_tolerance"])
    cat_tol = float(config["validation"].get("category_share_tolerance", tol))
    lt_counts = Counter(r["trajectory"]["length_tier"] for r in records)
    dt_counts = Counter(r["trajectory"]["difficulty"] for r in records)
    dom_counts = Counter(r["trajectory"]["domain"].split(":")[0] for r in records)
    cat_counts: Counter[str] = Counter()
    occ_counts: Counter[str] = Counter()
    sub_counts: Counter[str] = Counter()
    for r in records:
        if r["trajectory"]["difficulty"] == "clean":
            cat_counts["10"] += 1
            continue
        for e in r["applied_errors"]:
            parent, sub = _parse_category(str(e["category"]))
            cat_counts[parent] += 1
            if parent != "10":
                occ_counts[parent] += 1
            if sub:
                sub_counts[sub] += 1
    cat_total = max(1, sum(cat_counts.values()))
    occ_total = max(1, sum(occ_counts.values()))

    stats = {
        "lengths": {k: round(lt_counts[k] / n, 4) for k in config["length_tiers"]},
        "difficulties": {k: round(dt_counts[k] / n, 4) for k in config["difficulty_tiers"]},
        "domains": {
            "tech": round(dom_counts["tech"] / n, 4),
            "everyday": round(dom_counts["everyday"] / n, 4),
        },
        "categories": {k: round(cat_counts[k] / cat_total, 4) for k in sorted(cat_counts, key=int)},
        "category_occurrence": {
            k: round(occ_counts[k] / occ_total, 4) for k in sorted(occ_counts, key=int)
        },
        "subtypes": dict(sorted(sub_counts.items())),
    }

    if n >= 100:
        for k, meta in config["length_tiers"].items():
            diff = abs(stats["lengths"][k] - meta["target_share"])
            if diff > tol:
                warnings.append(
                    f"Gate 4 length '{k}' share {stats['lengths'][k]:.3f} vs target {meta['target_share']:.3f}"
                )
        for k, meta in config["difficulty_tiers"].items():
            diff = abs(stats["difficulties"][k] - meta["target_share"])
            if diff > tol:
                warnings.append(
                    f"Gate 4 difficulty '{k}' share {stats['difficulties'][k]:.3f} vs target {meta['target_share']:.3f}"
                )
        if abs(stats["domains"]["tech"] - config["domains"]["tech_share"]) > tol:
            warnings.append(
                f"Gate 4 domain 'tech' share {stats['domains']['tech']:.3f} vs target {config['domains']['tech_share']:.3f}"
            )

        enabled: Dict[str, float] = {}
        for full_key, meta in config["categories"].items():
            short_id = full_key.split("_", 1)[0]
            if meta.get("enabled", False) and short_id not in ("10", "12"):
                enabled[short_id] = float(meta["target_share"])
        enabled_sum = sum(enabled.values()) or 1.0
        for c, share in enabled.items():
            expected = share / enabled_sum
            actual = occ_counts.get(c, 0) / occ_total
            if abs(actual - expected) > cat_tol:
                warnings.append(
                    f"Gate 4 category '{c}' occurrence {actual:.3f} vs target {expected:.3f}"
                )

        if sub_counts:
            sub_total = sum(sub_counts.values())
            expected_sub = 1.0 / max(1, len(config["acoustic_subtypes"]))
            for subtype in config["acoustic_subtypes"]:
                short_id = subtype.split("_", 1)[0]
                actual = sub_counts.get(short_id, 0) / sub_total
                if abs(actual - expected_sub) > 0.10:
                    warnings.append(
                        f"Gate 4 subtype '{short_id}' share {actual:.3f} vs target {expected_sub:.3f}"
                    )

    if n >= 100:
        watchlist = config["validation"].get("phrase_presence_watchlist", [])
        max_phrase_share = float(
            config["validation"].get("max_phrase_presence_share", 0.06)
        )
        for phrase in watchlist:
            pattern = rf"\b{re.escape(str(phrase))}\b"
            count = sum(
                1
                for r in records
                if re.search(pattern, str(r.get("raw_asr", "")), re.IGNORECASE)
            )
            if count / n > max_phrase_share:
                warnings.append(
                    f"Gate 4 phrase '{phrase}' appears in {count}/{n} samples "
                    f"({count/n:.1%} > {max_phrase_share:.1%})"
                )
    return warnings, stats


def validate_dataset(
    records: List[Dict[str, Any]],
    config: Dict[str, Any],
    root_dir: Path,
    check_sft_leakage: bool = True,
    check_field_order: bool = False,
) -> Dict[str, Any]:
    """Validate an entire dataset across Gates 1-5."""
    valid_rows: List[Dict[str, Any]] = []
    failed_rows: List[Dict[str, Any]] = []
    opener_counts: Counter[str] = Counter()
    edit_pair_counts: Counter[str] = Counter()

    sim_thresh = float(config["validation"]["near_duplicate_similarity"])
    internal_texts: List[str] = []
    internal_index_items: List[Tuple[int, str]] = []

    for row in records:
        ok, reasons, metrics = validate_sample(row, config, check_field_order=check_field_order)
        if ok:
            raw_toks = tokenize_words(row["raw_asr"])
            if len(raw_toks) >= 3:
                opener_counts[" ".join(raw_toks[:3])] += 1
            for pair in metrics.get("edit_pairs", []):
                edit_pair_counts[pair] += 1
            internal_index_items.append((row["index"], row["refined_text"]))
            valid_rows.append(row)
        else:
            failed = dict(row)
            failed["failure_reasons"] = reasons
            failed_rows.append(failed)

    # Gate 2: Corpus phrase bias cap + internal near-duplicates
    corpus_warnings: List[str] = []
    n_valid = len(valid_rows)
    max_phrase_share = float(config["validation"]["max_single_phrase_share"])

    if n_valid >= 40:
        if opener_counts:
            top_opener, op_cnt = opener_counts.most_common(1)[0]
            if op_cnt / n_valid > max_phrase_share:
                corpus_warnings.append(
                    f"Gate 2 opener '{top_opener}' repeats {op_cnt}/{n_valid} ({op_cnt/n_valid:.1%} > {max_phrase_share:.1%})"
                )
        total_pairs = sum(edit_pair_counts.values())
        if total_pairs >= 40:
            top_pair, pair_cnt = edit_pair_counts.most_common(1)[0]
            if pair_cnt / total_pairs > max_phrase_share:
                corpus_warnings.append(
                    f"Gate 2 edit rule '{top_pair}' share {pair_cnt}/{total_pairs} ({pair_cnt/total_pairs:.1%} > {max_phrase_share:.1%})"
                )

    # Check internal near-duplicates cleanly with DedupIndex built incrementally
    near_dups: List[Tuple[int, int, float]] = []
    seen_norms: Set[str] = set()
    dup_tokens: Dict[str, List[Tuple[int, str, Set[str]]]] = defaultdict(list)
    for idx, ref_text in internal_index_items:
        norm = normalize_text(ref_text)
        if norm in seen_norms:
            near_dups.append((idx, idx, 1.0))
            continue
        seen_norms.add(norm)
        toks = set(tokenize_words(norm))
        cand_ids: Set[int] = set()
        for t in toks:
            if len(t) >= 5:
                for prev_idx, prev_norm, prev_toks in dup_tokens.get(t, ()):
                    if prev_idx in cand_ids:
                        continue
                    cand_ids.add(prev_idx)
                    jacc = len(toks & prev_toks) / max(1, len(toks | prev_toks))
                    if jacc >= 0.55:
                        sim = difflib.SequenceMatcher(None, norm, prev_norm, autojunk=False).ratio()
                        if sim >= sim_thresh:
                            near_dups.append((prev_idx, idx, round(sim, 3)))
        anchor_toks = sorted(t for t in toks if len(t) >= 5)[:5]
        for t in anchor_toks:
            dup_tokens[t].append((idx, norm, toks))

    if near_dups:
        corpus_warnings.append(f"Gate 2 internal near-duplicates found: {near_dups[:5]}")

    # Gate 4: Coverage & Balance
    balance_warnings, balance_stats = _check_balance(valid_rows, config)
    corpus_warnings.extend(balance_warnings)

    # Gate 5: SFT Leakage Check across all candidate records
    sft_collisions: List[Tuple[Any, float]] = []
    if check_sft_leakage and records:
        dedup_idx = load_sft_dedup_index(root_dir, config)
        for row in records:
            ref_val = row.get("refined_text", "") if isinstance(row, dict) else ""
            if not isinstance(ref_val, str) or not ref_val:
                continue
            hit = dedup_idx.find_match(ref_val, threshold=sim_thresh)
            if hit:
                sft_collisions.append((row.get("index"), hit[1]))
        if sft_collisions:
            corpus_warnings.append(f"Gate 5 SFT leakage collisions: {sft_collisions[:5]}")

    passed_all = (len(failed_rows) == 0) and (len(corpus_warnings) == 0)
    return {
        "passed": passed_all,
        "total": len(records),
        "valid_count": len(valid_rows),
        "failed_count": len(failed_rows),
        "pass_rate": round(len(valid_rows) / max(1, len(records)), 4),
        "corpus_warnings": corpus_warnings,
        "balance": balance_stats,
        "failed_samples": [
            {"index": r.get("index"), "reasons": r["failure_reasons"]} for r in failed_rows[:20]
        ],
    }


def load_records(path: Path) -> List[Dict[str, Any]]:
    """Load either JSON list or JSONL records preserving key order."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".jsonl":
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    data = json.loads(text)
    if isinstance(data, dict) and "records" in data:
        return data["records"]
    if not isinstance(data, list):
        raise ValueError(f"Expected JSON list in {path}")
    return data


def audit_gold_calibration(root_dir: Path, config: Dict[str, Any]) -> Dict[str, Any]:
    """Verify all gold rows in gold_calibration.jsonl pass and all rejected rows fail."""
    gold_path = root_dir / config["paths"]["gold_calibration"]
    rows = load_records(gold_path)
    gold = [r for r in rows if r.get("record_type") == "gold"]
    rejected = [r for r in rows if r.get("record_type") == "rejected_anti_example"]

    gold_report = validate_dataset(gold, config, root_dir, check_sft_leakage=True, check_field_order=True)
    rej_results = []
    unexpected_pass = []
    for r in rejected:
        ok, reasons, _ = validate_sample(r, config, check_field_order=True)
        rej_results.append({"index": r.get("index"), "rejected": not ok, "reasons": reasons})
        if ok:
            unexpected_pass.append(r.get("index"))

    overall_ok = gold_report["passed"] and (len(unexpected_pass) == 0)
    return {
        "passed": overall_ok,
        "gold_total": len(gold),
        "gold_passed": gold_report["valid_count"],
        "gold_warnings": gold_report["corpus_warnings"],
        "gold_failed": gold_report["failed_samples"],
        "rejected_total": len(rejected),
        "rejected_caught": len(rejected) - len(unexpected_pass),
        "unexpected_pass_indices": unexpected_pass,
    }


def _suggest_action(reason: str) -> str:
    """Map a raw gate message to a concrete repair instruction."""
    r = reason.lower()
    if "word count" in r:
        return "Add or remove words to enter the tier word-count range."
    if "distortion" in r:
        return "Add or remove realistic errors to reach the difficulty distortion range."
    if "max_clean_run" in r:
        return "Insert a realistic error inside the longest clean run."
    if "core_errors" in r:
        return "Add or remove core errors to reach the allowed count."
    if "category_counts" in r:
        return "Produce exactly the planned per-category error counts."
    if "used categories" in r:
        return "Use exactly the planned category set."
    if "used subtypes" in r:
        return "Use exactly the planned acoustic subtypes."
    if "clean_span" in r or "noisy_span" in r:
        return "Make each declared span appear verbatim in the correct field."
    if "truncation" in r:
        return "Replace chopped stems with valid real-word phonetic respellings."
    if "lazy" in r:
        return "Use phonetic respellings, not space-only splits."
    if "markdown" in r:
        return "Remove Markdown tokens from raw_asr."
    return "Revise the sample to satisfy this gate."


def build_feedback(reasons: List[str]) -> Dict[str, Any]:
    """Turn raw validator messages into structured, actionable feedback."""
    issues: List[Dict[str, Any]] = []
    for reason in reasons:
        issue: Dict[str, Any] = {"reason": reason, "action": _suggest_action(reason)}
        m = re.search(r"word count (\d+) outside (\w+) \[(\d+), (\d+)\]", reason)
        if m:
            issue.update(measured=int(m.group(1)), target=[int(m.group(3)), int(m.group(4))])
        m = re.search(r"distortion ([\d.]+) outside (\w+) \[([\d.]+), ([\d.]+)\]", reason)
        if m:
            issue.update(
                measured=float(m.group(1)), target=[float(m.group(3)), float(m.group(4))]
            )
        m = re.search(r"max_clean_run (\d+) > (\d+)", reason)
        if m:
            issue.update(measured=int(m.group(1)), target=f"<= {m.group(2)}")
        m = re.search(r"core_errors (\d+) outside \[(\d+), (\d+)\]", reason)
        if m:
            issue.update(measured=int(m.group(1)), target=[int(m.group(2)), int(m.group(3))])
        m = re.search(r"category_counts (\{.*\}) != planned (\{.*\})", reason)
        if m:
            issue.update(measured=m.group(1), target=m.group(2))
        issues.append(issue)
    return {"issues": issues}


def merge_and_split_batch(
    batch_path: Path,
    merge_passed_path: Optional[Path],
    split_failed_path: Optional[Path],
    config: Dict[str, Any],
    root_dir: Path,
) -> Dict[str, Any]:
    """Validate batch file, merge passed records by index into master JSONL, queue failed for retry."""
    batch_records = load_records(batch_path)
    dedup_idx = load_sft_dedup_index(root_dir, config)
    sim_thresh = float(config["validation"]["near_duplicate_similarity"])
    max_attempts = int(config["generation"].get("max_attempts_per_index", 3))

    old_queue: Dict[int, Dict[str, Any]] = {}
    if split_failed_path and split_failed_path.exists():
        for row in json.loads(split_failed_path.read_text(encoding="utf-8")):
            old_queue[int(row["index"])] = row

    passed: List[Dict[str, Any]] = []
    failed: List[Dict[str, Any]] = []

    for rec in batch_records:
        ok, reasons, _ = validate_sample(rec, config, check_field_order=True)
        if ok:
            hit = dedup_idx.find_match(rec["refined_text"], threshold=sim_thresh)
            if hit:
                ok = False
                reasons.append(f"Gate 5 SFT collision (sim={hit[1]})")
        if ok:
            passed.append(rec)
        else:
            prev = old_queue.get(int(rec["index"]), {})
            attempt = int(prev.get("attempt_count", 0)) + 1
            history = list(prev.get("feedback", {}).get("history", []))
            history.append(f"attempt {attempt}: " + "; ".join(reasons))
            feedback = build_feedback(reasons)
            feedback["history"] = history
            traj = rec.get("trajectory", {})
            bad = dict(rec)
            bad["failure_reasons"] = reasons
            bad["attempt_count"] = attempt
            bad["cell_id"] = (
                f"{traj.get('length_tier')}|{traj.get('difficulty')}|"
                f"{str(traj.get('domain', '')).split(':')[0]}"
            )
            bad["feedback"] = feedback
            if attempt >= max_attempts:
                bad["needs_replan"] = True
            failed.append(bad)

    if merge_passed_path and passed:
        existing: Dict[int, Dict[str, Any]] = {}
        if merge_passed_path.exists():
            for row in load_records(merge_passed_path):
                existing[int(row["index"])] = row
        for row in passed:
            existing[int(row["index"])] = row
        ordered = [existing[k] for k in sorted(existing)]
        merge_passed_path.parent.mkdir(parents=True, exist_ok=True)
        with merge_passed_path.open("w", encoding="utf-8") as f:
            for row in ordered:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")

    if split_failed_path:
        passed_ids = {int(r["index"]) for r in passed}
        queue: Dict[int, Dict[str, Any]] = {}
        for rid, row in old_queue.items():
            if rid not in passed_ids:
                queue[rid] = row
        for row in failed:
            queue[int(row["index"])] = row
        split_failed_path.parent.mkdir(parents=True, exist_ok=True)
        out_list = [queue[k] for k in sorted(queue)]
        split_failed_path.write_text(
            json.dumps(out_list, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    return {
        "batch_total": len(batch_records),
        "passed_count": len(passed),
        "failed_count": len(failed),
        "pass_rate": round(len(passed) / max(1, len(batch_records)), 4),
        "needs_replan_count": sum(1 for r in failed if r.get("needs_replan")),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="6-gate validator for GRPO raw_asr dataset")
    parser.add_argument("filepath", nargs="?", type=Path, help="Scratch JSON/JSONL file to validate")
    parser.add_argument("--config", type=Path, default=None, help="Path to config.json")
    parser.add_argument("--gold", action="store_true", help="Audit gold_calibration.jsonl")
    parser.add_argument("--merge-passed", type=Path, default=None, help="JSONL file to merge passing records into")
    parser.add_argument("--split-failed", type=Path, default=None, help="JSON file to store failing records for retry")
    args = parser.parse_args()

    root_dir, config = load_config(args.config)

    if args.gold:
        report = audit_gold_calibration(root_dir, config)
        print(json.dumps(report, indent=2, ensure_ascii=False))
        raise SystemExit(0 if report["passed"] else 1)

    if not args.filepath:
        parser.error("Provide a filepath or pass --gold")

    if args.merge_passed or args.split_failed:
        summary = merge_and_split_batch(
            args.filepath, args.merge_passed, args.split_failed, config, root_dir
        )
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return

    records = load_records(args.filepath)
    report = validate_dataset(records, config, root_dir, check_sft_leakage=True, check_field_order=False)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if not report["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
