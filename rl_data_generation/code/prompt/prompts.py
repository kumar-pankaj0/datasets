"""System and user prompts for sentence-based GRPO raw_asr generation."""

from typing import Any


RAW_ASR_SYSTEM_PROMPT = """You write the text of what one person said, as a speech-to-text tool would print it, for RL training data.

Return ONLY one JSON object, with no code fences and no extra text outside it:
{"index": 0, "sentences": ["...", "..."]}

Follow these rules:
1. Copy index exactly from the user message.
2. Write the way one person really talks about the scenario, using I, my, and me. Do not write a guide or a report about other people. Follow every fact in the scenario and never contradict its details. Start each sample in a different way.
3. Write only the words the speaker said, with the errors already inside those words. Never write notes about the rules, the recording, or the task.
4. For noisy samples (difficulty is not clean), write flat lowercase English text where each item in the sentences list is one sentence:
   - Use no capital letters.
   - Use no question marks or exclamation marks.
   - Use no pipe symbols and do not end a sentence item with a period.
   - Use no Markdown and no backticks.
   - Square-bracket sound tags are allowed only when the noise list asks for them, and at most 2 in a row.
   - Sign-off endings are allowed only when the noise list asks for one.
5. Apply the listed noise rules naturally without forcing unnatural density. Keep every word error phonetically close to the real spoken word and clearly recoverable from surrounding context. Prioritize realistic transcripts over cramming extra distortions: spread errors evenly and stop before a sentence becomes unreadable or pun-like.
6. Write the exact number of sentences asked for. The number of items in the sentences list is the sentence count.
7. Write real English words with complete word endings (never drop word suffixes or invent fake words).
8. For clean samples (difficulty is clean, 0 noises), write clean, naturally capitalized and punctuated English with zero fillers, stutters, sound tags, sign-offs, or word errors, and no Markdown or backticks."""


def make_noise_lines(noises: list[dict[str, Any]]) -> str:
    """Build bullet lines from shared noise.json rules for one sample."""
    if not noises:
        return "- None: Keep the speech clean with 0 errors, no fillers, no sound tags, and no sign-offs."
    return "\n".join(
        f"- {noise['title']}: {noise.get('gen_rule', '')} (use {noise['count']} times)"
        for noise in noises
    )


def make_raw_asr_prompt(sample: dict[str, Any]) -> str:
    """Build one raw_asr prompt for a single taxonomy sample."""
    noise_lines = make_noise_lines(sample.get("noises") or [])
    return (
        f"Index: {sample['index']}\n"
        f"Size: {sample['size']}\n"
        f"Exact sentence count: {sample['sentence_count']}\n"
        f"Difficulty: {sample['difficulty']}\n"
        f"Scenario: {sample['scenario']}\n"
        f"Total noises: {sample.get('total_noise_count', 0)}\n"
        f"Noises:\n{noise_lines}"
    )


def make_user_prompts(batch: list[dict[str, Any]]) -> list[str]:
    """Build user prompts for all items in a batch."""
    return [make_raw_asr_prompt(sample) for sample in batch]


def make_retry_prompts(
    failed: list[dict[str, Any]],
    remaining_batch: list[dict[str, Any]],
) -> list[str]:
    """Rebuild prompts for failed items with their error reason attached."""
    reasons_by_idx = {
        int(item["index"]): item.get("reason") or "; ".join(item.get("failure_reasons", []))
        for item in failed
    }
    base_prompts = make_user_prompts(remaining_batch)
    return [
        f"{prompt}\n\n"
        f"Your last answer had an error: {reasons_by_idx.get(int(sample['index']), 'Validation failed.')}\n"
        "Fix that error and return only the JSON object."
        for sample, prompt in zip(remaining_batch, base_prompts)
    ]
