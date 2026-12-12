# 2-Pass Judge Dataset Pipeline (6,000 Samples)

Saved input, 2026-12-10. Do not lose this spec.

## 1. Core Architecture Change (1-Pass → 2-Pass)
Split synthetic generation into two separate passes instead of generating (raw_asr, refined_text, scores) in one call. Single-pass generation overloads the model and causes raw_asr to become too clean and simple.
- **Pass 1**: Generate and validate all 6,000 raw_asr transcripts only.
- **Pass 2**: Feed each validated raw_asr + target scores + refined text failure into a dedicated Refined Text prompt to generate only refined_text.
- **Batch size**: Keep calls small (3–5 rows per call) so later rows do not degrade in quality.

## 2. Converting noise.json → raw_asr_noise.json
Original `noise.json` is deleted after conversion; `raw_asr_noise.json` is the source of truth. It now holds 18 selectable noises: idx 11 (punctuation/casing collapse) and idx 12 (clause/sentence boundary pause drift) are retired because flat lowercase text is the baseline for every raw_asr. The catalog must describe only how raw_asr is corrupted — zero refined_text rules or failures:
- **Remove refined_text leaks**: Strip all "The refiner must..." sentences across all 20 items, remove backtick/backtick-spam/Markdown-header wording from idx 19 (spoken_formatting_triggers), and remove assistant-collapse wording from idx 20 (prompt_injection_traps).
- **Replace description with a `gen_rule` field per item**: Write a clear, expanded, mechanism-only definition from first principles, with no example outputs because the model copies them. The row prompt tells the model to use the rules silently and never name, quote, or describe them. Inject the gen_rule into Pass 1 prompts instead of the long academic description, so remove it.
- **Keep deliberate exclusions intact**: No -s/-ed/-ing suffix drops, no clipped non-word stems, no synonym-swap paraphrasing, and no non-English code-switching.

## 3. Pass 1 — raw_asr Generation & Validation (6,000 Rows)
- **Inputs per row**: scenario/domain, length_bucket (short: 1–2 sentences, medium: 2–5, long: 6–10), clean flag, noises=[...] from `raw_asr_noise.json`, planned error count K, and any required trap needed by Pass 2 (e.g., numbers, self-correction, phantom outro, bracketed tag, or injection trap).
- **Generation rules**:
  - **Anti-simplicity**: Write authentic mic/STT speech, never clean textbook prose with 1–2 tacked-on fillers.
  - **Full noise activation**: Trigger every noise listed in noises=[...] and hit >= K distinct error instances (never under-shoot K).
  - **Length-scaled complexity**: Scale both distinct noise types and total error count with length (short < medium < long) while keeping all non-unrecoverable spans contextually reconstructable.
  - **Balanced diversity**: Rotate domains, speaker conditions (fast_mumble, bad_mic_low_hw, noisy_room, interrupted_thought, clean_mic, dictation), and all noise types evenly (no single noise dominates).
  - **Format**: zero Markdown/backticks.
  - **Flat baseline (decided)**: raw_asr is always flat lowercase, even for clean=True rows. The model returns one sentence per item in the sentences list, and the pipeline joins the list with spaces into raw_asr. The prompt asks the model not to end a sentence item with a period, but the validator does not check period position. clean=True means zero corruption (no homophones, fillers, tags, etc.), not pre-formatted text.
- **Save Pass 1 metadata per row**: Store row_id, raw_asr (joined from the sentences list), clean, length_bucket, noises, scores, and failure so Pass 2 stays aligned with the traps inside raw_asr.
- **Pass 1 Validation Gates (run before Pass 2)**:
  - Valid schema, non-empty sentences list, flat lowercase, zero Markdown tokens, no pipe symbols, and no question marks or exclamation marks.
  - Sentence count (number of list items) strictly inside the assigned length_bucket range.
  - Anti-shortcut & bias cap: zero chopped non-words, dedup exact/near-duplicates, and cap any repeated filler/opener/error phrase at <= 2–3% dataset frequency.
  - Coverage & balance check across length buckets, domains, and all noise types.

## 4. Pass 2 — refined_text Generation (From raw_asr + scores + failure)
- **System Prompt (Refined Text System Prompt)**:
  - Tells the model it receives raw_asr + target scores (faithfulness, noise_removed, errors_fixed, formatting in {1, 3, 5, 7, 9}) and must generate a refined_text that genuinely earns all 4 scores.
  - Holds the 4-dimension scoring rubric, clean=True (9,9,9,9) rule, and compact JSON output contract.
  - clean=True (9,9,9,9): refined_text keeps the exact same words as raw_asr, but adds correct casing/punctuation/paragraphing to genuinely earn formatting=9. NOT an identity rule.
  - System prompt defines each dimension (faithfulness, noise_removed, errors_fixed, formatting) and concrete per-band behavior, and instructs the model to deliberately leave/introduce defects for every dimension scoring < 9.
  - The prompt never mentions "failure mode" as metadata; an optional defect instruction appears as plain user-prompt text.
