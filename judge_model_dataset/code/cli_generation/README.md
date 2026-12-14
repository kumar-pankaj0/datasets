# CLI Judge Dataset Generation Kit

Self-contained 2-pass generation kit built from your repo's `taxonomy.json`, `raw_asr_noise.json`, and `refined_text_failure.json`.
Total planned dataset: **6,000 rows** split into **1,200 batches of 5 rows**.

## Files

- `plan.json` — Pre-built, globally balanced 6,000-row plan (50% medium, 25% short, 25% long; 250 clean rows; 40% failure-hint / 60% rubric-only).
- `noise.json` — 18 mechanism-only `raw_asr` noise rules.
- `failure.json` — 12 `refined_text` failure rules.
- `pass1_instruction.md` — Agent prompt for Pass 1 (`raw_asr`).
- `pass2_instruction.md` — Agent prompt for Pass 2 (`refined_text`).
- `get_batch.py` — Pulls the next unfinished 5-row batch with only the rules needed for those 5 rows.
- `check_output.py` — Checks one batch or all saved batches.
- `merge_dataset.py` — Joins completed Pass 1 + Pass 2 batches with `plan.json` into `outputs/judge_dataset.json` and runs the score audit.

## How to Run Parallel Agents

### Option A: Fixed Batch Ranges (Simplest, Zero Lock Conflicts)

Run Pass 1 first across 4 parallel agents (example for first 400 batches = 2,000 rows):

- Agent 1: Follow `pass1_instruction.md` using `python3 get_batch.py --pass raw --start 1 --end 100`
- Agent 2: Follow `pass1_instruction.md` using `python3 get_batch.py --pass raw --start 101 --end 200`
- Agent 3: Follow `pass1_instruction.md` using `python3 get_batch.py --pass raw --start 201 --end 300`
- Agent 4: Follow `pass1_instruction.md` using `python3 get_batch.py --pass raw --start 301 --end 400`

After Pass 1 finishes, run Pass 2 on the same ranges:

- Agent 1: Follow `pass2_instruction.md` using `python3 get_batch.py --pass refined --start 1 --end 100`
- Agent 2: Follow `pass2_instruction.md` using `python3 get_batch.py --pass refined --start 101 --end 200`
- Agent 3: Follow `pass2_instruction.md` using `python3 get_batch.py --pass refined --start 201 --end 300`
- Agent 4: Follow `pass2_instruction.md` using `python3 get_batch.py --pass refined --start 301 --end 400`

### Option B: Automatic Claiming (No Ranges Needed)

Launch N agents with the same prompt:
- Pass 1: Follow `pass1_instruction.md` using `python3 get_batch.py --pass raw --claim`
- Pass 2: Follow `pass2_instruction.md` using `python3 get_batch.py --pass refined --claim`

## Check Progress & Build Final Dataset

```bash
python3 check_output.py --all
python3 merge_dataset.py
```
