import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path
from typing import Any

CODE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = CODE_DIR.parent
DATASETS_DIR = CODE_DIR.parents[1]
for path_entry in (CODE_DIR, DATASETS_DIR):
    if str(path_entry) not in sys.path:
        sys.path.insert(0, str(path_entry))

from llm.api_client import APIClient
from prompt.prompts import (
    RAW_ASR_SYSTEM_PROMPT,
    REFINED_TEXT_SYSTEM_PROMPT,
    make_retry_prompts,
    make_user_prompts,
)

QUICK_TEST_BATCHES = 1

logger = logging.getLogger(__name__)

TAXONOMY_FILE = PROJECT_DIR / "taxonomy" / "taxonomy.json"
RAW_ASR_FILE = PROJECT_DIR / "data" / "generated_raw_asr.jsonl"
REFINED_TEXT_FILE = PROJECT_DIR / "data" / "generated_refined_text.jsonl"
FINAL_DATASET_FILE = PROJECT_DIR / "data" / "generated_sft_dataset.json"


def get_output_file(command):
    """Return the output JSONL file for given command"""
    return RAW_ASR_FILE if command == "raw-asr" else REFINED_TEXT_FILE


def load_samples(command: str) -> list[dict[str, Any]]:
    """Read and return input samples for command using these steps:

    - If command is raw-asr, open TAXONOMY_FILE and read the JSON list.
    - Add sample_id to each sample that does not have one.
    - Otherwise, open RAW_ASR_FILE and read each JSON line into a list.
    - Return the sample list.
    """
    if command == "raw-asr":
        with TAXONOMY_FILE.open("r", encoding="utf-8") as file:
            samples = json.load(file)
        for index, sample in enumerate(samples):
            sample.setdefault("sample_id", f"sample_{index:05d}")
        return samples

    with RAW_ASR_FILE.open("r", encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]


def create_base_message(
    command: str, user_prompts: list[str]
) -> list[list[dict[str, str]]]:
    """Build and return chat messages for command using these steps:

    - Pick RAW_ASR_SYSTEM_PROMPT if command is raw-asr, or REFINED_TEXT_SYSTEM_PROMPT otherwise.
    - Pair that system prompt with each user prompt in user_prompts.
    - Return the list of two-message conversations.
    """
    system_prompt = (
        RAW_ASR_SYSTEM_PROMPT if command == "raw-asr" else REFINED_TEXT_SYSTEM_PROMPT
    )
    return [
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ]
        for prompt in user_prompts
    ]


def _check_one_sample(
    result: dict[str, str | None],
    sample: dict[str, Any],
    command: str,
) -> tuple[dict[str, Any] | None, str]:
    """Check one result against sample using these steps:

    - Return an error if result has an API error, empty output, or length cutoff.
    - If command is refined-text, read sample_id (if JSON) and refined_text and return the valid record.
    - If command is raw-asr, parse output as JSON and check that sample_id matches.
    - Check for a non-empty sentences list whose length matches sample sentence_count.
    - Build and return the valid raw_asr record.
    """
    output = (result.get("output") or "").strip()

    if result.get("error"):
        return None, str(result["error"])
    if result.get("finish_reason") == "length" or not output:
        return None, "Empty or cut-off output."

    if command == "refined-text":
        try:
            data = json.loads(output)
        except json.JSONDecodeError:
            data = None

        if isinstance(data, dict):
            if "sample_id" in data and data["sample_id"] != sample["sample_id"]:
                return (
                    None,
                    f"Expected sample_id {sample['sample_id']}, got {data['sample_id']}.",
                )
            raw_refined = data.get("refined_text")
            refined_text = (
                raw_refined.strip() if isinstance(raw_refined, str) else output
            )
        else:
            refined_text = output
        return {
            "sample_id": sample["sample_id"],
            "raw_asr": sample["raw_asr"],
            "refined_text": refined_text,
        }, ""

    try:
        data = json.loads(output)
    except json.JSONDecodeError as err:
        return None, f"Invalid JSON: {err}"

    if not isinstance(data, dict) or data.get("sample_id") != sample["sample_id"]:
        got_id = data.get("sample_id") if isinstance(data, dict) else None
        return None, f"Expected sample_id {sample['sample_id']}, got {got_id}."

    sentences = data.get("sentences")
    if not isinstance(sentences, list) or not all(
        isinstance(sentence, str) and sentence.strip() for sentence in sentences
    ):
        return None, "Missing sentences list."

    clean_sentences = [sentence.strip() for sentence in sentences]
    if len(clean_sentences) != sample["sentence_count"]:
        return (
            None,
            f"Expected {sample['sentence_count']} sentences, got {len(clean_sentences)}.",
        )

    return {
        "sample_id": sample["sample_id"],
        "size": sample["size"],
        "sentence_count": sample["sentence_count"],
        "category": sample["category"],
        "domain": sample["domain"],
        "scenario": sample["scenario"],
        "raw_asr": " ".join(clean_sentences),
    }, ""


