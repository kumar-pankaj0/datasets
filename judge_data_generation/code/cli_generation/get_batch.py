#!/usr/bin/env python3
"""Pull one unfinished 5-row batch from plan.json for Pass 1 (raw) or Pass 2 (refined).

Safe for parallel agents via either:
  1. Fixed batch ranges (simplest):  python3 get_batch.py --pass raw --start 1 --end 100
  2. Atomic lock files (no ranges):  python3 get_batch.py --pass raw --claim
  3. Exact batch number:             python3 get_batch.py --pass raw --batch 1
"""

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PLAN_PATH = ROOT / "plan.json"
NOISE_PATH = ROOT / "noise.json"
FAILURE_PATH = ROOT / "failure.json"
RAW_DIR = ROOT / "outputs" / "raw"
REFINED_DIR = ROOT / "outputs" / "refined"
LOCK_DIR = ROOT / "locks"


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def batch_output_path(phase: str, batch_num: int) -> Path:
    folder = RAW_DIR if phase == "raw" else REFINED_DIR
    return folder / f"batch_{batch_num:04d}.jsonl"


def batch_lock_path(phase: str, batch_num: int) -> Path:
    return LOCK_DIR / f"{phase}_batch_{batch_num:04d}.lock"


def try_claim_lock(phase: str, batch_num: int) -> bool:
    LOCK_DIR.mkdir(parents=True, exist_ok=True)
    lock_file = batch_lock_path(phase, batch_num)
    try:
        fd = os.open(str(lock_file), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, f"pid={os.getpid()}\n".encode("utf-8"))
        os.close(fd)
        return True
    except FileExistsError:
        return False


def load_raw_map(batch_num: int) -> dict[str, str]:
    raw_file = batch_output_path("raw", batch_num)
    if not raw_file.exists():
        return {}
    mapping: dict[str, str] = {}
    for line in raw_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        obj = json.loads(line)
        if "raw_asr" in obj:
            mapping[obj["row_id"]] = obj["raw_asr"].strip()
        elif "sentences" in obj:
            mapping[obj["row_id"]] = " ".join(
                s.strip() for s in obj["sentences"] if s.strip()
            )
    return mapping


def get_failure_instruction(failure_map: dict[str, dict], row: dict) -> str | None:
    fid = row.get("failure")
    if not fid or fid not in failure_map:
        return None
    entry = failure_map[fid]
    dim = entry["dimension"]
    target_score = str(row["scores"][dim])
    instructions = entry.get("instructions", {})
    if target_score in instructions:
        return instructions[target_score]
    # Fallback to closest available score key if exact key is absent
    for k in sorted(instructions.keys(), key=int):
        return instructions[k]
    return None


def pick_batch(batches: list[dict], args: argparse.Namespace) -> dict | None:
    """allocate batch from start to end batch index
    if start = 3
        end= 5
    1,2,[3,4,5],6 --> [3,4,5] will allocated
    """
    if args.batch is not None:
        for b in batches:
            if b["batch_num"] == args.batch:
                return b
        sys.exit(f"ERROR: batch {args.batch} not found in plan.json")

    start = args.start if args.start is not None else 1
    end = args.end if args.end is not None else len(batches)

    for b in batches:
        num = b["batch_num"]
        if not (start <= num <= end):
            continue
        if batch_output_path(args.phase, num).exists():
            continue
        if args.phase == "refined" and not batch_output_path("raw", num).exists():
            continue
        if args.claim:
            if not try_claim_lock(args.phase, num):
                continue
        return b
    return None


