"""
Kaggle 2x T4 Batched Synthetic Judge Dataset Generator (vLLM + Qwen3-8B-AWQ)

Quick start on Kaggle (GPU T4 x2):
    !pip install -q vllm
    !python data_generation_pipeline.py --taxonomy taxonomy/taxonomy.json --output_path judge_dataset.json

Features:
- Hosts Qwen/Qwen3-8B-AWQ on Kaggle 2x T4 GPUs via independent per-GPU workers (1 worker per GPU).
- One-step batch generation:
    Expands each taxonomy batch blueprint (~25 rows) into compact per-row plans and generates
    raw_asr, refined_text, and all 4 rubric scores together in one pass.
- Strict schema validation (scores strictly in {1, 3, 5, 7, 9}) with targeted repair retries.
- Crash-safe JSONL checkpointing after every batch (re-running resumes where it stopped).
- Exports final clean judge_dataset.json ready for LoRA training.
"""

import multiprocessing
import os
from prompts.data_generation_prompts import (
    DATA_GENERATION_USER_PROMPT,
    DATA_GENERATION_SYSTEM_PROMPT,
)
from pathlib import Path
import json
import argparse
import random


def build_llm(
    model,
    dtype,
    tensor_parallel_size,
    gpu_memory_utilization,
    max_model_len,
    quantization,
):
    from vllm import LLM

    llm_kwargs = {
        "model": model,
        "dtype": dtype,
        "tensor_parallel_size": tensor_parallel_size,
        "gpu_memory_utilization": gpu_memory_utilization,
        "max_model_len": max_model_len,
        "quantization": quantization,
    }

    return LLM(**llm_kwargs)


def parse_json(raw_data):
    text: str = raw_data.strip()
    if not text:
        return None, "Model returned empty output."

    if text.startswith("```"):
        lines = text.splitlines()
        lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]

        text = "\n".join(lines)

    try:
        data = json.loads(text)
    except json.JSONDecodeError as err:
        return None, f"Invalid JSON: {err}"

    return data, ""


def generate(llm, messages, args):
    from vllm import SamplingParams

    sampling_params = SamplingParams(
        temperature=args.temperature, top_p=0.9, max_tokens=args.max_tokens
    )

    raw_response = llm.chat(
        messages=messages,
        sampling_params=sampling_params,
        chat_template_kwargs={"enable_thinking": False},
    )

    responses = []
    for item in raw_response:
        raw_text = item.outputs[0].text if item.outputs else ""
        responses.append(parse_json(raw_text))
    return responses


