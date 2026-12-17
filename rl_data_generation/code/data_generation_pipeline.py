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

from prompt.prompts import (
    RAW_ASR_SYSTEM_PROMPT,
    make_retry_prompts,
    make_user_prompts,
)
from validator import validate_samples

QUICK_TEST_BATCHES = 1

logger = logging.getLogger(__name__)

TAXONOMY_FILE = PROJECT_DIR / "taxonomy" / "taxonomy.json"
RAW_ASR_FILE = PROJECT_DIR / "data" / "generated_raw_asr.jsonl"
FINAL_DATASET_FILE = PROJECT_DIR / "data" / "grpo_train.json"


def load_samples(taxonomy_file: Path = TAXONOMY_FILE) -> list[dict[str, Any]]:
    """Read and return planned samples from taxonomy_file using these steps:

    - Open taxonomy_file and read the JSON list.
    - Add an index number to each sample that does not have one.
    - Return the sample list.
    """
    with taxonomy_file.open("r", encoding="utf-8") as file:
        samples = json.load(file)
    for idx, sample in enumerate(samples):
        sample.setdefault("index", idx)
    return samples


def create_base_message(user_prompts: list[str]) -> list[list[dict[str, str]]]:
    """Build and return chat messages using these steps:

    - Pair RAW_ASR_SYSTEM_PROMPT with each user prompt in user_prompts.
    - Return the list of two-message conversations.
    """
    return [
        [
            {"role": "system", "content": RAW_ASR_SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ]
        for prompt in user_prompts
    ]


def remove_index(
    batch: list[dict[str, Any]], passed: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Remove passed index values from batch and return the remaining samples."""
    passed_ids = {int(item["index"]) for item in passed}
    return [sample for sample in batch if int(sample["index"]) not in passed_ids]


def save_in_file(
    passed: list[dict[str, Any]], output_file: Path = RAW_ASR_FILE
) -> None:
    """Append passed records to output_file as JSON lines."""
    if not passed:
        return
    output_file.parent.mkdir(parents=True, exist_ok=True)
    with output_file.open("a", encoding="utf-8") as file:
        for item in passed:
            file.write(json.dumps(item, ensure_ascii=False) + "\n")


def build_grpo_dataset(
    input_path: Path = RAW_ASR_FILE,
    output_path: Path = FINAL_DATASET_FILE,
) -> None:
    """Build final GRPO JSON file from input_path using these steps:

    - Read each JSON line from input_path into a list.
    - Sort records by index.
    - Keep only the input raw_asr object expected by RL training.
    - Save the JSON list to output_path and log the saved count.
    """
    with input_path.open("r", encoding="utf-8") as file:
        records = [json.loads(line) for line in file if line.strip()]

    dataset = [
        {"input": {"raw_asr": item["raw_asr"].strip()}}
        for item in sorted(records, key=lambda row: int(row["index"]))
        if isinstance(item.get("raw_asr"), str) and item["raw_asr"].strip()
    ]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as file:
        json.dump(dataset, file, indent=2, ensure_ascii=False)
    logger.info("Saved %d samples to %s", len(dataset), output_path)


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

    - Create subcommands for raw-asr and build.
    - Add generation flags to raw-asr and optional paths to build.
    - Parse and return the user flags.
    """
    parser = argparse.ArgumentParser(description="Linear RL data generation pipeline.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    raw_parser = subparsers.add_parser(
        "raw-asr", help="Generate raw_asr from taxonomy."
    )
    _add_generation_args(raw_parser)

    build_parser = subparsers.add_parser(
        "build", help="Build final grpo_train.json from generated raw_asr."
    )
    build_parser.add_argument("--in", dest="input_path", type=Path, default=RAW_ASR_FILE)
    build_parser.add_argument("--out", dest="output_path", type=Path, default=FINAL_DATASET_FILE)
    return parser.parse_args()


async def main() -> None:
    """Run the selected pipeline command using these steps:

    - Read command-line flags and run build_grpo_dataset if command is build.
    - Delete any old RAW_ASR_FILE, load taxonomy samples, and create APIClient.
    - Split samples into batches, build prompts, and create chat messages.
    - For each retry try, call llm.generate, validate replies, save passed rows, and retry only failed rows.
    """
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
    )
    args = parse_args()
    if args.command == "build":
        build_grpo_dataset(input_path=args.input_path, output_path=args.output_path)
        return

    from llm.api_client import APIClient

    samples = load_samples()
    RAW_ASR_FILE.unlink(missing_ok=True)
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
        user_prompts = make_user_prompts(batch)
        conversation = create_base_message(user_prompts)

        for retry_number in range(1, args.retries + 1):
            if not conversation:
                break
            results = await llm.generate(
                conversations=conversation,
                temperature=0.7,
                top_p=0.9,
                max_tokens=args.max_tokens,
            )
            passed, failed = validate_samples(results, batch)
            batch = remove_index(batch, passed)
            save_in_file(passed)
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
                    item["index"],
                    retry_number,
                    args.retries,
                    item["reason"],
                )

            if not batch:
                break
            failed_user_prompts = make_retry_prompts(failed, batch)
            conversation = create_base_message(failed_user_prompts)


if __name__ == "__main__":
    asyncio.run(main())
