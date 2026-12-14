#!/usr/bin/env python3
"""Validate one batch or all saved batches against plan.json."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PLAN_PATH = ROOT / "plan.json"
RAW_DIR = ROOT / "outputs" / "raw"
REFINED_DIR = ROOT / "outputs" / "refined"
LOCK_DIR = ROOT / "locks"


def load_plan_by_num() -> dict[int, dict]:
    plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
    return {b["batch_num"]: b for b in plan["batches"]}


def parse_jsonl(path: Path) -> tuple[list[dict], list[str]]:
    errors: list[str] = []
    rows: list[dict] = []
    if not path.exists():
        return [], [f"File not found: {path.relative_to(ROOT)}"]
    for idx, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"Line {idx}: invalid JSON ({exc})")
            continue
        if not isinstance(obj, dict):
            errors.append(f"Line {idx}: JSON value is not an object")
            continue
        rows.append(obj)
    return rows, errors


def check_raw_batch(batch_plan: dict, path: Path) -> list[str]:
    rows, errors = parse_jsonl(path)
    if errors:
        return errors

    plan_by_id = {r["row_id"]: r for r in batch_plan["rows"]}
    seen: set[str] = set()

    for idx, row in enumerate(rows, start=1):
        if set(row.keys()) != {"row_id", "sentences"}:
            errors.append(f"Row {idx}: must have exactly row_id and sentences keys")
            continue
        rid = row["row_id"]
        if rid not in plan_by_id:
            errors.append(f"Row {idx}: unknown row_id {rid!r}")
            continue
        if rid in seen:
            errors.append(f"Row {idx}: duplicate row_id {rid!r}")
            continue
        seen.add(rid)

        sentences = row["sentences"]
        if not isinstance(sentences, list) or not sentences:
            errors.append(f"{rid}: sentences must be a non-empty list")
            continue

        lo, hi = plan_by_id[rid]["sentence_range"]
        if not (lo <= len(sentences) <= hi):
            errors.append(f"{rid}: got {len(sentences)} sentences, expected {lo}-{hi}")

        for s_idx, sent in enumerate(sentences, start=1):
            if not isinstance(sent, str) or not sent.strip():
                errors.append(f"{rid}: sentence {s_idx} is empty")
                continue
            if sent != sent.lower():
                errors.append(f"{rid}: sentence {s_idx} must be lowercase")
            if "`" in sent:
                errors.append(f"{rid}: sentence {s_idx} contains backticks")
            if "|" in sent:
                errors.append(f"{rid}: sentence {s_idx} contains pipe symbol")
            if "?" in sent or "!" in sent:
                errors.append(f"{rid}: sentence {s_idx} contains ? or !")

    missing = [rid for rid in plan_by_id if rid not in seen]
    if missing:
        errors.append(f"Missing row_id(s): {', '.join(missing)}")
    return errors


def check_refined_batch(batch_plan: dict, path: Path) -> list[str]:
    rows, errors = parse_jsonl(path)
    if errors:
        return errors

    plan_by_id = {r["row_id"]: r for r in batch_plan["rows"]}
    seen: set[str] = set()

    for idx, row in enumerate(rows, start=1):
        if set(row.keys()) != {"row_id", "refined_text"}:
            errors.append(f"Row {idx}: must have exactly row_id and refined_text keys")
            continue
        rid = row["row_id"]
        if rid not in plan_by_id:
            errors.append(f"Row {idx}: unknown row_id {rid!r}")
            continue
        if rid in seen:
            errors.append(f"Row {idx}: duplicate row_id {rid!r}")
            continue
        seen.add(rid)

        text = row["refined_text"]
        if not isinstance(text, str) or not text.strip():
            errors.append(f"{rid}: refined_text is empty")

    missing = [rid for rid in plan_by_id if rid not in seen]
    if missing:
        errors.append(f"Missing row_id(s): {', '.join(missing)}")
    return errors


def remove_lock(phase: str, batch_num: int) -> None:
    lock_file = LOCK_DIR / f"{phase}_batch_{batch_num:04d}.lock"
    if lock_file.exists():
        lock_file.unlink()


def check_all(plans: dict[int, dict]) -> None:
    total_batches = len(plans)
    raw_ok, raw_bad = 0, 0
    ref_ok, ref_bad = 0, 0

    for num, bplan in sorted(plans.items()):
        rpath = RAW_DIR / f"batch_{num:04d}.jsonl"
        if rpath.exists():
            errs = check_raw_batch(bplan, rpath)
            if errs:
                raw_bad += 1
                print(f"FAIL raw batch {num:04d}: {errs[0]}")
            else:
                raw_ok += 1

        fpath = REFINED_DIR / f"batch_{num:04d}.jsonl"
        if fpath.exists():
            errs = check_refined_batch(bplan, fpath)
            if errs:
                ref_bad += 1
                print(f"FAIL refined batch {num:04d}: {errs[0]}")
            else:
                ref_ok += 1

    print(f"Pass 1 (raw):     {raw_ok}/{total_batches} valid batches ({raw_ok * 5} rows), {raw_bad} failed")
    print(f"Pass 2 (refined): {ref_ok}/{total_batches} valid batches ({ref_ok * 5} rows), {ref_bad} failed")
    if raw_bad or ref_bad:
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate generated batch files.")
    parser.add_argument("--pass", dest="phase", choices=["raw", "refined"])
    parser.add_argument("--batch", type=int, default=None, help="Batch number to validate")
    parser.add_argument("--all", action="store_true", help="Check all saved batches")
    args = parser.parse_args()

    plans = load_plan_by_num()

    if args.all:
        check_all(plans)
        return

    if not args.phase or args.batch is None:
        sys.exit("ERROR: provide --pass <raw|refined> --batch <N>, or --all")

    if args.batch not in plans:
        sys.exit(f"ERROR: batch {args.batch} not in plan.json")

    folder = RAW_DIR if args.phase == "raw" else REFINED_DIR
    path = folder / f"batch_{args.batch:04d}.jsonl"
    errs = (
        check_raw_batch(plans[args.batch], path)
        if args.phase == "raw"
        else check_refined_batch(plans[args.batch], path)
    )
    if errs:
        print(f"FAIL ({args.phase} batch {args.batch:04d}):")
        for e in errs:
            print(f"  - {e}")
        sys.exit(1)

    remove_lock(args.phase, args.batch)
    print(f"PASS ({args.phase} batch {args.batch:04d}, 5 rows)")


if __name__ == "__main__":
    main()