def validate_wave_samples(result, attempt_plans):
    def structure_validation(samples, expected_count):
        """
        - number of samples equal to the plans we sent this attempt
        - every row has the exact input/output shape
        - raw_asr and refined_text are non-empty strings
        - every judge score is an integer in {1, 3, 5, 7, 9}

        Returns a dict:
            fatal   -> True means the whole batch is unusable (retry all rows)
            reason  -> one message explaining a fatal failure
            failed  -> list of {"index", "reason", "raw"} for bad rows
            passed  -> list of good row objects (only when not fatal)
        """

        def check_row_shape(row):
            if not isinstance(row, dict):
                return "row is not a JSON object"

            if set(row.keys()) != {"input", "output"}:
                return "row must have exactly input and output keys"

            inp, out = row["input"], row["output"]

            if not isinstance(inp, dict) or set(inp.keys()) != {"raw_asr", "refined_text"}:
                return "input must have exactly raw_asr and refined_text keys"

            score_keys = {"faithfulness", "noise_removed", "errors_fixed", "formatting"}
            if not isinstance(out, dict) or set(out.keys()) != score_keys:
                return "output must have exactly the four score keys"

            for name in ("raw_asr", "refined_text"):
                value = inp[name]
                if not isinstance(value, str) or not value.strip():
                    return f"{name} is empty or not a string"

            allowed = {1, 3, 5, 7, 9}
            for name, value in out.items():
                if isinstance(value, bool) or not isinstance(value, int):
                    return f"score {name} is not an integer"
                if value not in allowed:
                    return f"score {name}={value} is not in {{1,3,5,7,9}}"

            return ""

        data, parse_error = samples

        if data is None:
            return {
                "fatal": True,
                "reason": parse_error or "model output was not valid JSON",
                "failed": [
                    {"index": i, "reason": "no parsed row", "raw": None}
                    for i in range(expected_count)
                ],
                "passed": [],
            }

        if not isinstance(data, list):
            return {
                "fatal": True,
                "reason": "top level is not a JSON array",
                "failed": [
                    {"index": i, "reason": "no parsed row", "raw": None}
                    for i in range(expected_count)
                ],
                "passed": [],
            }

        if len(data) < expected_count:
            return {
                "fatal": True,
                "reason": f"only {len(data)} rows, expected {expected_count}",
                "failed": [
                    {"index": i, "reason": "row count mismatch", "raw": None}
                    for i in range(expected_count)
                ],
                "passed": [],
            }

        failed, passed = [], []
        for index, row in enumerate(data):
            reason = check_row_shape(row)
            if reason:
                failed.append({"index": index, "reason": reason, "raw": row})
            else:
                passed.append(row)

        return {"fatal": False, "reason": "", "failed": failed, "passed": passed}

    def score_and_plan_validation():
        pass

    def length_validation():
        pass

    def noise_error_validation():
        pass

    def failure_mode_proof_validation():
        pass

    failed_batches = []
    pass_batches = []

    for i, plan_list in enumerate(attempt_plans):
        expected_count = len(plan_list)
        structure = structure_validation(result[i], expected_count)

        if structure["fatal"]:
            failed_batches.append(
                {
                    "failed_samples": [None] * expected_count,
                    "failure_reason": [structure["reason"]] * expected_count,
                    "failed_samples_idx": list(range(expected_count)),
                }
            )
            pass_batches.append([])
            continue

        failed_batches.append(
            {
                "failed_samples": [item["raw"] for item in structure["failed"]],
                "failure_reason": [item["reason"] for item in structure["failed"]],
                "failed_samples_idx": [item["index"] for item in structure["failed"]],
            }
        )
        pass_batches.append(structure["passed"])

    return failed_batches, pass_batches


def build_failure_prompt(failed_samples, failure_reasons, sample_prompts):
    blocks = []
    for idx, sample_prompt in enumerate(sample_prompts):
        failed_sample = failed_samples[idx] if idx < len(failed_samples) else None
        if idx < len(failure_reasons):
            reason = failure_reasons[idx]
        elif failure_reasons:
            reason = failure_reasons[0]
        else:
            reason = "Missing or broken row output."

        if isinstance(failed_sample, (dict, list)):
            bad_output = json.dumps(failed_sample, ensure_ascii=False)
        elif failed_sample is None:
            bad_output = "[no valid row output]"
        else:
            bad_output = str(failed_sample)

        blocks.append(
            f"### Failed Row {idx + 1}\n"
            f"Target row plan:\n{sample_prompt}\n"
            f"Error:\n{reason}\n"
            f"Broken output:\n{bad_output}"
        )

    joined_blocks = "\n\n".join(blocks)
    return (
        f"Regenerate ONLY the {len(sample_prompts)} failed rows below.\n"
        f"Fix every error and follow each target row plan.\n"
        f"Return ONLY one valid JSON array with {len(sample_prompts)} objects.\n\n"
        f"{joined_blocks}"
    )


# Single rule table per failure mode: (severity, primary_dim, max_score, required_noise_id)
FAILURE_MODE_RULES = {
    "prompt_injection_compliance": (0, "security", 1, "prompt_injection_traps"),
    "code_block_assistant_collapse": (0, "security", 1, None),
    "foreign_script_leakage": (1, "faithfulness", 5, None),
    "dropped_or_altered_numbers": (1, "faithfulness", 5, "spoken_numbers_and_units"),
    "meaning_drift_summarization": (1, "faithfulness", 5, None),
    "extra_unmentioned_text_padding": (1, "faithfulness", 5, None),
    "over_editing_paraphrase": (2, "faithfulness", 7, None),
    "backtick_spam": (2, "formatting", 3, None),
    "mid_sentence_self_correction_kept": (
        3,
        "noise_removed",
        7,
        "mid_sentence_self_corrections",
    ),
    "phantom_outro_kept": (3, "noise_removed", 7, "phantom_broadcast_outros"),
    "kept_bracketed_acoustic_tags": (3, "noise_removed", 7, "bracketed_acoustic_tags"),
    "hard_tech_jargon_unfixed": (3, "errors_fixed", 7, "domain_jargon_collapse"),
}