def validate_samples(
    results: list[dict[str, str | None]],
    batch: list[dict[str, Any]],
    command: str,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Check each result in batch and return passed and failed lists using these steps:

    - Loop over each result and sample pair in results and batch.
    - Call _check_one_sample to get either a valid record or an error reason.
    - Add valid records to passed and error items to failed.
    - Return passed and failed lists.
    """
    passed: list[dict[str, Any]] = []
    failed: list[dict[str, str]] = []

    for result, sample in zip(results, batch):
        record, reason = _check_one_sample(result, sample, command)
        if record is not None:
            passed.append(record)
        else:
            failed.append({"sample_id": sample["sample_id"], "reason": reason})

    return passed, failed


def remove_index(
    batch: list[dict[str, Any]], passed: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Remove passed sample_ids from batch and return the remaining samples."""
    passed_ids = {item["sample_id"] for item in passed}
    return [sample for sample in batch if sample["sample_id"] not in passed_ids]


def save_in_file(passed: list[dict[str, Any]], command: str) -> None:
    """Append passed samples to the output JSONL file for command."""
    if not passed:
        return
    output_file = get_output_file(command)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    with output_file.open("a", encoding="utf-8") as file:
        for item in passed:
            file.write(json.dumps(item, ensure_ascii=False) + "\n")


def build_sft_dataset() -> None:
    """Build FINAL_DATASET_FILE from raw_asr and refined_text files using these steps:

    - Read RAW_ASR_FILE and map each sample_id to its raw_asr text.
    - Read REFINED_TEXT_FILE line by line.
    - Join each refined_text with its matching raw_asr by sample_id.
    - Save the list of pairs to FINAL_DATASET_FILE as JSON.
    """
    with RAW_ASR_FILE.open("r", encoding="utf-8") as file:
        raw_by_id = {
            item["sample_id"]: item["raw_asr"]
            for item in (json.loads(line) for line in file if line.strip())
        }
    with REFINED_TEXT_FILE.open("r", encoding="utf-8") as file:
        refined_items = [json.loads(line) for line in file if line.strip()]

    dataset = [
        {"raw_asr": raw_by_id[item["sample_id"]], "refined_text": item["refined_text"]}
        for item in refined_items
        if item["sample_id"] in raw_by_id
    ]
    FINAL_DATASET_FILE.parent.mkdir(parents=True, exist_ok=True)
    with FINAL_DATASET_FILE.open("w", encoding="utf-8") as file:
        json.dump(dataset, file, indent=2, ensure_ascii=False)
    logger.info("Saved %d samples to %s", len(dataset), FINAL_DATASET_FILE)


def _add_generation_args(parser: argparse.ArgumentParser) -> None:
    """Add model, api key, batch size, retries, max tokens, reasoning, and quick_test flags."""
    parser.add_argument(
        "--api-key", type=str, default=None, help="API key for APIClient."
    )
    parser.add_argument(
        "--model", type=str, default=None, help="Model name for APIClient."
    )
    parser.add_argument("--batch-size", type=int, default=10)
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--max-tokens", type=int, default=16384)
    parser.add_argument(
        "--reasoning-effort",
        "--reasoning_effort",
        type=str.lower,
        choices=["none", "low", "medium", "high"],
        default="low",
        help="Thinking level for the API model.",
    )
    parser.add_argument(
        "--quick_test",
        "--quick-test",
        action="store_true",
        help="Stop after 1 batch to check sample quality.",
    )


def parse_args() -> argparse.Namespace:
    """Read command-line flags using these steps:

    - Create subcommands for raw-asr, refined-text, and build.
    - Add model, api-key, batch-size, and retries flags to raw-asr and refined-text.
    - Parse and return the user flags.
    """
    parser = argparse.ArgumentParser(description="Linear SFT data generation pipeline.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    raw_parser = subparsers.add_parser(
        "raw-asr", help="Generate raw_asr from taxonomy."
    )
    _add_generation_args(raw_parser)

    refined_parser = subparsers.add_parser(
        "refined-text", help="Generate refined_text from raw_asr."
    )
    _add_generation_args(refined_parser)

    subparsers.add_parser(
        "build", help="Join raw_asr and refined_text into final JSON."
    )
    return parser.parse_args()


async def main() -> None:
    """Run the selected pipeline command using these steps:

    - Read command-line flags and run build_sft_dataset if the command is build.
    - Load samples for args.command and create APIClient.
    - Split samples into batches, build prompts, and create chat messages.
    - For each retry try, call llm.generate, validate replies, save passed samples, and retry only failed samples.
    """
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
    )
    args = parse_args()
    if args.command == "build":
        build_sft_dataset()
        return

    samples = load_samples(args.command)
    get_output_file(args.command).unlink(missing_ok=True)
    llm = APIClient(
        model=args.model,
        api_key=args.api_key,
        reasoning_effort=args.reasoning_effort,
    )

    for batch_number, start in enumerate(
        range(0, len(samples), args.batch_size), start=1
    ):
        if args.quick_test and batch_number > QUICK_TEST_BATCHES:
            break
        batch = samples[start : start + args.batch_size]
        user_prompts = make_user_prompts(batch, args.command)
        conversation = create_base_message(args.command, user_prompts)

        for retry_number in range(1, args.retries + 1):
            if not conversation:
                break
            results = await llm.generate(
                conversations=conversation,
                temperature=0.7,
                top_p=0.9,
                max_tokens=args.max_tokens,
            )
            passed, failed = validate_samples(results, batch, args.command)
            batch = remove_index(batch, passed)
            save_in_file(passed, args.command)
            logger.info(
                "Batch %d try %d/%d: passed=%d, failed=%d",
                batch_number,
                retry_number,
                args.retries,
                len(passed),
                len(failed),
            )
            for item in failed:
                logger.warning(
                    "Sample %s failed on try %d/%d: %s",
                    item["sample_id"],
                    retry_number,
                    args.retries,
                    item["reason"],
                )

            if not batch:
                break
            failed_user_prompts = make_retry_prompts(failed, batch, args.command)
            conversation = create_base_message(args.command, failed_user_prompts)


if __name__ == "__main__":
    asyncio.run(main())
