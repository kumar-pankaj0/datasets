# GRPO `raw_asr` Dataset Generation Runbook

Reproducible loop from planning to validated export (`2,000` samples).

## 1. Verify Gold Calibration & Unit Tests

```bash
python3 code/validator.py --gold
python3 -m unittest discover -s scripts -v
```

Both commands must report `passed: true` / `OK` before generating batches.

## 2. Generate Stratified Trajectory Plan

```bash
python3 taxonomy/taxonomy_generation.py --count 2000 --batch-size 10 --seed 42
```

Creates `scratch/trajectory_plan.json` with `200` pre-balanced batches. Every
non-clean item now carries explicit `category_counts` (exact errors per
category) and categories are allocated independently of difficulty and length,
so hard/short samples are not forced to be acoustic.

Verify the plan before generating:

```bash
python3 taxonomy/taxonomy_generation.py --count 2000 --batch-size 10 --seed 42
```

The printed `categories` summary must show Category 1 near `26%` of non-clean
errors, not the old `53%`.

## 3. Pilot Batch -> Validate -> Scale

1. Run the generator workflow on the pilot slice (first `2–3` batches = `20–30` items) with `3` dynamically sampled gold shots from `data/gold_calibration.jsonl` and worker rules in `.agents/skills/grpo-asr-generator/SKILL.md`. Honor `category_counts` exactly.
2. Merge passed rows and isolate any failures:
   ```bash
   python3 code/validator.py scratch/batches/batch_0000_output.json \
     --merge-passed scratch/verified_records.jsonl \
     --split-failed data/left_samples.json
   ```
3. Inspect the returned `pass_rate`, `failed_count`, and `needs_replan_count` before fanning out across all `200` batches.

## 4. Full-Scale Generation & Immediate Merge

1. Fan out remaining planned batches and validate every completed batch immediately with `merge_and_split_batch` (the `--merge-passed/--split-failed` path).
2. Each failed record now stores `attempt_count`, `cell_id`, structured `feedback`, and `feedback.history`. Use them in the next generation round.

## 5. Feedback Retry Loop (max 3 attempts per index)

1. Read `data/left_samples.json`. For each failed item, the generator must:
   - read `feedback.issues[].action` and `feedback.history`;
   - start from the previous failed `raw_asr` and do a **targeted edit** of only the failing spans;
   - keep every part that already passed.
2. Merge the retry batch with the same validator command. The queue keeps the
   attempt history and increments `attempt_count`.
3. When `attempt_count >= 3`, the record is flagged `needs_replan: true`. Do not
   feed it back unchanged.

## 6. Re-Plan Stuck Indices

When any record has `needs_replan: true`:

```bash
python3 taxonomy/taxonomy_generation.py --replan data/left_samples.json \
  --out scratch/replan_plan.json --seed 42
```

This preserves each failed index and its length/difficulty cell but draws a
fresh, feasible `category_counts` / `error_mix` / `acoustic_subtypes` recipe.
Generate those indices from `scratch/replan_plan.json`, then merge again.

Repeat steps 5–6 until `data/left_samples.json` is `[]`.

## 7. Final Validation, Spot Check & Export

1. Run final full-dataset validation across Gates `1–5`:
   ```bash
   python3 code/validator.py scratch/verified_records.jsonl
   ```
   This must pass length, difficulty, domain, category-occurrence, subtype,
   and phrase-presence checks.
2. Randomly sample `50` records and log human inspection in `docs/spot_check_50.md`.
3. Export final stripped GRPO dataset and confirm `rl_training.py` input schema:
   ```bash
   python3 code/data_generation_pipeline.py scratch/verified_records.jsonl
   ```
4. Update `README.md` with observed audit metrics and sample previews.
