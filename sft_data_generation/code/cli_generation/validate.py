#!/usr/bin/env python3
"""Validate Phase 1 (raw_asr) and Phase 2 (refined_text) batch files."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_PLAN_FILE = SCRIPT_DIR / "outputs" / "plan.json"
PHASE1_DIR = SCRIPT_DIR / "outputs" / "phase1"
PHASE2_DIR = SCRIPT_DIR / "outputs" / "phase2"

TAG_RE = re.compile(r"\[[A-Za-z0-9 _-]{2,25}\]")
FILLER_START_RE = re.compile(r"^(uh|um|er)\b", re.IGNORECASE)
HEADING_RE = re.compile(r"(?m)^\s*#{1,6}\s+")


def batch_id_from_path(path: Path) -> int | None:
    m = re.match(r"batch_(\d+)\.json$", path.name)
    return int(m.group(1)) if m else None


def normalize_text(text: str) -> str:
    return " ".join(text.strip().lower().split())


def load_plan_index(plan_file: Path) -> tuple[dict[str, Any], dict[int, list[dict[str, Any]]]]:
    plan = json.loads(plan_file.read_text(encoding="utf-8"))
    by_batch: dict[int, list[dict[str, Any]]] = {}
    for r in plan["rows"]:
        by_batch.setdefault(r["batch_id"], []).append(r)
    return plan, by_batch


def validate_phase1_file(
    file_path: Path,
    by_batch: dict[int, list[dict[str, Any]]],
    seen_raw: dict[str, str],
) -> tuple[list[str], list[tuple[str, str]]]:
    errors: list[str] = []
    accepted: list[tuple[str, str]] = []
    bid = batch_id_from_path(file_path)
    if bid is None or bid not in by_batch:
        return [f"{file_path.name}: batch ID not found in plan.json."], []

    try:
        rows = json.loads(file_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [f"{file_path.name}: invalid JSON ({exc})"], []

    expected_rows = by_batch[bid]
    if not isinstance(rows, list) or len(rows) != len(expected_rows):
        return [f"{file_path.name}: expected {len(expected_rows)} items, got {len(rows) if isinstance(rows, list) else type(rows).__name__}"], []

    expected_by_id = {r["sample_id"]: r for r in expected_rows}
    seen_ids: set[str] = set()

    for idx, item in enumerate(rows):
        if not isinstance(item, dict) or set(item.keys()) != {"sample_id", "sentences"}:
            errors.append(f"{file_path.name}[{idx}]: expected exact keys ['sample_id', 'sentences'].")
            continue
        sid = item["sample_id"]
        sents = item["sentences"]
        if sid not in expected_by_id:
            errors.append(f"{file_path.name}[{idx}]: unexpected sample_id '{sid}'.")
            continue
        if sid in seen_ids:
            errors.append(f"{file_path.name}[{idx}]: duplicate sample_id '{sid}'.")
            continue
        seen_ids.add(sid)

        spec = expected_by_id[sid]
        if not isinstance(sents, list) or len(sents) != spec["sentence_count"]:
            errors.append(
                f"{file_path.name} ({sid}): expected {spec['sentence_count']} sentences, got {len(sents) if isinstance(sents, list) else 'non-list'}."
            )
            continue

        for s_idx, sent in enumerate(sents):
            if not isinstance(sent, str) or not sent.strip():
                errors.append(f"{file_path.name} ({sid})[{s_idx}]: empty sentence.")
                continue
            if "```" in sent or "|" in sent:
                errors.append(f"{file_path.name} ({sid})[{s_idx}]: forbidden Markdown fence or pipe.")
            if not spec["is_clean"]:
                if any(c.isupper() for c in sent):
                    errors.append(f"{file_path.name} ({sid})[{s_idx}]: uppercase letter found in noisy raw_asr.")
                if sent.rstrip().endswith(".") or "?" in sent or "!" in sent or "`" in sent:
                    errors.append(f"{file_path.name} ({sid})[{s_idx}]: forbidden punctuation/backtick in noisy raw_asr.")
            else:
                stripped = sent.strip()
                if stripped and stripped[0].islower():
                    errors.append(f"{file_path.name} ({sid})[{s_idx}]: clean row must start with a capital letter.")
                if stripped and stripped[-1] not in ".?!\"'":
                    errors.append(f"{file_path.name} ({sid})[{s_idx}]: clean row must end with terminal punctuation.")

        joined = " ".join(s.strip() for s in sents if isinstance(s, str))
        norm = normalize_text(joined)
        if norm in seen_raw:
            errors.append(f"{file_path.name} ({sid}): duplicate raw_asr already in {seen_raw[norm]}.")
        else:
            seen_raw[norm] = f"{file_path.name}:{sid}"
            accepted.append((sid, norm))

    return errors, accepted


def validate_phase2_file(
    file_path: Path,
    by_batch: dict[int, list[dict[str, Any]]],
    phase1_dir: Path,
) -> list[str]:
    errors: list[str] = []
    bid = batch_id_from_path(file_path)
    if bid is None or bid not in by_batch:
        return [f"{file_path.name}: batch ID not found in plan.json."]

    p1_file = phase1_dir / file_path.name
    if not p1_file.exists():
        return [f"{file_path.name}: matching Phase 1 file missing ({p1_file})."]

    try:
        rows = json.loads(file_path.read_text(encoding="utf-8"))
        p1_rows = json.loads(p1_file.read_text(encoding="utf-8"))
    except Exception as exc:
        return [f"{file_path.name}: invalid JSON ({exc})"]

    expected_rows = by_batch[bid]
    if not isinstance(rows, list) or len(rows) != len(expected_rows):
        return [f"{file_path.name}: expected {len(expected_rows)} items, got {len(rows) if isinstance(rows, list) else type(rows).__name__}"]

    spec_by_id = {r["sample_id"]: r for r in expected_rows}
    p1_by_id = {r["sample_id"]: " ".join(s.strip() for s in r["sentences"]) for r in p1_rows}
    seen_ids: set[str] = set()

    for idx, item in enumerate(rows):
        if not isinstance(item, dict) or set(item.keys()) != {"sample_id", "refined_text"}:
            errors.append(f"{file_path.name}[{idx}]: expected exact keys ['sample_id', 'refined_text'].")
            continue
        sid = item["sample_id"]
        refined = item["refined_text"]
        if sid not in spec_by_id:
            errors.append(f"{file_path.name}[{idx}]: unexpected sample_id '{sid}'.")
            continue
        if sid in seen_ids:
            errors.append(f"{file_path.name}[{idx}]: duplicate sample_id '{sid}'.")
            continue
        seen_ids.add(sid)

        if not isinstance(refined, str) or not refined.strip():
            errors.append(f"{file_path.name} ({sid}): empty refined_text.")
            continue
        if "```" in refined:
            errors.append(f"{file_path.name} ({sid}): triple-backtick code block not allowed.")
        if HEADING_RE.search(refined):
            errors.append(f"{file_path.name} ({sid}): Markdown heading not allowed.")
        if TAG_RE.search(refined):
            errors.append(f"{file_path.name} ({sid}): leftover bracketed sound tag in refined_text.")
        if FILLER_START_RE.search(refined.strip()):
            errors.append(f"{file_path.name} ({sid}): leftover hesitation filler at start of refined_text.")

        if spec_by_id[sid]["is_clean"]:
            raw_clean = p1_by_id.get(sid, "").strip()
            if refined.strip() != raw_clean:
                errors.append(
                    f"{file_path.name} ({sid}): clean passthrough row was altered in refined_text."
                )

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Phase 1 or Phase 2 SFT batches.")
    parser.add_argument("--phase", type=int, choices=[1, 2], required=True)
    parser.add_argument("--plan-file", type=Path, default=DEFAULT_PLAN_FILE)
    parser.add_argument("--phase1-dir", type=Path, default=PHASE1_DIR)
    parser.add_argument("--phase2-dir", type=Path, default=PHASE2_DIR)
    parser.add_argument("--file", type=Path, default=None)
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()

    if not args.file and not args.all:
        print("ERROR: Pass either --file <path> or --all.")
        return 1

    plan, by_batch = load_plan_index(args.plan_file)

    if args.phase == 1:
        if args.file:
            seen: dict[str, str] = {}
            for p in sorted(args.phase1_dir.glob("batch_*.json")):
                if p.resolve() == args.file.resolve():
                    continue
                try:
                    for r in json.loads(p.read_text(encoding="utf-8")):
                        raw = " ".join(s.strip() for s in r.get("sentences", []))
                        seen.setdefault(normalize_text(raw), p.name)
                except Exception:
                    continue
            errs, acc = validate_phase1_file(args.file, by_batch, seen)
            if errs:
                print(f"PHASE 1 FAILED ({args.file.name}):")
                for e in errs:
                    print(f"  - {e}")
                return 1
            print(f"PHASE 1 PASS ({args.file.name}): {len(acc)} valid rows, 0 duplicates.")
            return 0

        all_errs: list[str] = []
        seen_global: dict[str, str] = {}
        total_ok = 0
        for bid in range(1, plan["total_batches"] + 1):
            fp = args.phase1_dir / f"batch_{bid:04d}.json"
            if not fp.exists():
                all_errs.append(f"Missing Phase 1 file: {fp.name}")
                continue
            errs, acc = validate_phase1_file(fp, by_batch, seen_global)
            all_errs.extend(errs)
            for sid, norm in acc:
                seen_global[norm] = f"{fp.name}:{sid}"
            total_ok += len(acc)
        if all_errs:
            print(f"PHASE 1 FULL VALIDATION FAILED ({len(all_errs)} errors):")
            for e in all_errs[:30]:
                print(f"  - {e}")
            return 1
        print(f"PHASE 1 ALL PASS: {plan['total_batches']} batches, {total_ok} unique raw_asr rows.")
        return 0

    # Phase 2
    if args.file:
        errs = validate_phase2_file(args.file, by_batch, args.phase1_dir)
        if errs:
            print(f"PHASE 2 FAILED ({args.file.name}):")
            for e in errs:
                print(f"  - {e}")
            return 1
        print(f"PHASE 2 PASS ({args.file.name}).")
        return 0

    all_errs = []
    for bid in range(1, plan["total_batches"] + 1):
        fp = args.phase2_dir / f"batch_{bid:04d}.json"
        if not fp.exists():
            all_errs.append(f"Missing Phase 2 file: {fp.name}")
            continue
        all_errs.extend(validate_phase2_file(fp, by_batch, args.phase1_dir))
    if all_errs:
        print(f"PHASE 2 FULL VALIDATION FAILED ({len(all_errs)} errors):")
        for e in all_errs[:30]:
            print(f"  - {e}")
        return 1
    print(f"PHASE 2 ALL PASS: {plan['total_batches']} batches, {plan['total_rows']} refined_text rows.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