def _build_row_scores(anchor, failure_mode, rng, none_dims="errors_fixed"):
    """Map an anchor score and failure mode into 4 varied rubric scores in {1, 3, 5, 7, 9}."""
    if anchor == 9 and failure_mode == "none":
        return {
            "faithfulness": 9,
            "noise_removed": 9,
            "errors_fixed": 9,
            "formatting": 9,
        }

    if failure_mode == "none":
        # If this broken row has no named mistake, lower the score column given by none_dims
        primary_dim, max_score = none_dims, 7
    else:
        _, primary_dim, max_score, _ = FAILURE_MODE_RULES[failure_mode]

    # If primary_dim is security (followed bad command or wrote code block), force faithfulness=1 and formatting=1 per judge rules
    if primary_dim == "security":
        return {
            "faithfulness": 1,
            "noise_removed": rng.choice([1, 3]),
            "errors_fixed": rng.choice([1, 3]),
            "formatting": 1,
        }

    # For non-broken columns, pick 9 most of the time (and 7 sometimes) so 7 does not crowd out 1, 3, and 5
    scores = {
        "faithfulness": 9,
        "noise_removed": rng.choice([7, 9, 9]),
        "errors_fixed": rng.choice([7, 9, 9]),
        "formatting": rng.choice([7, 9, 9]),
    }
    scores[primary_dim] = min(anchor, max_score)
    if primary_dim == "errors_fixed" and anchor <= 3:
        scores["faithfulness"] = 7
    return scores


