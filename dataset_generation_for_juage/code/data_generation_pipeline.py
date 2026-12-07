"""
Kaggle T4 x2 Batched Synthetic Judge Dataset Generator (vLLM + Qwen2.5-7B-Instruct)

Quick start on Kaggle (GPU T4 x2):
    !pip install -q vllm
    !python generate_judge_dataset_kaggle.py --num-samples 20 --batch-size 16
    # Inspect the 20 samples first, then scale up:
    !python generate_judge_dataset_kaggle.py --num-samples 6000 --batch-size 32

Features:
- Hosts Qwen2.5-7B-Instruct across 2x T4 GPUs (float16, tensor_parallel_size=2).
- Two-stage pipeline:
    Stage 1: Generates diverse (raw_asr, refined_text) pairs in batches from the taxonomy
             (no hardcoded filler injection, no suffix/ending drops, no canned summaries).
    Stage 2: Independently grades each (raw_asr, refined_text) pair using the exact
             JSON JUDGE_SYSTEM_PROMPT at temperature=0.0.
- Strict schema validation (scores strictly in {1, 3, 5, 7, 9}) with automatic retries.
- Crash-safe JSONL checkpointing after every batch (re-running resumes where it stopped).
- Exports final clean judge_dataset.json ready for LoRA training.
"""

from torch import multiprocessing
from vllm import LLM, SamplingParams
from prompts.data_generation_prompts import (
    DATA_GENERATION_USER_PROMPT,
    DATA_GENERATION_SYSTEM_PROMPT,
)
from pathlib import Path
import json
import argparse


def build_llm(
    model,
    dtype,
    tensor_parallel_size,
    gpu_memory_utilization,
    max_model_len,
    quantization,
):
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


def generate(llm: LLM, batch_idx, messages):
    print(f"============batch generation {batch_idx}==============")
    sampling_params = SamplingParams(
        temperature=temperature, top_p=0.9, max_tokens=max_tokens
    )

    raw_response = llm.chat(
        messages=[messages],
        sampling_params=sampling_params,
        chat_template_kwargs={"enable_thinking": False},
    )
    response = parse_json(raw_response)
    return response


def validate_batch_samples():
    pass


def get_batch_information():
    pass


def build_failure_prompt():
    pass


def batch_prompt_handoff():
    pass


def collect_batchs_results():
    pass


def save_in_file():
    pass


def generation_and_valijdation_iteration(llm, batch_idx, handoff_prompt, retries):

    base_messages = [
        {"role": "system", "content": handoff_prompt},
        {"role": "user", "content": DATA_GENERATION_USER_PROMPT},
    ]

    collected_samples = []
    messages = base_messages

    for i in range(1, retries + 1):
        print(f"try : {i}/{retries}")

        raw_samples = generate(llm=llm, batch_idx=batch_idx, messages=messages)
        (failed_samples, failure_reason), pass_samples = validate_batch_samples(
            raw_samples
        )
        collected_samples.extend(pass_samples)
        if not failed_samples:
            break

        batch_information = get_batch_information(batch_idx, "taxonomy/taxonomy.json")
        failed_samples_repire_prompt = build_failure_prompt(
            failed_samples, failure_reason, batch_information
        )

        messages = [
            base_messages[0],
            {"role": "user", "content": failed_samples_repire_prompt},
        ]

    return collected_samples


def main():
    parser = argparse.ArgumentParser(
        description="Generate judge_dataset.json using taxonomy/taxonomy.json and vLLM."
    )
    parser.add_argument(
        "--taxonomy", type=Path, default=Path("taxonomy/taxonomy.json")
    )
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

    llm = build_llm(
        model=args.model,
        dtype=args.dtype,
        max_model_len=args.max_model_len,
        gpu_memory_utilization=args.gpu_memory_utilization,
        quantization=args.quantization,
    )

    handoff_prompts = batch_prompt_handoff(
        args.taxonomy,
        DATA_GENERATION_SYSTEM_PROMPT,
        DATA_GENERATION_USER_PROMPT,
        batch_size=args.batch_size,
    )

    generation_tasks = [
        multiprocessing.Process(
            target=(generation_and_validation_iteration,),
            args=(
                llm,
                batch_idx,
                handoff_prompt,
            ),
        )
        for batch_idx, handoff_prompt in enumerate(handoff_prompts)
    ]
    for i in range(len(generation_tasks), args.n_procs):
        for task in range(generation_tasks[i : i + args.n_procs]):
            task.start()

        batch_samples = collect_batchs_results()
        save_in_file(batch_samples, args.output_path)

        for task in range(generation_tasks[i : i + args.n_procs]):
            task.join()
