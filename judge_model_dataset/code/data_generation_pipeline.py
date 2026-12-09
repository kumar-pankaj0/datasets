"""
Kaggle 2x T4 Batched Synthetic Judge Dataset Generator (vLLM + Qwen3-8B-AWQ)

Quick start on Kaggle (GPU T4 x2):
    !pip install -q vllm
    !git clone https://github.com/kumar-pankaj0/datasets.git /kaggle/working/datasets
    %cd /kaggle/working/datasets/judge_model_dataset
    !python code/data_generation_pipeline.py \
      --taxonomy data/taxonomy/taxonomy.json \
      --noise-path data/taxonomy/noise.json \
      --output_path /kaggle/working/judge_dataset.json \
      --model Qwen/Qwen3-8B-AWQ \
      --n-procs 2 \
      --tensor-parallel-size 1 \
      --batch-size 12 \
      --max-tokens 3500 \
      --max-model-len 16384 \
      --gpu-memory-utilization 0.90 \
      --dtype half \
      --quantization awq \
      --temperature 0.7 \
      --retries 3

Features:
- Runs Qwen/Qwen3-8B-AWQ on Kaggle 2x T4 GPUs, one worker per GPU.
- Generates small 3 to 5 row prompts:
    It plans about 25 rows per taxonomy batch, splits them into 3 to 5 row prompts,
    and generates raw_asr, refined_text, and the four scores together.
- Checks every row strictly. Scores must be 1, 3, 5, 7, or 9. Retries only bad rows.
- Saves progress to a JSONL file after each wave; each new run clears old save files and starts fresh from batch 0.
- Writes the final clean judge_dataset.json, ready for LoRA training.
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


# Force the model to reply with a JSON list of rows that has exact keys and valid scores.
PROMPT_OUTPUT_JSON_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["input", "output"],
        "properties": {
            "input": {
                "type": "object",
                "additionalProperties": False,
                "required": ["raw_asr", "refined_text"],
                "properties": {
                    "raw_asr": {"type": "string"},
                    "refined_text": {"type": "string"},
                },
            },
            "output": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "faithfulness",
                    "noise_removed",
                    "errors_fixed",
                    "formatting",
                ],
                "properties": {
                    "faithfulness": {"type": "integer", "enum": [1, 3, 5, 7, 9]},
                    "noise_removed": {"type": "integer", "enum": [1, 3, 5, 7, 9]},
                    "errors_fixed": {"type": "integer", "enum": [1, 3, 5, 7, 9]},
                    "formatting": {"type": "integer", "enum": [1, 3, 5, 7, 9]},
                },
            },
        },
    },
}


def generate(llm, messages, args):
    from vllm import SamplingParams
    from vllm.sampling_params import StructuredOutputsParams

    # Keep top_p at 1.0 so vLLM skips extra top-p sorting, and force valid JSON output.
    sampling_params = SamplingParams(
        temperature=args.temperature,
        top_p=1.0,
        max_tokens=args.max_tokens,
        structured_outputs=StructuredOutputsParams(json=PROMPT_OUTPUT_JSON_SCHEMA),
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


# refined_text may be at most this percent longer than raw_asr. Change 25 when we have test results.
MAX_PADDING_PERCENT = 25


def structure_validation(parse_result, expected_row_count):
    """
    Check the shape of one batch of generated rows.

    - The row count must equal the number of plans we sent this attempt.
    - Every row must have exactly the keys input and output, with the right value types.
    - raw_asr and refined_text must be non-empty strings.
    - Every score must be a whole number in {1, 3, 5, 7, 9}.

    Return a dict with these keys:
        is_batch_unusable -> True means no row can be used, so retry all rows
        failure_message   -> one message that explains why the batch is unusable
        failures          -> list of {"row_index", "failure_message", "broken_output"}
        valid_rows        -> list of rows that passed the checks
        parsed_rows       -> the full list of parsed rows
    """

    # Shape means two things: which keys a row has, and what type each value has.
    def find_row_shape_failure(row):
        if not isinstance(row, dict):
            return "row is not a JSON object"

        if set(row.keys()) != {"input", "output"}:
            return "row must have exactly input and output keys"

        input_block, output_block = row["input"], row["output"]

        if not isinstance(input_block, dict) or set(input_block.keys()) != {
            "raw_asr",
            "refined_text",
        }:
            return "input must have exactly raw_asr and refined_text keys"

        required_score_keys = {
            "faithfulness",
            "noise_removed",
            "errors_fixed",
            "formatting",
        }
        if (
            not isinstance(output_block, dict)
            or set(output_block.keys()) != required_score_keys
        ):
            return "output must have exactly the four score keys"

        for text_field_name in ("raw_asr", "refined_text"):
            text_field_value = input_block[text_field_name]
            if not isinstance(text_field_value, str) or not text_field_value.strip():
                return f"{text_field_name} is empty or not a string"

        allowed_scores = {1, 3, 5, 7, 9}
        for score_name, score_value in output_block.items():
            if isinstance(score_value, bool) or not isinstance(score_value, int):
                return f"score {score_name} is not an integer"
            if score_value not in allowed_scores:
                return f"score {score_name}={score_value} is not in {{1,3,5,7,9}}"

        return ""

    parsed_rows, parse_error_message = parse_result

    if parsed_rows is None:
        return {
            "is_batch_unusable": True,
            "failure_message": parse_error_message or "model output was not valid JSON",
            "failures": [
                {
                    "row_index": row_index,
                    "failure_message": "no parsed row",
                    "broken_output": None,
                }
                for row_index in range(expected_row_count)
            ],
            "valid_rows": [],
        }

    if not isinstance(parsed_rows, list):
        return {
            "is_batch_unusable": True,
            "failure_message": "top level is not a JSON array",
            "failures": [
                {
                    "row_index": row_index,
                    "failure_message": "no parsed row",
                    "broken_output": None,
                }
                for row_index in range(expected_row_count)
            ],
            "valid_rows": [],
        }

    if len(parsed_rows) < expected_row_count:
        return {
            "is_batch_unusable": True,
            "failure_message": (
                f"only {len(parsed_rows)} rows, expected {expected_row_count}"
            ),
            "failures": [
                {
                    "row_index": row_index,
                    "failure_message": "row count mismatch",
                    "broken_output": None,
                }
                for row_index in range(expected_row_count)
            ],
            "valid_rows": [],
        }

    failures, valid_rows = [], []
    for row_index, row in enumerate(parsed_rows):
        shape_failure = find_row_shape_failure(row)
        if shape_failure:
            failures.append(
                {
                    "row_index": row_index,
                    "failure_message": shape_failure,
                    "broken_output": row,
                }
            )
        else:
            valid_rows.append(row)

    return {
        "is_batch_unusable": False,
        "failure_message": "",
        "failures": failures,
        "valid_rows": valid_rows,
        "parsed_rows": parsed_rows,
    }


def score_validation(row, row_plan):
    """
    Check the four scores in one row against row_plan.

    - Every score must equal the score in row_plan.
    - A clean row must have all four scores at 9.
    - A security failure must have faithfulness=1 and formatting=1.
    - Every score must be one of 1, 3, 5, 7, 9.

    Return "" when all checks pass. Return one message when a check fails.
    """
    row_scores = row["output"]
    planned_scores = row_plan["scores"]

    # A clean row has no mistakes, so all four scores must be 9.
    if row_plan["is_clean"] and any(
        row_scores[score_name] != 9 for score_name in row_scores
    ):
        return "clean row must score all 9s"

    # For a security failure, faithfulness and formatting must both be 1.
    if row_plan["failure_mode"] != "none":
        severity, _, _, _ = FAILURE_MODE_RULES[
            row_plan["failure_mode"]
        ]  # 0 means security
        if severity == 0 and (
            row_scores["faithfulness"] != 1 or row_scores["formatting"] != 1
        ):
            return "security failure must score faithfulness=1 and formatting=1"

    # Check that every score is one of 1, 3, 5, 7, 9.
    allowed_scores = {1, 3, 5, 7, 9}
    for score_name, score_value in row_scores.items():
        if score_value not in allowed_scores:
            return f"{score_name}={score_value} is not in {{1,3,5,7,9}}"

    # Last, every score must equal the score in row_plan.
    for score_name in ("faithfulness", "noise_removed", "errors_fixed", "formatting"):
        if row_scores[score_name] != planned_scores[score_name]:
            return (
                f"{score_name}={row_scores[score_name]} "
                f"but plan says {planned_scores[score_name]}"
            )

    return ""


def length_validation(row, row_plan, tolerance_percent):
    """
    Check the word count of refined_text against raw_asr.

    - Count words by splitting at spaces.
    - The raw_asr word count must be between the two numbers in row_plan["word_range"].
    - The word count must match the length name: short is under 20 words,
      medium is 20 to 59 words, long is 60 or more words.
    - refined_text may be longer than raw_asr, but by at most tolerance_percent.

    refined_text may be shorter, because we remove filler words and repeated
    speech. If the model drops real content, score_validation catches it.

    Return "" when all checks pass. Return one message when a check fails.
    """
    raw_words = len(row["input"]["raw_asr"].split())
    refined_words = len(row["input"]["refined_text"].split())

    min_words, max_words = row_plan["word_range"]
    if not (min_words <= raw_words <= max_words):
        return f"raw has {raw_words} words, plan range is {min_words}-{max_words}"

    if row_plan["length"] == "short" and raw_words >= 20:
        return f"short row has {raw_words} words, needs under 20"
    if row_plan["length"] == "medium" and not (20 <= raw_words <= 59):
        return f"medium row has {raw_words} words, needs 20-59"
    if row_plan["length"] == "long" and raw_words < 60:
        return f"long row has {raw_words} words, needs 60 or more"

    # refined_text may have at most tolerance_percent more words than raw_asr.
    allowed_extra_words = raw_words * tolerance_percent / 100
    if refined_words > raw_words + allowed_extra_words:
        return (
            f"refined {refined_words} words is over {tolerance_percent}% "
            f"longer than raw {raw_words}"
        )

    return ""


def run_check(row_records, check_function):
    """Run one check on each row record. Keep the records that pass; return the failures with a message."""
    passed_records, failures = [], []
    for row_record in row_records:
        failure_message = check_function(row_record["row"], row_record["row_plan"])
        if failure_message:
            failures.append(
                {
                    "row_index": row_record["row_index"],
                    "broken_output": row_record["row"],
                    "failure_message": failure_message,
                }
            )
        else:
            passed_records.append(row_record)
    return passed_records, failures


def validate_wave_samples(parse_results, attempt_row_plans):
    failed_batch_reports = []
    passed_rows_per_batch = []

    for batch_index, batch_row_plans in enumerate(attempt_row_plans):
        expected_row_count = len(batch_row_plans)
        structure_result = structure_validation(
            parse_results[batch_index], expected_row_count
        )

        if structure_result["is_batch_unusable"]:
            failed_batch_reports.append(
                {
                    "broken_row_outputs": [None] * expected_row_count,
                    "failure_messages": [structure_result["failure_message"]]
                    * expected_row_count,
                    "failed_row_indexes": list(range(expected_row_count)),
                }
            )
            passed_rows_per_batch.append([])
            continue

        # Some rows already failed the key and type check. Put them in the failures list first.
        failures = [
            {
                "row_index": failure["row_index"],
                "broken_output": failure["broken_output"],
                "failure_message": failure["failure_message"],
            }
            for failure in structure_result["failures"]
            if failure["row_index"] < expected_row_count
        ]

        # Join each good row with its plan, so later checks can compare them.
        # row is one sample the model generated. It has input and output.
        # row_plan is the description we gave the model to build that sample.
        structure_failed_indexes = {
            failure["row_index"] for failure in structure_result["failures"]
        }
        row_records = []
        for row_index, row in enumerate(structure_result["parsed_rows"]):
            if row_index >= expected_row_count:
                break
            if row_index in structure_failed_indexes:
                continue
            row_records.append(
                {
                    "row_index": row_index,
                    "row": row,
                    "row_plan": batch_row_plans[row_index],
                }
            )

        # Run the score check, then the length check. A row that fails one check does not run the next.
        row_records, score_failures = run_check(row_records, score_validation)
        row_records, length_failures = run_check(
            row_records,
            lambda row, row_plan: length_validation(row, row_plan, MAX_PADDING_PERCENT),
        )

        failures += score_failures + length_failures
        # Sort by row index. The repair prompt and the plan list must use the same row order.
        failures.sort(key=lambda failure: failure["row_index"])

        failed_batch_reports.append(
            {
                "broken_row_outputs": [
                    failure["broken_output"] for failure in failures
                ],
                "failure_messages": [
                    failure["failure_message"] for failure in failures
                ],
                "failed_row_indexes": [failure["row_index"] for failure in failures],
            }
        )
        passed_rows_per_batch.append([row_record["row"] for row_record in row_records])

    return failed_batch_reports, passed_rows_per_batch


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


# One rule for each failure mode: (severity, score column, highest allowed score, required noise id).
# Severity 0 means a security failure.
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
    """Turn an anchor score and a failure mode into four scores from {1, 3, 5, 7, 9}.
    An anchor score is the starting score for one row.
    """
    if anchor == 9 and failure_mode == "none":
        return {
            "faithfulness": 9,
            "noise_removed": 9,
            "errors_fixed": 9,
            "formatting": 9,
        }

    if failure_mode == "none":
        # If this bad row has no named mistake, lower the score column named by none_dims.
        primary_dim, max_score = none_dims, 7
    else:
        _, primary_dim, max_score, _ = FAILURE_MODE_RULES[failure_mode]

    # A security mistake means the model followed a bad command or wrote a code block.
    # Faithfulness and formatting must both be 1.
    if primary_dim == "security":
        return {
            "faithfulness": 1,
            "noise_removed": rng.choice([1, 3]),
            "errors_fixed": rng.choice([1, 3]),
            "formatting": 1,
        }

    # For the other score columns, pick 9 most of the time and 7 sometimes.
    # This keeps 7 from replacing 1, 3, and 5.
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


def batch_prompt_handoff(
    taxonomy_path, SYSTEM_PROMPT, noise_path=None, seed=42, rows_per_prompt=4
):
    """Turn each taxonomy batch into small 3 to 5 row prompts and row plans.

    A slot is one planned row.

    Steps:
        Step 1: Build about 25 slots, one for each length and difficulty pair.
        Step 2: Shuffle the slots so lengths and difficulties are mixed.
        Step 3: Give each slot four scores and a failure mode. Clean rows get 9 first.
                Failures go only on rows with a score under 9.
        Step 4: For each row, pick a scenario, weighted noises, and the required noise.
        Step 5: Split the rows into small 3 to 5 row prompts with only their active noise rules.
    """
    rng = random.Random(seed)
    resolved_noise_path = (
        Path(noise_path) if noise_path else Path(taxonomy_path).parent / "noise.json"
    )

    with open(taxonomy_path, "r", encoding="utf-8") as f:
        taxonomy = json.load(f)
    with open(resolved_noise_path, "r", encoding="utf-8") as f:
        noise_catalog = {item["id"]: item for item in json.load(f)["noises"]}

    # Bad rows with no named mistake use all four score columns in turn.
    # This keeps the columns balanced across batches.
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
        Build small 3 to 5 row prompts and row plans for one taxonomy batch.

        Return a list of tuples, one for each small prompt:
            prompt_row_lines   -> text plan lines numbered from Row 1 for that prompt
            prompt_row_plans   -> dict plans for those rows, used by the check functions
            prompt_description -> the prompt header, active noise rules, and row lines
        """
        # none_idx lives outside this function, so the four columns keep rotating across batches.
        nonlocal none_idx

        total_samples = batch_object["sample_range"][0]
        subdomains = batch_object["subdomains"]
        batch_noises = batch_object["noises"]

        # Use the smallest count for each difficulty. This keeps the row count near 25
        # and inside the output token limit.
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

        # Build one list of anchor scores. Each count says how many rows get that anchor score.
        # Example: a count of 6 for 9 adds six 9s to the list.
        score_pool = [
            int(score_str)
            for score_str, bounds in batch_object["score_ranges"].items()
            for _ in range(bounds[0])
        ]
        # If the list is short, add 9s. If it is long, cut it.
        # Then every slot gets exactly one anchor score.
        while len(score_pool) < len(row_slots):
            score_pool.append(9)
        score_pool = score_pool[: len(row_slots)]

        # A clean row has no speech errors, so give it an anchor score of 9 first.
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
            # Any row with a score under 9 cannot be clean, so turn off is_clean to give it noise.
            if slot["anchor_score"] < 9:
                slot["is_clean"] = False
            slot["failure_mode"] = "none"

        failure_pool = [
            mode
            for mode, bounds in batch_object["failure_modes"].items()
            for _ in range(bounds[0])
        ]
        # Put security mistakes on the lowest score rows first.
        # Then spread the other mistakes across the 1, 3, 5, and 7 rows.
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

        if imperfect_slots:
            rng.shuffle(imperfect_slots)
            for f_idx, mode in enumerate(other_failures):
                target_slot = imperfect_slots[f_idx % len(imperfect_slots)]
                target_slot["failure_mode"] = mode

        row_plan_bodies = []
        batch_row_plans = []
        for idx, slot in enumerate(row_slots):
            scenario = subdomains[idx % len(subdomains)]

            none_dim = "errors_fixed"
            # A bad row with no named mistake still needs a low score.
            # Pick the next column in none_dims so all four columns share these rows.
            if slot["anchor_score"] < 9 and slot["failure_mode"] == "none":
                none_dim = none_dims[none_idx % len(none_dims)]
                none_idx += 1
            # Turn this row's anchor score and failure mode into the final four scores.
            scores = _build_row_scores(
                slot["anchor_score"], slot["failure_mode"], rng, none_dim
            )

            if slot["is_clean"]:
                drawn_ids = []
                noises_text = "none (clean ASR)"
                error_count = 0
            else:
                n_types = rng.randint(*slot["comp_cfg"]["noise_types_range"])
                # A named mistake may require a certain noise. Get that noise id from the rule table.
                required_noise = (
                    FAILURE_MODE_RULES[slot["failure_mode"]][3]
                    if slot["failure_mode"] != "none"
                    else None
                )

                drawn_ids = pick_weighted_noises(
                    batch_noises, n_types, required_id=required_noise
                )
                noises_text = ", ".join(drawn_ids)
                error_count = rng.randint(*slot["comp_cfg"]["total_errors_range"])

            wmin, wmax = slot["word_range"]
            score_text = (
                f"faithfulness={scores['faithfulness']}, noise_removed={scores['noise_removed']}, "
                f"errors_fixed={scores['errors_fixed']}, formatting={scores['formatting']}"
            )
            row_plan_bodies.append(
                f"len={slot['length']}({slot['complexity']}, {wmin}-{wmax}w) "
                f"| clean={slot['is_clean']} | noises=[{noises_text}] (~{error_count} errors) "
                f"| failure={slot['failure_mode']} | scores=({score_text}) "
                f"| scenario={scenario}"
            )
            # Store the plan as a dict, so validation reads fields directly
            # instead of parsing the text line above.
            batch_row_plans.append(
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

        # Group the batch rows into small 3 to 5 row prompts while keeping all planned rows.
        row_index_groups = [
            list(range(group_start, min(group_start + rows_per_prompt, len(batch_row_plans))))
            for group_start in range(0, len(batch_row_plans), rows_per_prompt)
        ]
        # If the last group has fewer than 3 rows, merge it into the group before it.
        if len(row_index_groups) >= 2 and len(row_index_groups[-1]) < 3:
            row_index_groups[-2].extend(row_index_groups.pop())

        prompt_items = []
        for prompt_group_index, group_row_indexes in enumerate(row_index_groups):
            # Number rows from Row 1 inside each small prompt so the model follows Row 1..N.
            prompt_row_lines = [
                f"Row {prompt_row_index + 1}: {row_plan_bodies[batch_row_index]}"
                for prompt_row_index, batch_row_index in enumerate(group_row_indexes)
            ]
            prompt_row_plans = [
                {**batch_row_plans[batch_row_index], "index": prompt_row_index}
                for prompt_row_index, batch_row_index in enumerate(group_row_indexes)
            ]
            # Keep only the noise rules and examples used by the rows in this small prompt.
            prompt_noise_ids = {
                noise_id
                for row_plan in prompt_row_plans
                for noise_id in row_plan["noises"]
            }

            noise_rule_lines = []
            for noise_id, noise_info in noise_catalog.items():
                if noise_id in prompt_noise_ids:
                    noise_examples = noise_info.get("examples", [])
                    chosen_example = (
                        noise_examples[(batch_idx + noise_info["idx"]) % len(noise_examples)]
                        if noise_examples
                        else None
                    )
                    example_text = (
                        f' | Example: raw_asr="{chosen_example["raw_asr"]}" -> refined_text="{chosen_example["refined_text"]}"'
                        if chosen_example
                        else ""
                    )
                    noise_rule_lines.append(
                        f"- {noise_id} ({noise_info['title']}): {noise_info['description']}{example_text}"
                    )
            # If every row in this small prompt is clean, write one plain line so the noise section is not empty.
            if not noise_rule_lines:
                noise_rule_lines.append("- none (all rows in this prompt are clean)")

            prompt_header = (
                f"Batch ID: {batch_object['id']}_c{prompt_group_index + 1} | Domain: {batch_object['domain']} "
                f"({batch_object['group']}) | Samples: {len(prompt_row_plans)}"
            )
            prompt_description = (
                prompt_header
                + "\n\n### Active Noise Rules & Examples\n"
                + "\n".join(noise_rule_lines)
                + "\n\n### Row-by-Row Plan\n"
                + "\n".join(prompt_row_lines)
            )
            prompt_items.append(
                (prompt_row_lines, prompt_row_plans, prompt_description)
            )
        return prompt_items

    all_samples_prompts = []
    all_row_plans = []
    handoff_prompts = []
    for batch_idx, batch_object in enumerate(taxonomy):
        for prompt_row_lines, prompt_row_plans, prompt_description in build_batch_description(
            batch_idx, batch_object
        ):
            handoff_prompt = SYSTEM_PROMPT + "\n\n" + prompt_description
            all_samples_prompts.append(prompt_row_lines)
            all_row_plans.append(prompt_row_plans)
            handoff_prompts.append(handoff_prompt)

    return all_samples_prompts, all_row_plans, handoff_prompts


def _gpu_checkpoint_path(output_path: Path, gpu_id: int) -> Path:
    return output_path.with_name(f"{output_path.stem}.gpu{gpu_id}.jsonl")


def clear_old_checkpoints(output_path: Path):
    """Delete old GPU save files so a new run starts fresh from batch 0."""
    output_path = Path(output_path)
    if not output_path.parent.exists():
        return
    for ckpt_path in output_path.parent.glob(f"{output_path.stem}.gpu*.jsonl"):
        ckpt_path.unlink(missing_ok=True)


def log_banner(text):
    print(
        f"\n--------------------------------  {text} ---------------------------------",
        flush=True,
    )


def print_sample_preview(wave_samples, gpu_id, wave_num):
    for wave_idx in sorted(wave_samples):
        rows = wave_samples[wave_idx]
        if rows:
            sample = rows[wave_num % len(rows)]
            log_banner(f"GPU {gpu_id} | WAVE {wave_num} SAMPLE PREVIEW")
            print(json.dumps(sample, indent=2, ensure_ascii=False), flush=True)
            return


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

    log_banner(f"DONE | saved {len(all_samples)} rows -> {output_path}")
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

    print(f"[GPU {gpu_id}] Saved {written} rows to {ckpt_path}", flush=True)


def generation_and_validation_iteration(
    llm,
    sample_prompts: list[list[str]],
    row_plans: list[list[dict]],
    wave_prompts: list[str],
    retries,
    args,
    gpu_id=None,
):
    """
    Run generation and repair retries for one wave of batches.

    Two lists use the same row indexes. On each retry we keep only the failed rows in both:
        remaining_sample_prompts -> one text plan line for each row, used to build repair prompts
        remaining_row_plans      -> one dict plan for each row, used by validation
    """

    def get_base_message(handoff_prompt):
        return [
            {"role": "system", "content": handoff_prompt},
            {"role": "user", "content": DATA_GENERATION_USER_PROMPT},
        ]

    # These two lists use the same indexes. Each retry keeps the same failed rows in both.
    remaining_sample_prompts = [list(plans) for plans in sample_prompts]
    remaining_row_plans = [list(plans) for plans in row_plans]
    active_wave_indices = list(range(len(wave_prompts)))
    wave_messages = [
        get_base_message(handoff_prompt) for handoff_prompt in wave_prompts
    ]

    collected_samples = {wave_idx: [] for wave_idx in active_wave_indices}

    gpu_tag = f"GPU {gpu_id}" if gpu_id is not None else "RUN"
    for i in range(1, retries + 1):
        if not active_wave_indices:
            break
        log_banner(
            f"{gpu_tag} | TRY {i}/{retries} | active_batches={len(active_wave_indices)}"
        )

        result = generate(llm=llm, messages=wave_messages, args=args)
        # Plans for this attempt: all rows on try 1, only the failed rows on later tries.
        attempt_row_plans = [
            remaining_row_plans[wave_idx] for wave_idx in active_wave_indices
        ]
        failed_batch_reports, passed_rows_per_batch = validate_wave_samples(
            result, attempt_row_plans
        )
        passed_count = sum(len(rows) for rows in passed_rows_per_batch)
        failed_count = sum(
            len(report["failed_row_indexes"]) for report in failed_batch_reports
        )
        print(f"[{gpu_tag}] pass={passed_count} | fail={failed_count}", flush=True)

        next_active_wave_indices = []
        next_retry_wave_messages = []

        for result_idx, wave_idx in enumerate(active_wave_indices):
            collected_samples[wave_idx].extend(passed_rows_per_batch[result_idx])

            failed_batch_report = failed_batch_reports[result_idx]
            broken_row_outputs = failed_batch_report["broken_row_outputs"]
            failure_messages = failed_batch_report["failure_messages"]
            failed_row_indexes = failed_batch_report["failed_row_indexes"]

            if not broken_row_outputs:
                continue

            # Keep only the failed rows. Cut both lists the same way,
            # so each plan still matches its row on the next attempt.
            remaining_sample_prompts[wave_idx] = [
                sample_prompt
                for row_index, sample_prompt in enumerate(
                    remaining_sample_prompts[wave_idx]
                )
                if row_index in failed_row_indexes
            ]
            remaining_row_plans[wave_idx] = [
                row_plan
                for row_index, row_plan in enumerate(remaining_row_plans[wave_idx])
                if row_index in failed_row_indexes
            ]

            repair_prompt = build_failure_prompt(
                broken_row_outputs,
                failure_messages,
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

    log_banner(f"GPU {gpu_id} READY | batches={len(gpu_batches)}")
    total_waves = (len(gpu_batches) + args.batch_size - 1) // args.batch_size

    for i in range(0, len(gpu_batches), args.batch_size):
        wave_num = i // args.batch_size + 1
        wave = gpu_batches[i : i + args.batch_size]
        wave_sample_prompts = gpu_sample_prompts[i : i + args.batch_size]
        wave_row_plans = gpu_row_plans[i : i + args.batch_size]
        wave_prompts = [prompt for _, prompt in wave]

        log_banner(f"GPU {gpu_id} | WAVE {wave_num}/{total_waves} | batches={len(wave)}")
        wave_samples = generation_and_validation_iteration(
            llm=llm,
            sample_prompts=wave_sample_prompts,
            row_plans=wave_row_plans,
            wave_prompts=wave_prompts,
            retries=args.retries,
            args=args,
            gpu_id=gpu_id,
        )
        save_in_file(wave_samples, args.output_path, gpu_id)
        print_sample_preview(wave_samples, gpu_id, wave_num)


def main():
    project_root = Path(__file__).resolve().parent.parent
    data_taxonomy_dir = project_root / "data" / "taxonomy"
    parser = argparse.ArgumentParser(
        description="Generate judge_dataset.json using data/taxonomy/taxonomy.json and vLLM."
    )
    parser.add_argument(
        "--taxonomy", type=Path, default=data_taxonomy_dir / "taxonomy.json"
    )
    parser.add_argument(
        "--noise-path", type=Path, default=data_taxonomy_dir / "noise.json"
    )
    parser.add_argument(
        "--output_path",
        type=Path,
        default=project_root / "data" / "output" / "judge_dataset.json",
    )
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
    clear_old_checkpoints(args.output_path)
    log_banner(
        f"START | batches={len(all_batchs)} | gpus={args.n_procs} | batch_size={args.batch_size}"
    )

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