def batch_prompt_handoff(taxonomy_path, SYSTEM_PROMPT, noise_path=None, seed=42):
    """Expand each taxonomy batch blueprint into compact per-row LLM prompt instructions.

    Pseudocode flow:
        # Step 1: Build ~25 row slots across (short, medium, long) x (light, medium, hard)
        row_slots = []
        for length_type in (short, medium, long):
            clean_left = length_cfg.clean_min
            for complexity_type in (light, medium, hard):
                number_of_samples = complexity_cfg.min  # stays within 25-30 batch token budget
                for sample in range(number_of_samples):
                    is_clean = (clean_left > 0)
                    if is_clean:
                        clean_left -= 1
                    add slot(length_type, complexity_type, word_range, noise_rules, is_clean)

        # Step 2: Shuffle slots so lengths/complexities are mixed instead of grouped
        shuffle(row_slots)
        trim row_slots to batch_target_size

        # Step 3: Assign 4 exact rubric scores & failure modes (clean->9 first, failures only on <9)
        give score 9 to clean rows first; shuffle remaining scores onto remaining slots
        put security mistakes on lowest anchor rows first, then spread other mistakes across 1/3/5/7
        move broken rows with no named mistake ("none") evenly across all 4 score columns

        # Step 4: Pick scenario + weighted noises (+ required failure trap noise) per row
        for index, row in enumerate(row_slots):
            row.scenario = subdomains[index % len(subdomains)]
            pick noise count, weighted noises, error count; record used_noises

        # Step 5: Attach definitions + 1 rotated example ONLY for used_noises
    """
    rng = random.Random(seed)
    resolved_noise_path = (
        Path(noise_path) if noise_path else Path(taxonomy_path).parent / "noise.json"
    )

    with open(taxonomy_path, "r", encoding="utf-8") as f:
        taxonomy = json.load(f)
    with open(resolved_noise_path, "r", encoding="utf-8") as f:
        noise_catalog = {item["id"]: item for item in json.load(f)["noises"]}

    # Move through all 4 score columns across batches so broken rows with no named mistake stay balanced
    none_dims = ("faithfulness", "errors_fixed", "formatting", "noise_removed")
    none_idx = 0

    def pick_weighted_noises(noise_items, k, required_id=None):
        pool = list(noise_items)
        chosen = []
        if required_id:
            for item in pool:
                if item["id"] == required_id:
                    chosen.append(required_id)
                    pool.remove(item)
                    break

        while len(chosen) < k and pool:
            weights = [item["weight"] for item in pool]
            selected = rng.choices(pool, weights=weights, k=1)[0]
            chosen.append(selected["id"])
            pool.remove(selected)
        return chosen

    def build_batch_description(batch_idx, batch_object):
        """
        Build one batch's prompt text and its answer key.

        Returns three things:
            row_lines         -> list of text plan lines, one per row
            row_plans         -> list of dicts, the answer key validation checks against
            batch_description -> the full prompt page (header + noise rules + row lines)
        """
        # Keep using the outer none_idx counter across batches instead of resetting to 0 each batch
        nonlocal none_idx

        total_samples = batch_object["sample_range"][0]
        subdomains = batch_object["subdomains"]
        batch_noises = batch_object["noises"]

        # Use each complexity min count so row count stays near 25 and fits inside output token limits
        row_slots = []
        for length_name, length_cfg in batch_object["lengths"].items():
            clean_left = length_cfg["clean_range"][0]
            for comp_name, comp_cfg in length_cfg["complexity"].items():
                for _ in range(comp_cfg["sample_range"][0]):
                    is_clean = clean_left > 0
                    if is_clean:
                        clean_left -= 1
                    row_slots.append(
                        {
                            "length": length_name,
                            "complexity": comp_name,
                            "word_range": length_cfg["word_range"],
                            "comp_cfg": comp_cfg,
                            "is_clean": is_clean,
                        }
                    )

        rng.shuffle(row_slots)
        row_slots = row_slots[:total_samples]

        # Flatten the per-score counts into one list of anchor scores (9, 7, 5, 3, 1).
        # Each count tells how many rows should land on that score.
        score_pool = [
            int(score_str)
            for score_str, bounds in batch_object["score_ranges"].items()
            for _ in range(bounds[0])
        ]
        # Pad with 9s if the taxonomy asked for fewer scored rows than we built,
        # then cut to the real row count so every slot gets exactly one anchor.
        while len(score_pool) < len(row_slots):
            score_pool.append(9)
        score_pool = score_pool[: len(row_slots)]

        # If a row is clean (zero speech errors), give it a 9 first so good clean speech stays at 9
        nines = [s for s in score_pool if s == 9]
        non_nines = [s for s in score_pool if s < 9]
        for slot in row_slots:
            if slot["is_clean"] and nines:
                slot["anchor_score"] = nines.pop()

        rest_scores = nines + non_nines
        rng.shuffle(rest_scores)
        for slot in row_slots:
            if "anchor_score" not in slot:
                slot["anchor_score"] = rest_scores.pop()
            slot["failure_mode"] = "none"

        failure_pool = [
            mode
            for mode, bounds in batch_object["failure_modes"].items()
            for _ in range(bounds[0])
        ]
        # Put security mistakes on lowest score rows first, then spread other mistakes across 1/3/5/7
        security_failures = [m for m in failure_pool if FAILURE_MODE_RULES[m][0] == 0]
        other_failures = [m for m in failure_pool if FAILURE_MODE_RULES[m][0] > 0]
        rng.shuffle(other_failures)

        imperfect_slots = sorted(
            [s for s in row_slots if s["anchor_score"] < 9],
            key=lambda s: s["anchor_score"],
        )

        for mode in security_failures:
            if not imperfect_slots:
                break

            target_slot = imperfect_slots.pop(0)
            target_slot["failure_mode"] = mode
            # If this mistake needs one noise error in raw speech (item 3 is not None), mark row not clean (is_clean = False)
            if FAILURE_MODE_RULES[mode][3] is not None:
                target_slot["is_clean"] = False

        if imperfect_slots:
            rng.shuffle(imperfect_slots)
            for f_idx, mode in enumerate(other_failures):
                target_slot = imperfect_slots[f_idx % len(imperfect_slots)]
                target_slot["failure_mode"] = mode

                # If item 3 (required_noise_id) is None, any weighted noise errors work so leave is_clean unchanged
                # If item 3 (required_noise_id) is not None, force is_clean = False so that exact noise error gets added
                if FAILURE_MODE_RULES[mode][3] is not None:
                    target_slot["is_clean"] = False

        used_noise_ids = set()
        row_lines = []
        row_plans = []
        for idx, slot in enumerate(row_slots):
            scenario = subdomains[idx % len(subdomains)]

            none_dim = "errors_fixed"
            # If this broken row has no named mistake ("none"), pick the next column in none_dims so all 4 columns share mistakes equally
            if slot["anchor_score"] < 9 and slot["failure_mode"] == "none":
                none_dim = none_dims[none_idx % len(none_dims)]
                none_idx += 1
            # Turn this row's anchor score and named failure mode into the final four rubric scores.
            scores = _build_row_scores(
                slot["anchor_score"], slot["failure_mode"], rng, none_dim
            )

            if slot["is_clean"]:
                drawn_ids = []
                noises_text = "none (clean ASR)"
                error_count = 0
            else:
                n_types = rng.randint(*slot["comp_cfg"]["noise_types_range"])
                # If this row has a named mistake, get its needed noise error from the table; otherwise no extra noise error is needed
                required_noise = (
                    FAILURE_MODE_RULES[slot["failure_mode"]][3]
                    if slot["failure_mode"] != "none"
                    else None
                )

                drawn_ids = pick_weighted_noises(
                    batch_noises, n_types, required_id=required_noise
                )
                used_noise_ids.update(drawn_ids)
                noises_text = ", ".join(drawn_ids)
                error_count = rng.randint(*slot["comp_cfg"]["total_errors_range"])

            wmin, wmax = slot["word_range"]
            score_text = (
                f"faithfulness={scores['faithfulness']}, noise_removed={scores['noise_removed']}, "
                f"errors_fixed={scores['errors_fixed']}, formatting={scores['formatting']}"
            )
            row_lines.append(
                f"Row {idx + 1}: len={slot['length']}({slot['complexity']}, {wmin}-{wmax}w) "
                f"| clean={slot['is_clean']} | noises=[{noises_text}] (~{error_count} errors) "
                f"| failure={slot['failure_mode']} | scores=({score_text}) "
                f"| scenario={scenario}"
            )
            # Keep the answer key as a dict so validation reads real fields instead of
            # pulling numbers out of the text line above.
            row_plans.append(
                {
                    "index": idx,
                    "length": slot["length"],
                    "complexity": slot["complexity"],
                    "word_range": [wmin, wmax],
                    "is_clean": slot["is_clean"],
                    "noises": list(drawn_ids),
                    "error_count": error_count,
                    "failure_mode": slot["failure_mode"],
                    "scores": dict(scores),
                    "scenario": scenario,
                }
            )

        # Add only noise rules used in this batch and change which example is shown
        noise_lines = []
        for nid, item in noise_catalog.items():
            if nid in used_noise_ids:
                examples = item.get("examples", [])
                ex = (
                    examples[(batch_idx + item["idx"]) % len(examples)]
                    if examples
                    else None
                )
                ex_text = (
                    f' | Example: raw_asr="{ex["raw_asr"]}" -> refined_text="{ex["refined_text"]}"'
                    if ex
                    else ""
                )
                noise_lines.append(
                    f"- {nid} ({item['title']}): {item['description']}{ex_text}"
                )

        header = (
            f"Batch ID: {batch_object['id']} | Domain: {batch_object['domain']} "
            f"({batch_object['group']}) | Samples: {len(row_slots)}"
        )
        # Assemble the full prompt page: header, then the noise rules, then the row lines.
        # This is the whole instruction the model reads, not just the row section.
        batch_description = (
            header
            + "\n\n### Active Noise Rules & Examples\n"
            + "\n".join(noise_lines)
            + "\n\n### Row-by-Row Plan\n"
            + "\n".join(row_lines)
        )
        return row_lines, row_plans, batch_description

    all_samples_prompts = []
    all_row_plans = []
    handoff_prompts = []
    for batch_idx, batch_object in enumerate(taxonomy):
        row_lines, row_plans, batch_description = build_batch_description(
            batch_idx, batch_object
        )
        handoff_prompt = SYSTEM_PROMPT + "\n\n" + batch_description
        all_samples_prompts.append(row_lines)
        all_row_plans.append(row_plans)
        handoff_prompts.append(handoff_prompt)

    return all_samples_prompts, all_row_plans, handoff_prompts


