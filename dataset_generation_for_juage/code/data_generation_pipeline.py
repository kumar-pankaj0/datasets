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
        if lines and lines[-1] == "```":
            lines = lines[-1]

        text = "\n".join(lines)

    try:
        data = json.load(text)
    except json.JSONDecodeError as err:
        return None, f"Invalid JSON: {err}"

    return data, ""


def generate(llm, messages):
    from vllm import SamplingParams

    sampling_params = SamplingParams(
        temperature=temperature, top_p=0.9, max_tokens=max_tokens
    )

    raw_response = llm.chat(
        messages=[messages],
        sampling_params=sampling_params,
        chat_template_kwargs={"enable_thinking": False},
    )
    # TODO : want to update parse_json for vllm batch generation 
    response = parse_json(raw_response)
    return response


def validate_batch_samples():
    pass


def get_batch_information():
    pass


def build_failure_prompt(
    failed_samples,
    failure_reason, 
    each_sample_prompt
):
    # TODO correct the variable name and enhacne the prompt that we append 
    failed_samples_prompts = [] 
    failed_sample_base_prompt = remove_faild_sample_prompt(each_sample_prompt)
    for failed_sample , sample_failure_reason, failed_sample_base_prompt in zip(
        failed_samples, failure_reason, each_sample_prompt
    ):
        failed_samples_prompts.append(
        f"{failed_sample}  \n\n\ {failed_sample_base_promp} \n\n  {failure_reason}"
    )
    
    return failed_samples_prompts 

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

    def build_samples_description(batch_idx, batch_object):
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

        score_pool = [
            int(score_str)
            for score_str, bounds in batch_object["score_ranges"].items()
            for _ in range(bounds[0])
        ]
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
        for idx, slot in enumerate(row_slots):
            scenario = subdomains[idx % len(subdomains)]

            none_dim = "errors_fixed"
            # If this broken row has no named mistake ("none"), pick the next column in none_dims so all 4 columns share mistakes equally
            if slot["anchor_score"] < 9 and slot["failure_mode"] == "none":
                none_dim = none_dims[none_idx % len(none_dims)]
                none_idx += 1
            scores = _build_row_scores(
                slot["anchor_score"], slot["failure_mode"], rng, none_dim
            )

            if slot["is_clean"]:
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
        description = (
            header
            + "\n\n### Active Noise Rules & Examples\n"
            + "\n".join(noise_lines)
            + "\n\n### Row-by-Row Plan\n"
            + "\n".join(row_lines)
        )
        return row_lines, description

    all_samples_prompts = []
    handoff_prompts = []
    for batch_idx, batch_object in enumerate(taxonomy):
        row_lines, samples_descriptions = build_samples_description(
            batch_idx, batch_object
        )
        handoff_prompt = SYSTEM_PROMPT + "\n\n" + samples_descriptions
        all_samples_prompts.append(row_lines)
        handoff_prompts.append(handoff_prompt)

    return all_samples_prompts, handoff_prompts


def collect_batchs_results():
    collect_sample_from_both_gpu_file()
    save_in_one_file()
    print_statement() 
    return None 

def save_in_file():
    pass


def generation_and_validation_iteration(
    llm,
    sample_prompts: list[list[str]],
    wave_prompts: list[str],
    retries,
):

    def get_base_message(handoff_prompt):
        return [
            {"role": "system", "content": handoff_prompt},
            {"role": "user", "content": DATA_GENERATION_USER_PROMPT},
        ]

    remaining_sample_prompts = [list(plans) for plans in sample_prompts]
    active_wave_indices = list(range(len(wave_prompts)))
    wave_messages = [
        get_base_message(handoff_prompt)
        for handoff_prompt in wave_prompts
    ]

    collected_samples = {wave_idx: [] for wave_idx in active_wave_indices}

    for i in range(1, retries + 1):
        if not active_wave_indices:
            break
        print(f"try : {i}/{retries} | active batches: {len(active_wave_indices)}")

        result = generate(
            llm=llm, messages=wave_messages
        )
        failed_batches, pass_batches = validate_batch_samples(result)

        next_active_wave_indices = []
        next_retry_wave_messages = []

        for result_idx, wave_idx in enumerate(active_wave_indices):
            collected_samples[wave_idx].extend(pass_batches[result_idx])

            failed_batch = failed_batches[result_idx]
            failed_samples = failed_batch['failed_samples']
            failure_reason = failed_batch['failure_reason']
            failed_samples_idx = failed_batch['failed_samples_idx']

            if not failed_samples:
                continue

            remaining_sample_prompts[wave_idx] = [
                sample_prompt
                for sample_idx, sample_prompt in enumerate(remaining_sample_prompts[wave_idx])
                if sample_idx in failed_samples_idx
            ]

            repair_prompts = build_failure_prompt(
                failed_samples,
                failure_reason,
                remaining_sample_prompts[wave_idx],
            )
            next_active_wave_indices.append(wave_idx)
            next_retry_wave_messages.append(
                [
                    wave_messages[result_idx][0],
                    {"role": "user", "content": repair_prompts},
                ]
            )

        active_wave_indices = next_active_wave_indices
        wave_messages = next_retry_wave_messages

    return collected_samples

def gpu_worker(gpu_id, gpu_batches, gpu_sample_prompts, args):
    os.environ['CUDA_VISIBLE_DEVICES'] = str(gpu_id)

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
        wave_prompts = [prompt for _, prompt in wave]

        wave_samples = generation_and_validation_iteration(
            llm=llm,
            sample_prompts=wave_sample_prompts,
            wave_prompts=wave_prompts,
            retries=args.retries,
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


    all_samples_prompts, handoff_prompts = batch_prompt_handoff(
        taxonomy_path=args.taxonomy,
        SYSTEM_PROMPT=DATA_GENERATION_SYSTEM_PROMPT,
        noise_path=args.noise_path,
    )

    all_batchs = list(enumerate(handoff_prompts))

    ctx = multiprocessing.get_context("spawn")
    workers = [] 
    for gpu_idx in range(args.n_procs):
        gpu_batches = all_batchs[gpu_idx::args.n_procs]
        gpu_sample_prompts = all_samples_prompts[gpu_idx::args.n_procs]
        worker = ctx.Process(
            target= gpu_worker, 
            args = (gpu_idx,gpu_batches,gpu_sample_prompts,args)
        )
        worker.start()
        workers.append(worker)

    for worker in workers:
        worker.join() 

    collect_batchs_results(args.output_path, args.n_procs)


if __name__ == "__main__":
    main()
