

========== creating todo ============= 

> generate toxonomy.json first for each batch 
    - domain 
    - topic 
    - number of samples 
    - length ration of samples 
        - small
        - medium 
        - large 
    - deficulty 
    - ..etc 

> generate batch samples for each batch 
    - vllm.generate(
        toxonomy.json 
        spac.md 
        systemPrompt.md 
        ..etc 
    )

> validation batch samples 
    failed_samples , pass_samples = validation_func(
        batch_output
    )
    # failed samples included what is the region they fail it help to pass them. 
    vllm.generate(
        toxonomy.json, 
        spac.md, 
        repire_failed_samples_systemPrompt.md, 
        ..etc
    )
    return all_pass_samples


> save in common file 
    save_in_file(pass_samples)


========== planned changes (data_generation_pipeline.py & prompts/data_generation_prompts.py) ==========

1. prompts/data_generation_prompts.py (new file) & per-row recipe expander in data_generation_pipeline.py:
   - Read one batch object (~23-25 rows) from taxonomy/taxonomy.json plus descriptions & examples from taxonomy/noise.json.
   - Inside Python BEFORE sending each prompt, expand the batch into 25 compact 1-line row recipes:
     * Pick each row's scenario from the batch's rotated `subdomains`.
     * Enforce `lengths` (`short`/`medium`/`long`, `word_range`, `complexity`), `clean_range`, and exact `failure_modes` target counts from the batch.
     * Sample `1-9` exact noise IDs per row using `random.choices` weighted by `noises[*].weight` (`noise_types_range`, `total_errors_range`, `per_noise_range`).
     * Assign target score tuples (`faithfulness`, `noise_removed`, `errors_fixed`, `formatting` in `{1,3,5,7,9}`) aligned with `score_ranges` and `failure_modes`.
     * Pair severe failures with lower anchor scores, guarantee required raw_asr noises exist for noise-dependent failure modes (e.g., `prompt_injection_traps` for `prompt_injection_compliance`), and attach the step-by-step pseudocode overview in `batch_prompt_handoff`'s docstring with concise "why" comments.
     * Attach only the `noise.json` definitions and rotated `examples` needed for the noises actually drawn in that batch (never dump all 20 full noise definitions or let the LLM pick weights manually).

2. data_generation_pipeline.py implementation & bug fixes (implement later):
   - [DONE] Implement `batch_prompt_handoff` (per-row recipe builder, 4-score rubric alignment, severity sorting, rotated noise examples, pseudocode docstring, verified on 250 batches / 6000 rows).
   - [DONE] Rebalance `_build_row_scores` & `none` rotation in `data_generation_pipeline.py`:
     * Handle `failure_mode == "none"` explicitly instead of `.get(..., (3, "errors_fixed", 7, None))` fallback.
     * Rotate imperfect `none` rows (`none_idx` across `none_dims`) evenly over `faithfulness`, `noise_removed`, `errors_fixed`, `formatting`.
     * Set `over_editing_paraphrase` max cap to `7`, pin security (`severity=0`) to lowest anchors while shuffling other failures across `1/3/5/7`, and use `rng.choice([7, 9, 9])` for non-broken secondary columns so `7` stays balanced (verified across 250 batches / 6000 rows).
   - Fix `json.load(text)` -> `json.loads(text)` in `parse_json`.
   - Fix `generate()` undefined `temperature`/`max_tokens` args and `range(len(...), n_procs)` typo.
   - Remove `multiprocessing.Process` spawning unshared vLLM `LLM` instances:
     * Single-engine vLLM continuous batching via `llm.generate(prompts)` (send 4-8+ ~25-row batch prompts concurrently), OR explicit shard flag (`CUDA_VISIBLE_DEVICES`) per independent worker on Kaggle 2x16GB T4 data parallelism.
   - Implement `get_batch_information`, `batch_prompt_handoff`, `validate_batch_samples`, `build_failure_prompt` (targeted repair retry loop), `collect_batchs_results`, and incremental JSON/JSONL checkpointing (`save_in_file`).

3. Quality gates & post-generation filtering (Simula + judge_dataset_spac.md):
   - Double-Critic dual verification / rejection sampling: evaluate both why a generated row satisfies the rubric AND why it might fail/drift; repair or drop failing rows before saving.
   - N-gram & overlap deduplication: enforce cross-batch n-gram diversity and pass `Jaccard < 0.40` against `judge_sanity_50_pairs.json` and `sft_eval_gold_100.json`.



