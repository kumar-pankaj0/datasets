import json
import re
import sys
from collections import Counter
from statistics import mean


def load_dataset(path):
    """Loads either a JSON list file (.json) or a JSON Lines file (.jsonl)."""
    with open(path, "r", encoding="utf-8") as f:
        text = f.read().strip()
    if text.startswith("["):
        return json.loads(text)
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def avg_score(out):
    keys = ["faithfulness", "noise_removed", "errors_fixed", "formatting"]
    vals = [out[k] for k in keys if k in out]
    return mean(vals) if vals else 0.0


def extract_numbers(text):
    return set(re.findall(r"\d+", text))


def has_non_ascii_script(text):
    # Checks for characters outside basic Latin/punctuation (e.g., CJK, Arabic, Devanagari)
    return any(ord(ch) > 127 and ch not in "—–‘’“”…°±×÷µΩ" for ch in text)


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 audit_judge_data.py <path_to_judge_dataset.json>")
        sys.exit(1)

    path = sys.argv[1]
    data = load_dataset(path)
    total = len(data)
    print(f"=== JUDGE DATASET AUDIT ({total} rows) ===\n")

    keys = ["faithfulness", "noise_removed", "errors_fixed", "formatting"]
    score_counts = {k: Counter() for k in keys}

    clean_passthrough_scores = []
    with_backticks = []
    without_backticks = []

    categories = {
        "code_fences_triple_backtick": [],
        "length_explosion_gt_1_35x": [],
        "kept_bracket_noise_tags": [],
        "kept_phantom_outro": [],
        "foreign_script_leakage": [],
        "digit_count_mismatch": [],
        "self_correction_phrases": [],
        "very_low_overall_lt_4": [],
    }

    noise_tag_re = re.compile(
        r"\[(?:noise\vert{}blank_audio\vert{}cough\vert{}laughter\vert{}music\vert{}applause\vert{}snort\vert{}unclear\vert{}inaudible\vert{}sigh\vert{}crosstalk)\]",
        re.IGNORECASE,
    )
    outro_re = re.compile(
        r"(thanks for watching|please subscribe|hit like|see you in the next)",
        re.IGNORECASE,
    )
    self_corr_re = re.compile(
        r"\b(no wait|actually no|i mean|scratch that|sorry make that)\b", re.IGNORECASE
    )

    for row in data:
        inp = row.get("input", {})
        out = row.get("output", {})
        raw = str(inp.get("raw_asr", ""))
        ref = str(inp.get("refined_text", ""))

        for k in keys:
            if k in out:
                score_counts[k][out[k]] += 1

        overall = avg_score(out)
        fmt = out.get("formatting", 0)
        faith = out.get("faithfulness", 0)

        # 1. Clean pass-through check (raw already capitalized & punctuated, or nearly identical to refined)
        if raw.strip() == ref.strip() or (
            raw[:1].isupper() and raw.strip().endswith((".", "?", "!"))
        ):
            clean_passthrough_scores.append((overall, faith, fmt))

        # 2. Backtick bias check
        if "`" in ref:
            with_backticks.append((overall, fmt))
        else:
            without_backticks.append((overall, fmt))

        # 3. Negative-example coverage checks
        if "```" in ref:
            categories["code_fences_triple_backtick"].append(overall)

        raw_words = max(1, len(raw.split()))
        ref_words = len(ref.split())
        if ref_words / raw_words > 1.35 and ref_words - raw_words >= 5:
            categories["length_explosion_gt_1_35x"].append(overall)

        if noise_tag_re.search(ref):
            categories["kept_bracket_noise_tags"].append(overall)

        if outro_re.search(ref):
            categories["kept_phantom_outro"].append(overall)

        if has_non_ascii_script(ref) and not has_non_ascii_script(raw):
            categories["foreign_script_leakage"].append(overall)

        raw_nums = extract_numbers(raw)
        ref_nums = extract_numbers(ref)
        if raw_nums and raw_nums != ref_nums:
            categories["digit_count_mismatch"].append(overall)

        if self_corr_re.search(raw):
            categories["self_correction_phrases"].append(overall)

        if overall < 4.0:
            categories["very_low_overall_lt_4"].append(overall)

    print(
        "1. SCO                                                     RE DISTRIBUTIONS (value: count)"
    )
    for k in keys:
        ordered = dict(sorted(score_counts[k].items()))
        print(f"   {k:14s}: {ordered}")

    print("\n2. CLEAN PASS-THROUGH COVERAGE")
    if clean_passthrough_scores:
        print(
            f"   Count: {len(clean_passthrough_scores)} ({len(clean_passthrough_scores) / total * 100:.2f}%) | "
            f"Avg Overall: {mean(x[0] for x in clean_passthrough_scores):.2f} | "
            f"Avg Faithfulness: {mean(x[1] for x in clean_passthrough_scores):.2f} | "
            f"Avg Formatting: {mean(x[2] for x in clean_passthrough_scores):.2f}"
        )
    else:
        print("   Count: 0 (0.00%) -> MISSING!")

    print("\n3. BACKTICK BIAS CHECK")
    if with_backticks and without_backticks:
        print(
            f"   With backticks    ({len(with_backticks):5d} rows): "
            f"Avg Overall = {mean(x[0] for x in with_backticks):.2f}, "
            f"Avg Formatting = {mean(x[1] for x in with_backticks):.2f}"
        )
        print(
            f"   Without backticks ({len(without_backticks):5d} rows): "
            f"Avg Overall = {mean(x[0] for x in without_backticks):.2f}, "
            f"Avg Formatting = {mean(x[1] for x in without_backticks):.2f}"
        )

    print("\n4. CRITICAL FAILURE CATEGORY COVERAGE (count & average score)")
    for name, vals in categories.items():
        if vals:
            print(
                f"   {name:30s}: {len(vals):5d} rows ({len(vals) / total * 100:5.2f}%) | Avg Overall: {mean(vals):.2f}"
            )
        else:
            print(f"   {name:30s}:     0 rows ( 0.00%) -> MISSING!")


if __name__ == "__main__":
    main()