def render_raw_batch(batch: dict, noise_map: dict[str, str]) -> dict:
    """

    noise_map is noise gen rule by id.
    so when row is clean -> no noise allocated
    if row is_clean is false. from noise id get gen rule.

    """
    rows_out = []
    for r in batch["rows"]:
        item = {
            "row_id": r["row_id"],
            "domain": r["domain"],
            "scenario": r["scenario"],
            "length_bucket": r["length_bucket"],
            "sentence_range": r["sentence_range"],
            "clean": r["clean"],
            "error_count": 0 if r["clean"] else r["error_count"],
            "noise_rules": []
            if r["clean"]
            else [noise_map[nid] for nid in r["noises"] if nid in noise_map],
        }
        # extra trap ( instruction / failure ) in raw-asr phase .
        # so refined-text and raw-asr aligned
        if r.get("required_trap"):
            item["extra_rule"] = r["required_trap"]
        rows_out.append(item)
    return {
        "phase": "raw",
        "batch_num": batch["batch_num"],
        "batch_id": batch["batch_id"],
        "output_file": str(
            batch_output_path("raw", batch["batch_num"]).relative_to(ROOT)
        ),
        "check_command": f"python3 check_output.py --pass raw --batch {batch['batch_num']}",
        "rows": rows_out,
    }


def render_refined_batch(batch: dict, failure_map: dict[str, dict]) -> dict:
    # path to raw-asr json file where have raw-asr ( output of phase 1 )
    raw_map = load_raw_map(batch["batch_num"])
    if not raw_map:
        sys.exit(
            f"ERROR: Pass 1 file outputs/raw/batch_{batch['batch_num']:04d}.jsonl is missing. "
            "Finish Pass 1 for this batch first."
        )
    rows_out = []
    for r in batch["rows"]:
        rid = r["row_id"]
        if rid not in raw_map:
            sys.exit(
                f"ERROR: row_id {rid} missing from outputs/raw/batch_{batch['batch_num']:04d}.jsonl"
            )
        item = {
            "row_id": rid,
            "raw_asr": raw_map[rid],
            "clean": r["clean"],
            "target_scores": r["scores"],
        }
        order = get_failure_instruction(failure_map, r)
        if order:
            item["extra_mistake_order"] = order
        rows_out.append(item)
    return {
        "phase": "refined",
        "batch_num": batch["batch_num"],
        "batch_id": batch["batch_id"],
        "output_file": str(
            batch_output_path("refined", batch["batch_num"]).relative_to(ROOT)
        ),
        "check_command": f"python3 check_output.py --pass refined --batch {batch['batch_num']}",
        "rows": rows_out,
    }


def main() -> None:
    """
    1. allocate batchs
    2. get noise or failure according phase ( raw-asr generation phase / refined-text generation phase)
    3. build payload including all information about row ( its noise and filure insturction ..etc)
    4. print as a json object for cli-agent / another service

    """
    parser = argparse.ArgumentParser(
        description="Pull the next unfinished 5-row batch."
    )
    parser.add_argument(
        "--pass", dest="phase", required=True, choices=["raw", "refined"]
    )
    parser.add_argument(
        "--batch", type=int, default=None, help="Exact batch number (1-based)"
    )
    parser.add_argument(
        "--start", type=int, default=None, help="First batch number in agent range"
    )
    parser.add_argument(
        "--end", type=int, default=None, help="Last batch number in agent range"
    )
    parser.add_argument(
        "--claim", action="store_true", help="Atomically claim next unlocked batch"
    )
    args = parser.parse_args()

    plan = load_json(PLAN_PATH)
    batch = pick_batch(plan["batches"], args)
    if batch is None:
        print("DONE")
        return

    # bulid each row plan . including noise gen_rule and failure insturction
    # build a playload which ahve all the row as a dict inside all information about batch rows.
    # then print as a json object to cli-agnet/another service
    if args.phase == "raw":
        noise_doc = load_json(NOISE_PATH)
        noise_map = {n["id"]: n["gen_rule"] for n in noise_doc["noises"]}
        payload = render_raw_batch(batch, noise_map)
    else:
        failure_doc = load_json(FAILURE_PATH)
        failure_map = {f["id"]: f for f in failure_doc["failures"]}
        payload = render_refined_batch(batch, failure_map)

    print(json.dumps(payload, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