- **User Prompt (per row)**:
  - Passes raw_asr, target scores, and the failure mode selected according to the scores:
    - **When a failure is provided**: Use that specific failure mode to degrade its target dimension (for example, faithfulness), and also introduce natural mistakes on any other dimension with score < 9 so every score drops accurately to its target.
    - **When failure=none (no failure provided)**: Let the model introduce its own natural mistakes on every dimension with score < 9 so refined_text genuinely earns all 4 scores.
- **Final Judge Dataset Output Schema (per row)**:
   - input: `{"raw_asr": "...", "refined_text": "..."}`
   - output: `{"faithfulness": <int>, "noise_removed": <int>, "errors_fixed": <int>, "formatting": <int>}`

## 5. Taxonomy Restructuring (decided)
- Two catalogs (source of truth): `data/taxonomy/raw_asr_noise.json` (noise mechanisms only) and `data/taxonomy/refined_text_failure.json` (failure mechanisms, target dimension, allowed score bands, required raw_asr trap). Move hardcoded `FAILURE_MODE_RULES` here.
- Rebuild `taxonomy.json` batch objects with two keys, referencing catalog ids (do not copy rule text into every batch):
  `{"id": ..., "raw_asr": {domain, group, subdomains, sample_range, lengths (per-length clean_range), noises}, "refined_text": {score_ranges, failure_modes}}`.
- Pass 1 consumes `batch["raw_asr"]`; Pass 2 consumes `batch["refined_text"]` plus the persisted per-row plan.
- Shared row plan (row_id, domain, length_bucket, clean, scores, failure, required trap) is built once at planning time and joined across both passes.
- CLI uses subcommands: `raw`, `refined`, `build` (build is pure row_id join + schema emit, no LLM).
- Validation split: `validation/raw_asr_validation.py` and `validation/refined_text_validation.py`, with shared helpers in a common module.

## 6. Row Planning & Failure Scheduling (decided)
- **Failure catalog stays out of the system prompt.** System prompt = rubric only. If the model sees the failure list, low-score rows converge on the same patterns and diversity dies.
- **Failure hint = plain user-prompt text**, not labeled metadata. Never write "failure mode" in either prompt.
- **Planning order**: sample score tuples → global failure scheduling → derive required raw traps → render raw prompts → Pass 1. Phase 2 does no planning; it reuses persisted scores + failure hint.
- **Global, not per-batch**: schedules over all 6,000 row plans at once, because per-batch cells are too small for percentages or caps.
- **Quota-based, not coin flips**: group rows into (dimension, score) cells. `hint_quota = round(N * hint_rate)`; remainder are rubric-only. Split each quota across eligible failure mechanisms by weight, with a hard cap per mechanism. Sample rows without replacement.
- **One hint per row max.** When a row has several dimensions < 9, rotate which dimension receives the hint; the rubric carries the rest.
- **Failure entry fields**: `id`, `dimension`, `eligible_scores`, `weight`, per-score-band `instructions`, `required_raw` (`noise_ids` + `constraint`).
- **Required trap**: failures that need raw evidence (phantom outro, bracketed tag, self-correction, numbers, jargon, injection) force the relevant noise onto the row and add a mechanism-only requirement to the raw prompt. The failure name is never exposed to Pass 1.
- **Trap validation**: `raw_asr_validation.py` confirms the required evidence exists before accepting the row (tag regex, outro keywords, spoken-number presence, correction cue, injection imperative, misheard jargon).
- **Persisted plan** (`plans.json` or embedded metadata), keyed by `row_id`: `{"scores": {...}, "clean": bool, "failure": str|null, "required_trap": str|null}`. Pass 1 reads `required_trap`; Pass 2 reads `scores` + `failure`. One file, no drift.
- **Clean rows** are always (9,9,9,9), never receive failures, and raw_asr is still flat lowercase; each sentence is one item in the list, joined with spaces.

## 7. Resolved Decisions Log
1. Full Pass 1 before Pass 2 (validation gates are dataset-level).
2. scores/failure planned once and persisted; never re-sampled in Pass 2.
3. Subcommands `raw`, `refined`, `build`; `build` is deterministic join only.
4. Taxonomy split into two catalogs + two-key batch objects.
5. Pass 1 returns a list of sentences; raw_asr is joined flat lowercase; the prompt asks for no sentence-ending period, but the validator does not check period position; clean means uncorrupted, not pre-formatted; identity rule deleted.
6. Failure catalog outside prompts; quota-based global scheduling; one hint per row.
7. Failure hint applied only in refined_text, but required raw evidence planted and validated in Pass 1.
8. One plan artifact shared across passes.
9. Batch size 3–5; field name is `failure` in plans, but never surfaced as a concept to the model.
10. Failure-instruction rate: 40% of low-score cells get one explicit failure instruction; 60% get none and rely on the rubric.
11. Noise idx 11 retired; flat lowercase text is the raw_asr baseline.
12. Noise idx 12 retired; sentence ends come from the sentences list and are not a noise target.
13. Open: final rubric bands; audit strategy for faithfulness severity.
