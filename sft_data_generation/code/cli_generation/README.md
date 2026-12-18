# SFT Two-Phase CLI Generation Kit

Place this `cli_generation/` folder inside `sft_data_generation/code/` in your `datasets` repository.

## 1. Build the Plan from `taxonomy.json`
`build_plan.py` reads directly from `sft_data_generation/taxonomy/taxonomy.json`, preserves exact `sample_00000` indexing and its 8% clean passthrough rows, and caps extreme noise tails by default (`short <= 4`, `medium <= 12`, `large <= 20`).

```bash
python3 build_plan.py --total 100 --batch-size 10
```

Pass `--start-index <N>` to resume from a later slice, omit `--total` to include all rows in `taxonomy.json`, or pass `--no-cap-noises` to keep raw `taxonomy.json` counts untouched.

## 2. Run Phase 1 (`raw_asr`)
Launch one or more CLI agents with `phase1_raw_asr.md` as instructions:
- Pull a batch: `python3 get_batch.py --phase 1 --start 1 --end 5` (or `--claim` for parallel workers).
- Save each batch to `outputs/phase1/batch_<NNNN>.json`.
- Validate each batch: `python3 validate.py --phase 1 --file outputs/phase1/batch_<NNNN>.json`.
- Validate all Phase 1 batches before Phase 2: `python3 validate.py --phase 1 --all`.

## 3. Run Phase 2 (`refined_text`)
Launch one or more CLI agents with `phase2_refined_text.md` as instructions:
- Pull a batch: `python3 get_batch.py --phase 2 --start 1 --end 5` (or `--claim`).
- Phase 2 inputs omit `is_clean` metadata so agents detect clean passthroughs from the transcript text itself.
- Save each batch to `outputs/phase2/batch_<NNNN>.json`.
- Validate each batch: `python3 validate.py --phase 2 --file outputs/phase2/batch_<NNNN>.json`.
- Validate all Phase 2 batches: `python3 validate.py --phase 2 --all`.

## 4. Merge Final Dataset
```bash
python3 merge_sft.py --write-jsonl
```
Writes `sft_data_generation/data/generated_sft_dataset.json`, plus `generated_raw_asr.jsonl` and `generated_refined_text.jsonl` when `--write-jsonl` is passed.