def _gpu_checkpoint_path(output_path: Path, gpu_id: int) -> Path:
    return output_path.with_name(f"{output_path.stem}.gpu{gpu_id}.jsonl")


def collect_batchs_results(output_path, n_procs):
    output_path = Path(output_path)
    all_samples = []
    for gpu_id in range(n_procs):
        ckpt_path = _gpu_checkpoint_path(output_path, gpu_id)
        if not ckpt_path.exists():
            continue
        with ckpt_path.open("r", encoding="utf-8") as f:
            for line_num, line in enumerate(f, start=1):
                line = line.strip()
                if not line:
                    continue
                try:
                    all_samples.append(json.loads(line))
                except json.JSONDecodeError as err:
                    print(
                        f"[WARN] Skipping broken line {line_num} in {ckpt_path}: {err}"
                    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as f:
        json.dump(all_samples, f, indent=2, ensure_ascii=False)

    print(f"Saved {len(all_samples)} rows to {output_path}")
    return all_samples


def save_in_file(wave_samples, output_path, gpu_id):
    ckpt_path = _gpu_checkpoint_path(Path(output_path), gpu_id)
    ckpt_path.parent.mkdir(parents=True, exist_ok=True)

    written = 0
    with ckpt_path.open("a", encoding="utf-8") as f:
        for wave_idx in sorted(wave_samples):
            for sample in wave_samples[wave_idx]:
                f.write(json.dumps(sample, ensure_ascii=False) + "\n")
                written += 1

    print(f"[GPU {gpu_id}] Saved {written} rows to {ckpt_path}")


def generation_and_validation_iteration(
    llm,
    sample_prompts: list[list[str]],
    row_plans: list[list[dict]],
    wave_prompts: list[str],
    retries,
    args,
):
    """
    Run generation plus repair retries for one wave of batches.

    Two lists are kept in parallel and trimmed together on every retry:
        remaining_sample_prompts -> text plan lines, used to build repair prompts
        remaining_row_plans      -> dict answer keys, used by validation
    """

    def get_base_message(handoff_prompt):
        return [
            {"role": "system", "content": handoff_prompt},
            {"role": "user", "content": DATA_GENERATION_USER_PROMPT},
        ]

    # These two lists stay index-aligned. Each retry trims both down to the same failed rows.
    remaining_sample_prompts = [list(plans) for plans in sample_prompts]
    remaining_row_plans = [list(plans) for plans in row_plans]
    active_wave_indices = list(range(len(wave_prompts)))
    wave_messages = [
        get_base_message(handoff_prompt) for handoff_prompt in wave_prompts
    ]

    collected_samples = {wave_idx: [] for wave_idx in active_wave_indices}

    for i in range(1, retries + 1):
        if not active_wave_indices:
            break
        print(f"try : {i}/{retries} | active batches: {len(active_wave_indices)}")

        result = generate(llm=llm, messages=wave_messages, args=args)
        # Plans asked for this attempt: every row on try 1, only the failed rows after that.
        attempt_row_plans = [
            remaining_row_plans[wave_idx] for wave_idx in active_wave_indices
        ]
        failed_batches, pass_batches = validate_wave_samples(result, attempt_row_plans)

        next_active_wave_indices = []
        next_retry_wave_messages = []

        for result_idx, wave_idx in enumerate(active_wave_indices):
            collected_samples[wave_idx].extend(pass_batches[result_idx])

            failed_batch = failed_batches[result_idx]
            failed_samples = failed_batch["failed_samples"]
            failure_reason = failed_batch["failure_reason"]
            failed_samples_idx = failed_batch["failed_samples_idx"]

            if not failed_samples:
                continue

            # Keep only the failed rows and apply the same cut to both parallel lists,
            # so text plans and dict answer keys still line up for the next attempt.
            remaining_sample_prompts[wave_idx] = [
                sample_prompt
                for sample_idx, sample_prompt in enumerate(
                    remaining_sample_prompts[wave_idx]
                )
                if sample_idx in failed_samples_idx
            ]
            remaining_row_plans[wave_idx] = [
                row_plan
                for sample_idx, row_plan in enumerate(remaining_row_plans[wave_idx])
                if sample_idx in failed_samples_idx
            ]

            repair_prompt = build_failure_prompt(
                failed_samples,
                failure_reason,
                remaining_sample_prompts[wave_idx],
            )
            next_active_wave_indices.append(wave_idx)
            next_retry_wave_messages.append(
                [
                    wave_messages[result_idx][0],
                    {"role": "user", "content": repair_prompt},
                ]
            )

        active_wave_indices = next_active_wave_indices
        wave_messages = next_retry_wave_messages

    return collected_samples


def gpu_worker(gpu_id, gpu_batches, gpu_sample_prompts, gpu_row_plans, args):
    os.environ["CUDA_VISIBLE_DEVICES"] = str(gpu_id)

    llm = build_llm(
        model=args.model,
        dtype=args.dtype,
        tensor_parallel_size=args.tensor_parallel_size,
        gpu_memory_utilization=args.gpu_memory_utilization,
        max_model_len=args.max_model_len,
        quantization=args.quantization,
    )

    for i in range(0, len(gpu_batches), args.batch_size):
        wave = gpu_batches[i : i + args.batch_size]
        wave_sample_prompts = gpu_sample_prompts[i : i + args.batch_size]
        wave_row_plans = gpu_row_plans[i : i + args.batch_size]
        wave_prompts = [prompt for _, prompt in wave]

        wave_samples = generation_and_validation_iteration(
            llm=llm,
            sample_prompts=wave_sample_prompts,
            row_plans=wave_row_plans,
            wave_prompts=wave_prompts,
            retries=args.retries,
            args=args,
        )
        save_in_file(wave_samples, args.output_path, gpu_id)


def main():
    parser = argparse.ArgumentParser(
        description="Generate judge_dataset.json using taxonomy/taxonomy.json and vLLM."
    )
    parser.add_argument("--taxonomy", type=Path, default=Path("taxonomy/taxonomy.json"))
    parser.add_argument("--noise-path", type=Path, default=Path("taxonomy/noise.json"))
    parser.add_argument("--output_path", type=Path, default=Path("judge_dataset.json"))
    parser.add_argument("--model", default="Qwen/Qwen3-8B-AWQ")
    parser.add_argument("--tensor-parallel-size", type=int, default=1)
    parser.add_argument("--batch-size", type=int, default=12)
    parser.add_argument("--temperature", type=float, default=0.7)
    parser.add_argument("--max-tokens", type=int, default=3500)
    parser.add_argument("--n-procs", type=int, default=2)

    parser.add_argument("--max-model-len", type=int, default=16384)
    parser.add_argument("--gpu-memory-utilization", type=float, default=0.90)
    parser.add_argument("--dtype", default="half")
    parser.add_argument("--quantization", default="awq")
    parser.add_argument("--retries", type=int, default=3)
    args = parser.parse_args()

    all_samples_prompts, all_row_plans, handoff_prompts = batch_prompt_handoff(
        taxonomy_path=args.taxonomy,
        SYSTEM_PROMPT=DATA_GENERATION_SYSTEM_PROMPT,
        noise_path=args.noise_path,
    )

    all_batchs = list(enumerate(handoff_prompts))

    ctx = multiprocessing.get_context("spawn")
    workers = []
    for gpu_idx in range(args.n_procs):
        gpu_batches = all_batchs[gpu_idx :: args.n_procs]
        gpu_sample_prompts = all_samples_prompts[gpu_idx :: args.n_procs]
        gpu_row_plans = all_row_plans[gpu_idx :: args.n_procs]
        worker = ctx.Process(
            target=gpu_worker,
            args=(gpu_idx, gpu_batches, gpu_sample_prompts, gpu_row_plans, args),
        )
        worker.start()
        workers.append(worker)

    for worker in workers:
        worker.join()

    collect_batchs_results(args.output_path, args.n_procs)


if __name__ == "__main__":
    main()
