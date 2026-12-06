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
