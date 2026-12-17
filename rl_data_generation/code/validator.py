"""Logic validation helpers for RL raw_asr samples and model outputs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

SENTENCE_LIMITS: dict[str, tuple[int, int]] = {
    "short": (1, 2),
    "medium": (2, 5),
    "long": (6, 10),
}
FORBIDDEN_MARKDOWN = ("`", "**", "#", "\n\n")


def validate_sample(record: dict[str, Any]) -> tuple[bool, list[str]]:
    """Validate one sample record using sentence-count and format rules:

    - Read size, difficulty, and expected sentence count from record or legacy trajectory.
    - Check that sentences is a non-empty list of strings matching the expected count or size range.
    - If sentences is missing, fall back to checking a non-empty raw_asr string.
    - Check that the text has no Markdown symbols or bullet markers.
    - If difficulty is clean, check that the text has no sound tags or cut-off endings.
    """
    reasons: list[str] = []
    traj = record.get("trajectory") or {}
    size_name = record.get("size") or traj.get("length_tier")
    difficulty = record.get("difficulty") or traj.get("difficulty")

    if "sentences" in record:
        sentences = record.get("sentences")
        if not isinstance(sentences, list) or not all(
            isinstance(s, str) and s.strip() for s in sentences
        ):
            return False, ["Missing or invalid non-empty sentences list."]
        clean_sentences = [s.strip() for s in sentences]
        expected_count = record.get("sentence_count") or traj.get("sentence_count")
        if expected_count is not None:
            if len(clean_sentences) != int(expected_count):
                reasons.append(
                    f"Sentence count {len(clean_sentences)} != expected {int(expected_count)}."
                )
        elif size_name in SENTENCE_LIMITS:
            min_s, max_s = SENTENCE_LIMITS[size_name]
            if not (min_s <= len(clean_sentences) <= max_s):
                reasons.append(
                    f"Sentence count {len(clean_sentences)} outside {size_name} [{min_s}, {max_s}]."
                )
        raw_asr = " ".join(clean_sentences)
    else:
        raw_asr = record.get("raw_asr")
        if not isinstance(raw_asr, str) or not raw_asr.strip():
            return False, ["Missing or empty raw_asr string."]

    stripped = raw_asr.strip()
    for token in FORBIDDEN_MARKDOWN:
        if token in raw_asr:
            reasons.append(f"Forbidden markdown token {token!r} in raw_asr.")
    if stripped.startswith("- "):
        reasons.append("Forbidden markdown bullet '- ' in raw_asr.")

    if difficulty == "clean":
        if "[" in raw_asr and "]" in raw_asr:
            reasons.append("Clean sample must not contain bracketed sound tags.")
        if stripped.endswith("-") or stripped.endswith("..."):
            reasons.append("Clean sample must not end with a cut-off.")

    return len(reasons) == 0, reasons


def _check_one_sample(
    result: dict[str, str | None],
    sample: dict[str, Any],
) -> tuple[dict[str, Any] | None, str]:
    """Check one model answer against sample using these steps:

    - Return an error if result has an API error, cut-off finish reason, or empty output.
    - Parse output as JSON and check that index matches sample index.
    - Build a check record and run validate_sample for sentence count and format rules.
    - Join the sentences with spaces into raw_asr and return the valid record.
    """
    output = (result.get("output") or "").strip()

    if result.get("error"):
        return None, str(result["error"])
    if result.get("finish_reason") == "length" or not output:
        return None, "Empty or cut-off output."

    try:
        data = json.loads(output)
    except json.JSONDecodeError as err:
        return None, f"Invalid JSON: {err}"

    if not isinstance(data, dict) or data.get("index") != sample["index"]:
        got_index = data.get("index") if isinstance(data, dict) else None
        return None, f"Expected index {sample['index']}, got {got_index}."

    candidate = {
        "index": sample["index"],
        "size": sample["size"],
        "sentence_count": sample["sentence_count"],
        "difficulty": sample["difficulty"],
        "sentences": data.get("sentences"),
    }
    ok, reasons = validate_sample(candidate)
    if not ok:
        return None, "; ".join(reasons)

    clean_sentences = [sentence.strip() for sentence in data["sentences"]]
    return {
        "index": sample["index"],
        "size": sample["size"],
        "sentence_count": sample["sentence_count"],
        "difficulty": sample["difficulty"],
        "category": sample["category"],
        "domain": sample["domain"],
        "scenario": sample["scenario"],
        "raw_asr": " ".join(clean_sentences),
    }, ""


def validate_samples(
    results: list[dict[str, str | None]],
    batch: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Check each model answer in batch using these steps:

    - Loop over each result and sample pair in results and batch.
    - Call _check_one_sample to get either a valid record or an error reason.
    - Add valid records to passed and failed items to failed.
    - Return passed and failed lists.
    """
    passed: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []

    for result, sample in zip(results, batch):
        record, reason = _check_one_sample(result, sample)
        if record is not None:
            passed.append(record)
        else:
            failed.append({"index": sample["index"], "reason": reason})

    return passed, failed


def validate_dataset(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Validate all records in a saved dataset file and return summary counts."""
    valid_count = 0
    failed_samples: list[dict[str, Any]] = []

    for row in records:
        ok, reasons = validate_sample(row)
        if ok:
            valid_count += 1
        else:
            failed_samples.append({"index": row.get("index"), "reasons": reasons})

    return {
        "passed": len(failed_samples) == 0,
        "total": len(records),
        "valid_count": valid_count,
        "failed_count": len(failed_samples),
        "failed_samples": failed_samples[:20],
    }


def load_records(path: Path) -> list[dict[str, Any]]:
    """Load records from a JSON list or JSONL file."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".jsonl":
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    data = json.loads(text)
    if not isinstance(data, list):
        raise ValueError(f"Expected JSON list in {path}")
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate RL raw_asr JSON or JSONL records.")
    parser.add_argument("filepath", type=Path, help="Path to JSON or JSONL file to validate.")
    args = parser.parse_args()

    records = load_records(args.filepath)
    report = validate_dataset(records)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if not report["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
