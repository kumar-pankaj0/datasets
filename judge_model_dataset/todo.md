# Todo — 2-Pass Judge Dataset Pipeline

Order matters: catalogs → taxonomy → planner → Pass 1 → Pass 2 → build/audit.

## 0. Catalogs
- [x] Create `data/taxonomy/raw_asr_noise.json` from `noise.json`: strip all refiner/"The refiner must" text, remove Markdown/backtick/assistant-collapse wording (idx 19, 20), replace `description` with `gen_rule` (~15–20 words, imperative, mechanism-only, no example strings), keep exclusions.
- [x] Create `data/taxonomy/refined_text_failure.json`: `id`, `dimension`, `eligible_scores`, `weight`, per-band `instructions`, `required_raw` (noise_ids + constraint).
- [ ] Move hardcoded `FAILURE_MODE_RULES` from `data_generation_pipeline.py` into the failure catalog.
- [x] Retire noise idx 11 (punctuation/casing collapse): flat lowercase text is the baseline for every raw_asr.
- [x] Retire noise idx 12 (clause/sentence boundary drift): flat text has no sentence boundaries, so false periods cannot exist.

## 1. Taxonomy restructure
- [x] Rebuild `taxonomy.json` batch objects to two keys: `raw_asr` (subdomains, lengths, clean_range, noises, sample_range) and `refined_text` (score_ranges, failure_modes).
- [x] Update `taxonomy/taxonomy_generator.py` to consume both catalogs and emit the nested shape; fixed seed; verify ~6,000 rows unchanged.
- [ ] Update all loaders to resolve noise/failure entries from catalog ids (no duplicated rule text in batch objects).

## 1b. Pipeline migration (`data_generation_pipeline.py`)
- [ ] Remove `--noise-path` argument, its default, and every `noise.json` reference in docstrings, examples, and the loader. `noise.json` stays deleted.
- [ ] Load raw noise rules from `taxonomy_batch["raw_asr"]["noises"]` (`idx`, `id`, `title`, `weight`, `gen_rule`); stop opening `noise.json` in `batch_prompt_handoff`.
- [ ] Load `refined_text_failure.json` as the single failure source; delete hardcoded `FAILURE_MODE_RULES`.
- [ ] Derive failure dimension, `eligible_scores`, per-band instruction, and required noise from the catalog instead of tuple rules.
- [ ] Consume nested taxonomy: `batch["raw_asr"]` for domain/subdomains/lengths/noises/sample_range; `batch["refined_text"]` for score_ranges/failure_modes.
- [ ] Smoke-test: same seed and CLI args produce the same row plans/scores as before the migration (except intended catalog changes).

## 2. Row planner (`batch_prompt_handoff`)
- [x] Three phases: build all row plans → global failure scheduler → render prompts.
- [ ] Sample score tuples first; clean rows forced to (9,9,9,9).
- [x] Implement global scheduler: (dimension, score) row groups, `failure_instruction_total = round(N * instruction_rate)`, weighted split across allowed failure types, hard limit per failure type, sample without replacement, one failure instruction per row, rotate dims when multiple < 9.
- [x] Derive `required_raw_trap` from failure catalog; force the relevant noise and add a raw-evidence-only requirement to the raw plan.
- [x] Persist plan keyed by `row_id`: `scores`, `clean`, `failure`, `required_trap`.
- [x] Set generation batch size to 3–5 (currently 12).

## 3. Rubric artifact
- [x] Write concrete 4 dimensions x 5 bands (1/3/5/7/9) behavioral definitions. Feeds Pass 2 system prompt and refined validators.
- [x] Failure-instruction split decided: 40% of low-score rows get one explicit failure instruction, 60% get none and rely on the rubric.

## 4. Pass 1 — raw_asr
- [x] New raw system/user prompts: gen_rules, length buckets, clean flag, flat baseline, K errors, required traps. Never mention refined_text or failure.
- [x] Update schema/output to raw-only (`row_id`, `raw_asr`, plan metadata).
- [ ] Validators: schema, zero Markdown, strict length bucket, anti-shortcut, dedup, 2–3% phrase caps, trap presence, coverage/balance.
- [ ] Checkpoint/resume per pass.

## 5. Pass 2 — refined_text
- [x] Refined system prompt: dimension definitions, rubric bands, clean row rule (same words + formatting), <=1.25x word cap, JSON contract. No failure list, no "failure" term.
- [x] User prompt renderer: raw_asr + target scores + optional plain defect instruction from plan.
- [ ] Refined validators: word cap, exact score passthrough, formatting checks, trap handling, schema.
- [x] Retry/drop policy for failed rows.

## 6. Build & audit
- [x] `build` subcommand: join by `row_id`, assert 1:1, emit final schema `input{raw_asr, refined_text}` / `output{scores}`.
- [x] `raw` and `refined` generation subcommands with shared model flags.
- [ ] Dataset audits: dedup, phrase frequency caps, score entropy/correlation; extend `scripts/verify.py`.
- [ ] Train/eval split with zero leakage.

## Open decisions
- [ ] Faithfulness/severity audit strategy (generator grades itself today).
