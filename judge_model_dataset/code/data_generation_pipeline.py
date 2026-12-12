"""
Batched Synthetic Judge Dataset Generator (vLLM or API backend).

Run from the project root, in order:
    python code/data_generation_pipeline.py raw
    python code/data_generation_pipeline.py refined
    python code/data_generation_pipeline.py build

Defaults:
    raw      writes data/output/raw_asr.json and data/output/row_plans.json
    refined  writes data/output/refined_text.json
    build    writes data/output/judge_dataset.json

Add --backend vllm (local GPU) or --backend api (hosted) to raw/refined.
Both generation commands share the same model flags. Run any command with
--help to see its flags.

Backends:
- vllm: run a local model on GPU(s), one worker process per GPU.
- api:  call a hosted OpenAI-compatible API (default Sarvam), no GPU needed.

Features:
- Runs Qwen/Qwen3-8B-AWQ locally or calls the Sarvam API, one worker process per slot.
- Plans scores and failures once, saves them as row_plans.json, and reuses them in both passes.
- Pass 1 returns row_id and a sentences list; the pipeline joins the sentences into raw_asr. Pass 2 writes only row_id, refined_text, and scores.
- Checks every row strictly. Scores must be 1, 3, 5, 7, or 9. Retries only bad rows.
- Saves progress to a per-process JSONL file after each wave; each new run clears old save files and starts fresh from batch 0.
- Logs rows that still fail after every retry to <output_path>.failed_rows.jsonl.
- Writes the final clean judge_dataset.json with input{raw_asr, refined_text} and output{scores}.
"""

import argparse
import asyncio
import json
import multiprocessing
import random
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from models.schema import (
    RAW_ASR_OUTPUT_JSON_SCHEMA,
    REFINED_TEXT_OUTPUT_JSON_SCHEMA,
)
from prompts.data_generation_prompts import (
    RAW_ASR_GENERATION_SYSTEM_PROMPT,
    RAW_ASR_GENERATION_USER_PROMPT,
    REFINED_TEXT_GENERATION_SYSTEM_PROMPT,
    REFINED_TEXT_GENERATION_USER_PROMPT,
)


@dataclass(frozen=True, slots=True)
class PromptBatch:
    """One ready-to-send prompt plus the data needed to check and repair it."""

    batch_id: str  # unique name for logs and row ids
    system_prompt: str  # fixed scoring rules for the model (the rubric)
    user_prompt: str  # first message: task + one line for each row
    row_plans: list[dict]  # machine-readable expected result for each row
    repair_contexts: list[str]  # one text line per row, reused when a row fails

    def __post_init__(self) -> None:
        if not self.row_plans:
            raise ValueError(f"{self.batch_id}: empty prompt batch")
        if len(self.row_plans) != len(self.repair_contexts):
            raise ValueError(
                f"{self.batch_id}: {len(self.row_plans)} row plans but "
                f"{len(self.repair_contexts)} repair contexts"
            )
        row_ids: list[str] = [plan["row_id"] for plan in self.row_plans]
        if len(set(row_ids)) != len(row_ids):
            raise ValueError(f"{self.batch_id}: duplicate row_id in row plans")


# One failure rule has five parts:
# (severity, score column, highest allowed score, required noise id, required trap).
# severity 0 means a security mistake. A bigger number means a milder mistake.
# required trap is raw-evidence-only text copied into the raw prompt, never the failure name.
FailureRule = tuple[int, str, int, str | None, str | None]


@dataclass(frozen=True, slots=True)
class FailureSpec:
    """One failure type from refined_text_failure.json.

    dimension is the score column this failure lowers. eligible_scores are the
    scores where it may be used. weight is its share of failure instructions.
    security means it forces faithfulness and formatting to 1.
    """

    dimension: str  # score column this failure lowers, for example "faithfulness"
    eligible_scores: tuple[int, ...]  # allowed scores, for example (1, 3, 5, 7)
    weight: float  # share of failure instructions; a bigger value means more
    security: bool  # True means the failure forces faithfulness=1 and formatting=1


# A row shape check returns "" when the row shape is valid, or one error message.
RowShapeCheck = Callable[[Any], str]
# A row validator compares one generated row with its plan.
RowValidator = Callable[[dict, dict], str]
# A wave validator receives the raw client results and the plans for the active batches.
# It returns (failed reports, passed rows), one item per active batch.
WaveValidator = Callable[
    [list[tuple[Any, str]], list[list[dict]]],
    tuple[list[dict], list[list[dict]]],
]


# A failure instruction is one sentence that tells Pass 2 which named mistake
# to add. Only 40% of the 6,000 planned rows receive one: 2,400 rows. The other
# 3,600 rows get a rubric-only prompt (only the scoring rules, with no named
# mistake), even when their scores are below 9.
FAILURE_INSTRUCTION_PERCENT = 40
# No failure type may receive more than 30% of all failure instructions.
# With 2,400 failure instructions, the limit is 720 for one failure type.
FAILURE_TYPE_MAX_SHARE_PERCENT = 30


def join_sentences(sentences: list[str]) -> str:
    """Join a valid sentence list into one flat raw_asr string."""
    return " ".join(sentence.strip() for sentence in sentences if sentence.strip())


def periods_are_inside_tokens(sentence: str) -> bool:
    """Return True when every period has a letter or number on both sides."""
    return re.search(r"(?<![A-Za-z0-9])\.|\.(?![A-Za-z0-9])", sentence) is None


def split_row_indexes(
    total_rows: int, preferred_group_size: int = 4
) -> list[list[int]]:
    """Split rows into prompt groups of 3 to 5 rows.

    For example, 22 rows with preferred_group_size=4 become six groups:
    4, 4, 4, 4, 3, 3. The extra rows go into the earlier groups, so the last
    group is never a tiny 1 or 2 row prompt.
    """
    if total_rows <= 0:
        return []
    # A group cannot have fewer than 3 rows. For a tiny batch, use one group
    # even when that group is larger than the preferred size.
    group_count: int = max(
        1,
        min(
            (total_rows + preferred_group_size - 1) // preferred_group_size,
            total_rows // 3,
        ),
    )
    base_size: int
    extra: int
    base_size, extra = divmod(total_rows, group_count)
    groups: list[list[int]] = []
    start: int = 0
    for group_index in range(group_count):
        group_size: int = base_size + (1 if group_index < extra else 0)
        groups.append(list(range(start, start + group_size)))
        start += group_size
    return groups


def score_shape_validation(scores: object) -> str:
    """Return "" when scores is exactly the four integer score keys."""
    required_score_keys = {
        "faithfulness",
        "noise_removed",
        "errors_fixed",
        "formatting",
    }
    if not isinstance(scores, dict):
        return "scores must be a JSON object"
    if set(scores.keys()) != required_score_keys:
        return "scores must have exactly the four score keys"

    allowed_scores = {1, 3, 5, 7, 9}
    for score_name, score_value in scores.items():
        if isinstance(score_value, bool) or not isinstance(score_value, int):
            return f"score {score_name} is not an integer"
        if score_value not in allowed_scores:
            return f"score {score_name}={score_value} is not in {{1,3,5,7,9}}"
    return ""


def normalized_words(text: str) -> list[str]:
    """Return words only, ignoring casing and punctuation.

    Clean rows must keep the same words as raw_asr, but they still need
    formatting. Comparing raw strings would reject correct casing and
    punctuation, so compare the word sequence instead.
    """
    without_punctuation: str = re.sub(r"[^\w\s]", "", text.lower())
    return without_punctuation.split()


def structure_validation(
    parse_result: tuple[Any, str],
    expected_row_count: int,
    row_shape_check: RowShapeCheck,
) -> dict:
    """Check the shape of one generated batch.

    The row count must match the plans sent. row_shape_check comes from the
    phase, because raw and refined rows have different keys. Every score must
    be a whole number in {1, 3, 5, 7, 9}.

    Returns is_batch_unusable (retry all rows), failure_message, failures,
    valid_rows, and parsed_rows.
    """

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
        shape_failure = row_shape_check(row)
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


def score_match_validation(row: dict, row_plan: dict) -> str:
    """
    Check that the row copied the planned scores exactly.

    The row must keep the same four score names and values as row_plan["scores"].
    Return "" when the scores match, or one error message.
    """
    row_scores: dict[str, int] = row["scores"]
    planned_scores: dict[str, int] = row_plan["scores"]
    for score_name in ("faithfulness", "noise_removed", "errors_fixed", "formatting"):
        if row_scores[score_name] != planned_scores[score_name]:
            return (
                f"{score_name}={row_scores[score_name]} "
                f"but plan says {planned_scores[score_name]}"
            )
    return ""


def row_id_validation(row: dict, row_plan: dict) -> str:
    """Check that the row belongs to the plan at this position.

    prompt_row_id is simple id that let the model to generate easly
    compare to hard `batch_23lhas2342` ids.
    """
    expected_row_id: str = row_plan.get("prompt_row_id", row_plan["row_id"])
    if row["row_id"] != expected_row_id:
        return f"row_id={row['row_id']!r} but plan says {expected_row_id!r}"
    return ""


def raw_model_row_shape_check(row: object) -> str:
    """Check the exact shape of one Pass 1 model row."""
    if not isinstance(row, dict):
        return "row is not a JSON object"
    required_keys = {"row_id", "sentences"}
    if set(row.keys()) != required_keys:
        return "row must have exactly row_id and sentences keys"

    row_id: object = row["row_id"]
    if not isinstance(row_id, str) or not row_id.strip():
        return "row_id is empty or not a string"

    sentences: object = row["sentences"]
    if not isinstance(sentences, list) or not sentences:
        return "sentences is empty or not a list"

    for sentence_index, sentence in enumerate(sentences, start=1):
        if not isinstance(sentence, str) or not sentence.strip():
            return f"sentence {sentence_index} is empty or not a string"

    return ""


def raw_saved_row_shape_check(row: object) -> str:
    """Check the exact shape of one saved raw_asr row."""
    if not isinstance(row, dict):
        return "row is not a JSON object"
    required_keys = {"row_id", "raw_asr"}
    if set(row.keys()) != required_keys:
        return "row must have exactly row_id and raw_asr keys"

    row_id: object = row["row_id"]
    if not isinstance(row_id, str) or not row_id.strip():
        return "row_id is empty or not a string"

    raw_asr: object = row["raw_asr"]
    if not isinstance(raw_asr, str) or not raw_asr.strip():
        return "raw_asr is empty or not a string"

    return ""


def refined_row_shape_check(row: object) -> str:
    """Check the exact shape of one Pass 2 refined_text row."""
    if not isinstance(row, dict):
        return "row is not a JSON object"
    required_keys = {"row_id", "refined_text", "scores"}
    if set(row.keys()) != required_keys:
        return "row must have exactly row_id, refined_text, scores keys"

    row_id: object = row["row_id"]
    if not isinstance(row_id, str) or not row_id.strip():
        return "row_id is empty or not a string"

    refined_text: object = row["refined_text"]
    if not isinstance(refined_text, str) or not refined_text.strip():
        return "refined_text is empty or not a string"

    return score_shape_validation(row["scores"])


def raw_row_validation(row: dict, row_plan: dict) -> str:
    """Check one Pass 1 model row against its plan."""
    row_id_error: str = row_id_validation(row, row_plan)
    if row_id_error:
        return row_id_error

    sentences: list[str] = row["sentences"]
    for sentence_index, sentence in enumerate(sentences, start=1):
        if sentence != sentence.lower():
            return f"sentence {sentence_index} must be lowercase"
        if "`" in sentence:
            return f"sentence {sentence_index} must not contain Markdown backticks"
        if "|" in sentence:
            return f"sentence {sentence_index} must not contain a pipe symbol"
        if "?" in sentence or "!" in sentence:
            return (
                f"sentence {sentence_index} must not contain question marks "
                "or exclamation marks"
            )
        if not periods_are_inside_tokens(sentence):
            return (
                f"sentence {sentence_index}: a period is allowed only when a "
                "letter or number is right before it and right after it"
            )

    sentence_count: int = len(sentences)
    min_sentence_count, max_sentence_count = row_plan["sentence_range"]
    if not (min_sentence_count <= sentence_count <= max_sentence_count):
        return (
            f"sentences list has {sentence_count} items, "
            f"allowed range is {min_sentence_count}-{max_sentence_count}"
        )
    return ""


def refined_row_validation(row: dict, row_plan: dict) -> str:
    """Check one Pass 2 refined_text row against its plan."""
    row_id_error: str = row_id_validation(row, row_plan)
    if row_id_error:
        return row_id_error

    score_error: str = score_match_validation(row, row_plan)
    if score_error:
        return score_error

    # A clean row keeps the same words but still gets casing and punctuation.
    # An exact string match would reject the formatting that earns formatting=9.
    if row_plan["clean"]:
        raw_words: list[str] = normalized_words(row_plan["raw_asr"])
        refined_words: list[str] = normalized_words(row["refined_text"])
        if raw_words != refined_words:
            return (
                "clean row must keep the same words as raw_asr; "
                "only casing and punctuation may change"
            )
        if row["refined_text"] == row_plan["raw_asr"]:
            return "clean row must add casing or punctuation, not copy raw_asr"

    return ""


def run_check(
    row_records: list[dict],
    check_function: RowValidator,
) -> tuple[list[dict], list[dict]]:
    """Run one check on every row record. Return (passed records, failures)."""
    passed_records: list[dict] = []
    failures: list[dict] = []
    for row_record in row_records:
        failure_message: str = check_function(row_record["row"], row_record["row_plan"])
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


def validate_wave(
    parse_results: list[tuple[Any, str]],
    attempt_row_plans: list[list[dict]],
    row_shape_check: RowShapeCheck,
    row_validator: RowValidator,
) -> tuple[list[dict], list[list[dict]]]:
    """
    Validate one wave with a phase-specific shape check and row validator.

    Return (failed reports, passed rows). Each list has one item per active batch.
    """
    failed_batch_reports: list[dict] = []
    passed_rows_per_batch: list[list[dict]] = []

    for batch_index, batch_row_plans in enumerate(attempt_row_plans):
        expected_row_count: int = len(batch_row_plans)
        structure_result: dict = structure_validation(
            parse_results[batch_index],
            expected_row_count,
            row_shape_check,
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

        # Keep the rows that failed the shape check in the failure list.
        failures: list[dict] = [
            {
                "row_index": failure["row_index"],
                "broken_output": failure["broken_output"],
                "failure_message": failure["failure_message"],
            }
            for failure in structure_result["failures"]
            if failure["row_index"] < expected_row_count
        ]

        # Join every good row with its plan, so the row validator can compare them.
        structure_failed_indexes: set[int] = {
            failure["row_index"] for failure in structure_result["failures"]
        }
        row_records: list[dict] = []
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

        row_records, row_failures = run_check(row_records, row_validator)
        failures += row_failures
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
        for failure in failures:
            print("--------------------------------------------------")
            print(failure["failure_message"])
            print("--------------------  broken output ----------------")
            print(failure["broken_output"])
            print("--------------------------------------------------")
        passed_rows: list[dict] = []
        for row_record in row_records:
            row: dict = {
                **row_record["row"],
                "row_id": row_record["row_plan"]["row_id"],
            }
            passed_rows.append(row)
        passed_rows_per_batch.append(passed_rows)

    return failed_batch_reports, passed_rows_per_batch


def validate_raw_wave(
    parse_results: list[tuple[Any, str]],
    attempt_row_plans: list[list[dict]],
) -> tuple[list[dict], list[list[dict]]]:
    """Validate Pass 1 model rows and save row_id with joined raw_asr."""
    failed_batch_reports, passed_rows_per_batch = validate_wave(
        parse_results,
        attempt_row_plans,
        raw_model_row_shape_check,
        raw_row_validation,
    )
    saved_rows_per_batch: list[list[dict]] = [
        [
            {
                "row_id": row["row_id"],
                "raw_asr": join_sentences(row["sentences"]),
            }
            for row in passed_rows
        ]
        for passed_rows in passed_rows_per_batch
    ]
    return failed_batch_reports, saved_rows_per_batch


def validate_refined_wave(
    parse_results: list[tuple[Any, str]],
    attempt_row_plans: list[list[dict]],
) -> tuple[list[dict], list[list[dict]]]:
    """Validate Pass 2: refined_text rows."""
    return validate_wave(
        parse_results,
        attempt_row_plans,
        refined_row_shape_check,
        refined_row_validation,
    )


def build_failure_prompt(
    broken_rows: list[Any],
    error_messages: list[str],
    repair_contexts: list[str],
    phase: str,
) -> str:
    """
    Build the repair user prompt for the rows that failed validation.

    broken_rows, error_messages, and repair_contexts must have the same length.
    Each index describes the same failed row.
    phase decides which output fields the model is allowed to change.
    """
    if not (len(broken_rows) == len(error_messages) == len(repair_contexts)):
        raise ValueError(
            "broken_rows, error_messages, and repair_contexts must have equal length"
        )

    if phase == "raw-asr-generation":
        change_contract = (
            "Change only the sentences list. Copy row_id exactly from the row "
            "plan and return only row_id and sentences."
        )
        plan_rule = (
            "Follow each target row plan and its sentence range. If the error "
            "is about the sentence count, add or remove whole sentences in the "
            "list until the count is inside the range."
        )
    elif phase == "refined-text-generation":
        change_contract = (
            "Keep row_id and scores unchanged. Return only refined_text for "
            "each row. Use the row plan's raw_asr as the source text."
        )
        plan_rule = "Follow each target row plan and its exact scores."
    else:
        raise ValueError(f"unknown phase: {phase}")

    failure_blocks: list[str] = []
    for row_index, broken_row, error_message, repair_context in zip(
        range(len(repair_contexts)),
        broken_rows,
        error_messages,
        repair_contexts,
    ):
        if isinstance(broken_row, (dict, list)):
            broken_text: str = json.dumps(broken_row, ensure_ascii=False)
        elif broken_row is None:
            broken_text = "[no valid row output]"
        else:
            broken_text = str(broken_row)

        failure_blocks.append(
            f"### Failed Row {row_index + 1}\n"
            f"Target row plan:\n{repair_context}\n"
            f"Error:\n{error_message}\n"
            f"Broken output:\n{broken_text}"
        )

    joined_blocks: str = "\n\n".join(failure_blocks)
    failed_count: int = len(repair_contexts)
    return (
        f"Fix ONLY the {failed_count} failed rows below with the smallest possible edit.\n"
        f"{change_contract}\n"
        f"Keep every passing part of a row unchanged. Do not rewrite a row that is already close.\n"
        f"{plan_rule}\n"
        f"Return ONLY one valid JSON array with {failed_count} objects.\n\n"
        f"{joined_blocks}"
    )


def build_failure_rule(failure_entries: list[dict]) -> dict[str, FailureRule]:
    """Turn refined_text_failure.json into a lookup table for planning.

    Each failure name points to one FailureRule. The rule stores the five values
    the planner needs: severity, score column, highest allowed score, required
    noise id, and required raw trap.
    """
    # rules maps a failure id (for example "backtick_spam") to its FailureRule.
    rules: dict[str, FailureRule] = {}
    for item in failure_entries:
        # required_raw is the raw_asr evidence this failure needs.
        required_raw: dict = item.get("required_raw") or {}
        required_noises: list[str] = required_raw.get("noise_ids", [])
        # The constraint is a raw-evidence-only instruction for Pass 1.
        required_trap: str | None = required_raw.get("constraint")
        # also_degrades says which extra score column this failure also lowers.
        is_security: bool = item.get("also_degrades", {}).get("formatting") == 1
        rules[item["id"]] = (
            0 if is_security else 1,
            "security" if is_security else item["dimension"],
            max(item["eligible_scores"]),
            required_noises[0] if required_noises else None,
            required_trap,
        )
    return rules


def build_failure_specs(failure_entries: list[dict]) -> dict[str, FailureSpec]:
    """Keep the four failure facts used for scheduling.

    Each FailureSpec stores the score column, allowed scores, weight, and
    security flag. The prompt instructions and raw evidence stay in the JSON.
    """
    specs: dict[str, FailureSpec] = {}
    for item in failure_entries:
        is_security: bool = item.get("also_degrades", {}).get("formatting") == 1
        specs[item["id"]] = FailureSpec(
            dimension=item["dimension"],
            eligible_scores=tuple(
                sorted(int(score) for score in item["eligible_scores"])
            ),
            weight=float(item["weight"]),
            security=is_security,
        )
    return specs


def allocate_proportional(
    total: int,
    weights: dict[Any, float],
    caps: dict[Any, int] | None = None,
) -> dict[Any, int]:
    """Split failure instructions into whole numbers.

    total is the count. weights is each failure name's relative share. caps is
    each failure name's maximum count.

    Give each failure the whole-number part of total * weight / sum of weights.
    Then give the leftover failure instructions to the failures with the largest
    decimal parts, skipping any failure that reached its cap.
    """
    counts: dict[Any, int] = {key: 0 for key in weights}
    if total <= 0 or not weights:
        return counts

    positive_weights: dict[Any, float] = {
        key: float(weight) for key, weight in weights.items() if weight > 0
    }
    if caps is not None:
        positive_weights = {
            key: weight
            for key, weight in positive_weights.items()
            if caps.get(key, 0) > 0
        }
    if not positive_weights:
        return counts

    total_weight: float = sum(positive_weights.values())
    raw_shares: dict[Any, float] = {
        key: total * weight / total_weight for key, weight in positive_weights.items()
    }
    for key, raw_share in raw_shares.items():
        whole: int = int(raw_share)
        if caps is not None:
            whole = min(whole, caps[key])
        counts[key] = whole

    remainder: int = total - sum(counts.values())
    if remainder <= 0:
        return counts

    # Give the next whole units to the largest fractional parts first.
    remainder_order: list[Any] = sorted(
        positive_weights,
        key=lambda key: (-(raw_shares[key] - int(raw_shares[key])), str(key)),
    )
    while remainder > 0:
        progressed: bool = False
        for key in remainder_order:
            if caps is not None and counts[key] >= caps[key]:
                continue
            counts[key] += 1
            remainder -= 1
            progressed = True
            if remainder == 0:
                break
        if not progressed:
            break

    return counts


def failure_spec_fits_row_group(spec: FailureSpec, row_group: tuple[str, int]) -> bool:
    """Return True when one failure type may fill one row group.

    A row group is (score column, score), for example ("faithfulness", 3). A
    normal failure needs the same score column and an allowed score. A security
    failure fits only ("faithfulness", 1) or ("formatting", 1), because it
    forces both scores to 1.
    """
    dimension, score = row_group
    if spec.security:
        # Security failures force faithfulness and formatting to 1.
        return score == 1 and dimension in {"faithfulness", "formatting"}
    return dimension == spec.dimension and score in spec.eligible_scores


def schedule_failures_globally(
    rows: list[dict],
    failure_specs: dict[str, FailureSpec],
    target_failure_instruction_total: int,
    rng: random.Random,
) -> int:
    """Fill exactly target_failure_instruction_total rows with failure instructions.

    Group low-score rows by (score column, score). Split the target across groups
    by size, then across allowed failure types by weight. No failure type may
    exceed FAILURE_TYPE_MAX_SHARE_PERCENT. Write failure_mode into each selected
    row and return the number assigned.
    """
    row_group_rows: dict[tuple[str, int], list[dict]] = {}
    for slot in rows:
        anchor_score: int = slot["anchor_score"]
        primary_dimension: str | None = slot["primary_dimension"]
        if anchor_score >= 9 or not primary_dimension:
            continue
        row_group: tuple[str, int] = (primary_dimension, anchor_score)
        row_group_rows.setdefault(row_group, []).append(slot)

    # Each row group needs at least one allowed failure type.
    allowed_failures_by_row_group: dict[tuple[str, int], list[str]] = {}
    for row_group in row_group_rows:
        eligible: list[str] = [
            failure_id
            for failure_id, spec in failure_specs.items()
            if failure_spec_fits_row_group(spec, row_group)
        ]
        if eligible:
            allowed_failures_by_row_group[row_group] = eligible

    schedulable_rows: int = sum(
        len(row_group_rows[row_group]) for row_group in allowed_failures_by_row_group
    )
    if schedulable_rows < target_failure_instruction_total:
        raise ValueError(
            f"only {schedulable_rows} rows can receive a failure instruction, "
            f"but the target is {target_failure_instruction_total}"
        )

    # Bigger row groups get more failure instructions, and the total is exact.
    instruction_count_by_row_group: dict[tuple[str, int], int] = allocate_proportional(
        target_failure_instruction_total,
        {
            row_group: float(len(row_group_rows[row_group]))
            for row_group in allowed_failures_by_row_group
        },
    )

    # A hard limit prevents one failure type from taking over the dataset.
    failure_type_limit: int = max(
        1,
        target_failure_instruction_total * FAILURE_TYPE_MAX_SHARE_PERCENT // 100,
    )
    remaining_limits: dict[str, int] = {
        failure_id: failure_type_limit for failure_id in failure_specs
    }

    assigned_instructions: int = 0
    for row_group in sorted(
        allowed_failures_by_row_group, key=lambda item: (item[1], item[0])
    ):
        row_group_instruction_count: int = instruction_count_by_row_group.get(
            row_group, 0
        )
        if row_group_instruction_count <= 0:
            continue

        eligible = allowed_failures_by_row_group[row_group]
        failure_type_counts: dict[str, int] = allocate_proportional(
            row_group_instruction_count,
            {failure_id: failure_specs[failure_id].weight for failure_id in eligible},
            {failure_id: remaining_limits[failure_id] for failure_id in eligible},
        )

        # Shuffle rows so the failure instruction does not always land in the
        # same place inside the group.
        row_group_row_list: list[dict] = list(row_group_rows[row_group])
        rng.shuffle(row_group_row_list)
        row_index: int = 0
        for failure_id in sorted(
            failure_type_counts,
            key=lambda item: (-failure_specs[item].weight, item),
        ):
            for _ in range(failure_type_counts[failure_id]):
                if row_index >= len(row_group_row_list):
                    break
                slot: dict = row_group_row_list[row_index]
                row_index += 1
                if slot["failure_mode"] != "none":
                    continue
                slot["failure_mode"] = failure_id
                remaining_limits[failure_id] -= 1
                assigned_instructions += 1

    # If limits left a row group short, fill from rows that are still empty.
    if assigned_instructions < target_failure_instruction_total:
        for row_group in sorted(allowed_failures_by_row_group):
            row_group_row_list = row_group_rows[row_group]
            for slot in row_group_row_list:
                if assigned_instructions >= target_failure_instruction_total:
                    break
                if slot["failure_mode"] != "none":
                    continue
                eligible = [
                    failure_id
                    for failure_id in allowed_failures_by_row_group[row_group]
                    if remaining_limits[failure_id] > 0
                ]
                if not eligible:
                    continue
                failure_id: str = rng.choices(
                    eligible,
                    weights=[failure_specs[item].weight for item in eligible],
                    k=1,
                )[0]
                slot["failure_mode"] = failure_id
                remaining_limits[failure_id] -= 1
                assigned_instructions += 1

    if assigned_instructions != target_failure_instruction_total:
        raise RuntimeError(
            f"scheduled {assigned_instructions} failure instructions, "
            f"expected {target_failure_instruction_total}"
        )
    return assigned_instructions


def _build_row_scores(
    anchor: int,
    failure_mode: str,
    rng: random.Random,
    failure_rules: dict[str, FailureRule],
    bad_row_score_column: str = "errors_fixed",
) -> dict[str, int]:
    """Turn an anchor score and a failure mode into four scores from {1, 3, 5, 7, 9}.
    An anchor score is the starting score number for one row.
    """
    if anchor == 9 and failure_mode == "none":
        return {
            "faithfulness": 9,
            "noise_removed": 9,
            "errors_fixed": 9,
            "formatting": 9,
        }

    # primary_dim is the score column this mistake should lower.
    # max_score is the highest score allowed in that column.
    primary_dim: str
    max_score: int
    if failure_mode == "none":
        # The planned anchor is the target score for this row's primary column.
        # A row with no failure instruction must still genuinely earn that low score.
        primary_dim, max_score = bad_row_score_column, anchor
    else:
        _, primary_dim, max_score, _, _ = failure_rules[failure_mode]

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
    scores: dict[str, int] = {
        "faithfulness": 9,
        "noise_removed": rng.choice([7, 9, 9]),
        "errors_fixed": rng.choice([7, 9, 9]),
        "formatting": rng.choice([7, 9, 9]),
    }
    scores[primary_dim] = min(anchor, max_score)
    if primary_dim == "errors_fixed" and anchor <= 3:
        scores["faithfulness"] = 7
    return scores


def build_raw_prompt_batches(
    taxonomy_path: str | Path,
    base_system_prompt: str,
    base_user_prompt: str,
    failure_catalog_path: str | Path | None = None,
    seed: int = 42,
    rows_per_prompt: int = 4,
) -> list[PromptBatch]:
    """Turn the taxonomy into small raw_asr prompts and saved row plans.

    Plan all rows with a row_id, anchor score, main low score column, and clean
    flag. Give exactly 2,400 rows one failure instruction. Pick raw noises,
    build the four scores, add any required raw trap, and split rows into
    prompts of 3 to 5. rows_per_prompt is the preferred prompt size; seed fixes
    random choices.
    """
    # A seed is a fixed starting number for the random picker.
    # Same seed means the same plan every run.
    rng: random.Random = random.Random(seed)

    with open(taxonomy_path, "r", encoding="utf-8") as f:
        # A taxonomy is a list of batches. Each batch has a raw_asr part
        # (noise plan) and a refined_text part (score and failure plan).
        taxonomy: list[dict] = json.load(f)

    total_planned_rows: int = sum(
        batch["raw_asr"]["sample_range"][0] for batch in taxonomy
    )
    target_failure_instruction_total: int = (
        total_planned_rows * FAILURE_INSTRUCTION_PERCENT // 100
    )

    # The failure catalog is the rule table for planned refined_text mistakes.
    # If no path is given, look for the catalog next to the taxonomy file.
    resolved_failure_path: Path = (
        Path(failure_catalog_path)
        if failure_catalog_path
        else Path(taxonomy_path).parent / "refined_text_failure.json"
    )
    with open(resolved_failure_path, "r", encoding="utf-8") as f:
        failure_entries: list[dict] = json.load(f)["failures"]
    # failure_rules is a lookup table: failure id -> FailureRule.
    failure_rules: dict[str, FailureRule] = build_failure_rule(failure_entries)
    # failure_specs is the scheduler view: dimension, allowed scores, weight.
    failure_specs: dict[str, FailureSpec] = build_failure_specs(failure_entries)

    # An anchor score is the starting score number (1, 3, 5, 7, or 9) for one row.
    # Low-score rows rotate their primary score column so one column does not
    # receive every low score.
    bad_row_score_columns: tuple[str, ...] = (
        "faithfulness",
        "errors_fixed",
        "formatting",
        "noise_removed",
    )
    bad_row_column_index: int = 0

    def pick_weighted_noises(
        noise_items: list[dict],
        k: int,
        required_id: str | None = None,
    ) -> list[str]:
        """Pick k different noises. A required noise is always picked first."""
        pool: list[dict] = list(noise_items)
        chosen: list[str] = []
        if required_id:
            for item in pool:
                if item["id"] == required_id:
                    chosen.append(required_id)
                    pool.remove(item)
                    break

        while len(chosen) < k and pool:
            # weight controls how likely a noise is picked: bigger weight = more likely.
            weights: list[float] = [item["weight"] for item in pool]
            selected: dict = rng.choices(pool, weights=weights, k=1)[0]
            chosen.append(selected["id"])
            pool.remove(selected)
        return chosen

    def plan_batch_slots(batch_object: dict) -> list[dict]:
        """Plan anchors, clean flags, and primary score columns for one batch."""
        nonlocal bad_row_column_index

        raw_batch: dict = batch_object["raw_asr"]
        refined_batch: dict = batch_object["refined_text"]
        total_samples: int = raw_batch["sample_range"][0]

        # A slot is one planned row that is not generated yet.
        row_slots: list[dict] = []
        for length_name, length_cfg in raw_batch["lengths"].items():
            clean_left: int = length_cfg["clean_range"][0]
            for comp_name, comp_cfg in length_cfg["complexity"].items():
                for _ in range(comp_cfg["sample_range"][0]):
                    is_clean: bool = clean_left > 0
                    if is_clean:
                        clean_left -= 1
                    row_slots.append(
                        {
                            "length": length_name,
                            "complexity": comp_name,
                            "sentence_range": length_cfg["sentence_range"],
                            "comp_cfg": comp_cfg,
                            "is_clean": is_clean,
                        }
                    )

        rng.shuffle(row_slots)
        row_slots = row_slots[:total_samples]

        # Build one list of anchor scores. Each count says how many rows get
        # that anchor score. Example: a count of 6 for 9 adds six 9s.
        score_pool: list[int] = [
            int(score_str)
            for score_str, bounds in refined_batch["score_ranges"].items()
            for _ in range(bounds[0])
        ]
        while len(score_pool) < len(row_slots):
            score_pool.append(9)
        score_pool = score_pool[: len(row_slots)]

        # A clean row has no speech errors, so give it an anchor score of 9 first.
        nines: list[int] = [score for score in score_pool if score == 9]
        non_nines: list[int] = [score for score in score_pool if score < 9]
        for slot in row_slots:
            if slot["is_clean"] and nines:
                slot["anchor_score"] = nines.pop()

        rest_scores: list[int] = nines + non_nines
        rng.shuffle(rest_scores)
        for slot in row_slots:
            if "anchor_score" not in slot:
                slot["anchor_score"] = rest_scores.pop()
            # Any row with a score under 9 cannot be clean, so turn off is_clean.
            if slot["anchor_score"] < 9:
                slot["is_clean"] = False
            slot["failure_mode"] = "none"
            slot["primary_dimension"] = None
            if slot["anchor_score"] < 9:
                slot["primary_dimension"] = bad_row_score_columns[
                    bad_row_column_index % len(bad_row_score_columns)
                ]
                bad_row_column_index += 1

        for idx, slot in enumerate(row_slots):
            slot["row_id"] = f"{batch_object['id']}_r{idx + 1}"
        return row_slots

    planned_batches: list[dict] = []
    all_slots: list[dict] = []
    for batch_object in taxonomy:
        row_slots: list[dict] = plan_batch_slots(batch_object)
        planned_batches.append({"batch_object": batch_object, "row_slots": row_slots})
        all_slots.extend(row_slots)

    schedule_failures_globally(
        all_slots,
        failure_specs,
        target_failure_instruction_total,
        rng,
    )

    def render_batch_prompts(planned_batch: dict) -> list[PromptBatch]:
        """Turn one batch of scheduled slots into small PromptBatch objects."""
        batch_object: dict = planned_batch["batch_object"]
        row_slots: list[dict] = planned_batch["row_slots"]

        raw_batch: dict = batch_object["raw_asr"]
        subdomains: list[str] = raw_batch["subdomains"]
        batch_noises: list[dict] = raw_batch["noises"]
        noise_by_id: dict[str, dict] = {item["id"]: item for item in batch_noises}

        # A row plan body is the readable text line sent to the model.
        row_plan_bodies: list[str] = []
        # batch_row_plans is the same plan in dict form, used by the validators.
        batch_row_plans: list[dict] = []
        for idx, slot in enumerate(row_slots):
            scenario: str = subdomains[idx % len(subdomains)]
            failure_mode: str = slot["failure_mode"]
            scores: dict[str, int] = _build_row_scores(
                slot["anchor_score"],
                failure_mode,
                rng,
                failure_rules,
                slot["primary_dimension"] or "errors_fixed",
            )

            # allocated_noise_ids holds the noise ids chosen for this row.
            allocated_noise_ids: list[str]
            noise_instruction: str
            error_count: int
            if slot["is_clean"]:
                allocated_noise_ids = []
                noise_instruction = (
                    "transcript error rules for this row: none. "
                    "Keep the speech clean with 0 errors, no fillers, and no sound tags."
                )
                error_count = 0
            else:
                n_types: int = rng.randint(*slot["comp_cfg"]["noise_types_range"])
                # A failure in refined-text requires a certain noise in raw-asr. Get that noise id.
                required_noise: str | None = (
                    failure_rules[failure_mode][3] if failure_mode != "none" else None
                )
                allocated_noise_ids = pick_weighted_noises(
                    batch_noises, n_types, required_id=required_noise
                )
                error_count = rng.randint(*slot["comp_cfg"]["total_errors_range"])
                noise_description: str = "\n".join(
                    f"{rule_index}. {noise_by_id[noise_id]['gen_rule']}"
                    for rule_index, noise_id in enumerate(allocated_noise_ids, start=1)
                )
                noise_instruction = (
                    "transcript error rules for this row: use every rule below in "
                    "the speech, do not name, quote, or describe these rules, and "
                    f"add about {error_count} errors in total for this row.\n"
                    f"{noise_description}"
                )

            smin: int
            smax: int
            smin, smax = slot["sentence_range"]
            # Required trap is raw-evidence-only text. It tells Pass 1 which raw
            # evidence to plant, without naming the failure mode.
            required_trap: str | None = None
            if failure_mode != "none":
                required_trap = failure_rules[failure_mode][4]

            temp_row_text: str = (
                f"topic: {scenario}\n"
                f"sentence count: write {smin} to {smax} sentences. "
                f"Put one sentence in each item of the sentences list. "
                f"Do not end a sentence item with a period.\n"
                f"{noise_instruction}"
            )
            if required_trap:
                temp_row_text += f"\nextra rule: {required_trap}"

            row_plan_bodies.append(temp_row_text)

            # Store the plan as a dict, so validation reads fields directly.
            batch_row_plans.append(
                {
                    "row_id": slot["row_id"],
                    "index": idx,
                    "domain": raw_batch["domain"],
                    "length_bucket": slot["length"],
                    "complexity": slot["complexity"],
                    "sentence_range": [smin, smax],
                    "clean": slot["is_clean"],
                    "noises": list(allocated_noise_ids),
                    "error_count": error_count,
                    "failure": (None if failure_mode == "none" else failure_mode),
                    "required_trap": required_trap,
                    "failure_security": (
                        failure_mode != "none" and failure_rules[failure_mode][0] == 0
                    ),
                    "scores": dict(scores),
                    "scenario": scenario,
                }
            )

        # Group the batch rows into small 3 to 5 row prompts while keeping all planned rows.
        row_index_groups: list[list[int]] = split_row_indexes(
            len(batch_row_plans), rows_per_prompt
        )

        prompt_items: list[PromptBatch] = []
        for prompt_group_index, group_row_indexes in enumerate(row_index_groups):
            # Number rows from Row 1 inside each small prompt so the model follows Row 1..N.
            group_repair_contexts: list[str] = [
                f"row_id=r{prompt_row_index + 1}\n{row_plan_bodies[batch_row_index]}"
                for prompt_row_index, batch_row_index in enumerate(group_row_indexes)
            ]

            prompt_row_lines: list[str] = [
                f"Row {prompt_row_index + 1}:\n{row_text}"
                for prompt_row_index, row_text in enumerate(group_repair_contexts)
            ]
            prompt_row_plans: list[dict] = [
                {
                    **batch_row_plans[batch_row_index],
                    "index": prompt_row_index,
                    "prompt_row_id": f"r{prompt_row_index + 1}",
                }
                for prompt_row_index, batch_row_index in enumerate(group_row_indexes)
            ]

            prompt_batch_id: str = f"{batch_object['id']}_c{prompt_group_index + 1}"
            prompt_header: str = (
                f"Batch ID: {prompt_batch_id}\n"
                f"Domain: {raw_batch['domain']} ({raw_batch['group']})\n"
                f"Samples: {len(prompt_row_plans)}"
            )
            prompt_description: str = (
                prompt_header
                + "\n\n### Row-by-Row Plan\n\n"
                + "\n\n".join(prompt_row_lines)
            )
            prompt_items.append(
                PromptBatch(
                    batch_id=prompt_batch_id,
                    system_prompt=base_system_prompt,
                    user_prompt=base_user_prompt + "\n\n" + prompt_description,
                    row_plans=prompt_row_plans,
                    # repair_contexts is the same plan text without the "Row N:"
                    # prefix. A retry prompt adds its own row numbers.
                    repair_contexts=group_repair_contexts,
                )
            )
        return prompt_items

    prompt_batches: list[PromptBatch] = []
    for planned_batch in planned_batches:
        prompt_batches.extend(render_batch_prompts(planned_batch))
    return prompt_batches


def save_row_plans(
    prompt_batches: list[PromptBatch], row_plans_path: str | Path
) -> int:
    """Save every planned row to one JSON file and return the row count.

    Pass 1 returns row_id and raw_asr after joining the sentences list. The
    plan file is the only place where scores, clean, and failure survive
    between Pass 1 and Pass 2.
    """
    plans_by_row_id: dict[str, dict] = {}
    for prompt_batch in prompt_batches:
        for row_plan in prompt_batch.row_plans:
            row_id: object = row_plan.get("row_id")
            if not isinstance(row_id, str) or not row_id:
                raise ValueError("row plan is missing a valid row_id")
            if row_id in plans_by_row_id:
                raise ValueError(f"duplicate row plan: {row_id}")
            plans_by_row_id[row_id] = row_plan

    output_path = Path(row_plans_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(list(plans_by_row_id.values()), f, indent=2, ensure_ascii=False)
    return len(plans_by_row_id)


def load_row_plans(row_plans_path: str | Path) -> dict[str, dict]:
    """Load the Pass 1 plan file and index each plan by row_id."""
    if not row_plans_path:
        raise ValueError("row_plans_path is required")

    with open(row_plans_path, "r", encoding="utf-8") as f:
        plan_rows: list[dict] | dict = json.load(f)
    if isinstance(plan_rows, dict):
        plan_rows = plan_rows.get("rows", [])
    if not isinstance(plan_rows, list) or not plan_rows:
        raise ValueError("row plans must be a non-empty JSON array")

    required_keys: set[str] = {
        "row_id",
        "domain",
        "length_bucket",
        "clean",
        "scores",
        "failure",
        "required_trap",
        "sentence_range",
    }
    plans_by_row_id: dict[str, dict] = {}
    for plan in plan_rows:
        if not isinstance(plan, dict):
            raise TypeError("every row plan must be a JSON object")
        missing_keys: set[str] = required_keys - set(plan)
        if missing_keys:
            raise ValueError(f"row plan missing keys: {sorted(missing_keys)}")

        row_id: object = plan["row_id"]
        if not isinstance(row_id, str) or not row_id:
            raise ValueError("row plan is missing a valid row_id")
        if row_id in plans_by_row_id:
            raise ValueError(f"duplicate row plan: {row_id}")
        plans_by_row_id[row_id] = plan

    return plans_by_row_id


def build_refined_prompt_batches(
    raw_asr_output_path: str | Path,
    row_plans_path: str | Path,
    base_system_prompt: str,
    base_user_prompt: str,
    failure_catalog_path: str | Path,
    rows_per_prompt: int = 4,
) -> list[PromptBatch]:
    """Build refined-text prompts from Pass 1 rows joined with their plan file.

    Pass 1 returns row_id and raw_asr after joining the sentences list. The
    plan file is the saved row plan from Pass 1, so Pass 2 does not pick
    scores or failures again.
    """
    if not raw_asr_output_path:
        raise ValueError("raw_asr_output_path is required for refined-text-generation")
    if not row_plans_path:
        raise ValueError("row_plans_path is required for refined-text-generation")
    if not failure_catalog_path:
        raise ValueError("failure_catalog_path is required for refined-text-generation")

    with open(raw_asr_output_path, "r", encoding="utf-8") as f:
        # Pass 1 output may be a plain list or a dict that holds a "rows" list.
        raw_rows: list[dict] | dict = json.load(f)
    if isinstance(raw_rows, dict):
        raw_rows = raw_rows.get("rows", [])
    if not isinstance(raw_rows, list) or not raw_rows:
        raise ValueError("raw_asr_output must be a non-empty JSON array")

    plans_by_row_id: dict[str, dict] = load_row_plans(row_plans_path)

    with open(failure_catalog_path, "r", encoding="utf-8") as f:
        failure_entries: list[dict] = json.load(f)["failures"]
    # failure_by_id lets us find a failure's instructions with one lookup.
    failure_by_id: dict[str, dict] = {item["id"]: item for item in failure_entries}

    # Each Pass 1 row must carry these keys, because Pass 2 joins by row_id.
    required_keys: set[str] = {"row_id", "raw_asr"}
    for row in raw_rows:
        if not isinstance(row, dict):
            raise TypeError("raw_asr_output rows must be JSON objects")
        missing_keys: set[str] = required_keys - set(row)
        if missing_keys:
            row_id: str = row.get("row_id", "<unknown>")
            raise ValueError(f"{row_id} missing keys: {sorted(missing_keys)}")
        if row["row_id"] not in plans_by_row_id:
            raise ValueError(f"raw row has no saved plan: {row['row_id']}")

    # Split rows into groups of 3 to 5 rows per model call.
    row_index_groups: list[list[int]] = split_row_indexes(
        len(raw_rows), rows_per_prompt
    )

    prompt_batches: list[PromptBatch] = []
    for group_row_indexes in row_index_groups:
        group_rows: list[dict] = [
            raw_rows[row_index] for row_index in group_row_indexes
        ]
        prompt_row_lines: list[str] = []
        prompt_row_plans: list[dict] = []
        repair_contexts: list[str] = []

        for prompt_row_index, row in enumerate(group_rows):
            row_id: str = row["row_id"]
            row_plan: dict = plans_by_row_id[row_id]
            scores: dict[str, int] = row_plan["scores"]
            score_text: str = (
                f"faithfulness={scores['faithfulness']}, "
                f"noise_removed={scores['noise_removed']}, "
                f"errors_fixed={scores['errors_fixed']}, "
                f"formatting={scores['formatting']}"
            )
            clean: bool = bool(row_plan["clean"])
            failure: str | None = row_plan["failure"]

            # A defect instruction is a plain sentence that tells the model
            # which mistake to make. Empty means "no named defect".
            defect_instruction: str = ""
            if failure:
                # failure_item is one entry from refined_text_failure.json.
                failure_item: dict | None = failure_by_id.get(failure)
                if not failure_item:
                    raise ValueError(f"{row_id} has unknown failure: {failure}")
                # dimension is the score column this failure lowers.
                dimension: str = failure_item["dimension"]
                defect_instruction = failure_item.get("instructions", {}).get(
                    str(scores[dimension]), ""
                )

            # row_context is one readable line sent to the model. It has the
            # raw text, the target scores, and the optional defect instruction.
            prompt_row_id: str = f"r{prompt_row_index + 1}"
            row_context: str = (
                f"row_id={prompt_row_id} | "
                f"scores=({score_text}) | raw_asr={row['raw_asr']}"
            )
            if clean:
                row_context += (
                    " | raw_asr is already clean, so keep the exact same words "
                    "and add capital letters and punctuation so all four scores earn 9"
                )

            if defect_instruction:
                row_context += f" | {defect_instruction}"

            prompt_row_lines.append(f"Row {prompt_row_index + 1}: {row_context}")
            repair_contexts.append(row_context)
            prompt_row_plans.append(
                {
                    **row_plan,
                    "raw_asr": row["raw_asr"],
                    "clean": clean,
                    "prompt_row_id": prompt_row_id,
                    "failure": failure,
                    "index": prompt_row_index,
                    "defect_instruction": defect_instruction,
                }
            )

        prompt_batch_id: str = f"refined_{group_rows[0]['row_id']}"
        prompt_description: str = (
            f"Batch ID: {prompt_batch_id} | Samples: {len(prompt_row_plans)}"
            + "\n\n### Row-by-Row Input\n"
            + "\n".join(prompt_row_lines)
        )
        prompt_batches.append(
            PromptBatch(
                batch_id=prompt_batch_id,
                system_prompt=base_system_prompt,
                user_prompt=base_user_prompt + "\n\n" + prompt_description,
                row_plans=prompt_row_plans,
                repair_contexts=repair_contexts,
            )
        )

    return prompt_batches


def build_prompt(
    phase: str,
    taxonomy_path: str | Path | None = None,
    failure_catalog_path: str | Path | None = None,
    raw_asr_output_path: str | Path | None = None,
    row_plans_path: str | Path | None = None,
    seed: int = 42,
    rows_per_prompt: int = 4,
) -> list[PromptBatch]:
    """Pick the right builder for the phase.

    phase: "raw-asr-generation" or "refined-text-generation".
    taxonomy_path: used by the raw phase only.
    raw_asr_output_path: Pass 1 output, used by the refined phase only.
    row_plans_path: saved Pass 1 plans, used by the refined phase only.
    """
    # The phase name is the switch. Each branch returns the same PromptBatch type.
    if phase == "raw-asr-generation":
        if taxonomy_path is None:
            raise ValueError("taxonomy_path is required for raw-asr-generation")
        return build_raw_prompt_batches(
            taxonomy_path=taxonomy_path,
            base_system_prompt=RAW_ASR_GENERATION_SYSTEM_PROMPT,
            base_user_prompt=RAW_ASR_GENERATION_USER_PROMPT,
            failure_catalog_path=failure_catalog_path,
            seed=seed,
            rows_per_prompt=rows_per_prompt,
        )

    if phase == "refined-text-generation":
        return build_refined_prompt_batches(
            raw_asr_output_path=raw_asr_output_path,
            row_plans_path=row_plans_path,
            base_system_prompt=REFINED_TEXT_GENERATION_SYSTEM_PROMPT,
            base_user_prompt=REFINED_TEXT_GENERATION_USER_PROMPT,
            failure_catalog_path=failure_catalog_path,
            rows_per_prompt=rows_per_prompt,
        )

    raise ValueError(f"unknown phase: {phase}")


def get_response_format(phase: str) -> dict:
    """Return the JSON schema that matches the phase output."""
    if phase == "raw-asr-generation":
        return RAW_ASR_OUTPUT_JSON_SCHEMA
    if phase == "refined-text-generation":
        return REFINED_TEXT_OUTPUT_JSON_SCHEMA
    raise ValueError(f"unknown phase: {phase}")


def get_wave_validator(phase: str) -> WaveValidator:
    """Return the validator that matches the phase output."""
    if phase == "raw-asr-generation":
        return validate_raw_wave
    if phase == "refined-text-generation":
        return validate_refined_wave
    raise ValueError(f"unknown phase: {phase}")


def _procs_checkpoint_path(output_path: Path, procs_id: int) -> Path:
    return output_path.with_name(f"{output_path.stem}.procs{procs_id}.jsonl")


def clear_old_checkpoints(output_path: Path):
    """Delete old per-process save files so a new run starts fresh from batch 0."""
    output_path = Path(output_path)
    if not output_path.parent.exists():
        return
    for ckpt_path in output_path.parent.glob(f"{output_path.stem}.procs*.jsonl"):
        ckpt_path.unlink(missing_ok=True)


def log_banner(text):
    print(
        f"\n--------------------------------  {text} ---------------------------------",
        flush=True,
    )


def print_sample_preview(wave_samples, procs_id, wave_num):
    for wave_idx in sorted(wave_samples):
        rows = wave_samples[wave_idx]
        if rows:
            sample = rows[wave_num % len(rows)]
            log_banner(f"PROC {procs_id} | WAVE {wave_num} SAMPLE PREVIEW")
            print(json.dumps(sample, indent=2, ensure_ascii=False), flush=True)
            return


def collect_batchs_results(output_path, n_procs):
    output_path = Path(output_path)
    all_samples = []
    for procs_id in range(n_procs):
        ckpt_path = _procs_checkpoint_path(output_path, procs_id)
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


def build_final_dataset(
    raw_asr_output_path: str | Path,
    refined_text_output_path: str | Path,
    output_path: str | Path,
) -> int:
    """Join Pass 1 and Pass 2 by row_id and write the final judge dataset."""
    if not raw_asr_output_path or not refined_text_output_path:
        raise ValueError(
            "raw_asr_output and refined_text_output are required for build"
        )

    with open(raw_asr_output_path, "r", encoding="utf-8") as f:
        raw_rows: list[dict] | dict = json.load(f)
    if isinstance(raw_rows, dict):
        raw_rows = raw_rows.get("rows", [])
    if not isinstance(raw_rows, list) or not raw_rows:
        raise ValueError("raw_asr_output must be a non-empty JSON array")

    with open(refined_text_output_path, "r", encoding="utf-8") as f:
        refined_rows: list[dict] | dict = json.load(f)
    if isinstance(refined_rows, dict):
        refined_rows = refined_rows.get("rows", [])
    if not isinstance(refined_rows, list) or not refined_rows:
        raise ValueError("refined_text_output must be a non-empty JSON array")

    refined_by_row_id: dict[str, dict] = {}
    for refined_row in refined_rows:
        shape_error: str = refined_row_shape_check(refined_row)
        if shape_error:
            raise ValueError(f"bad refined_text row: {shape_error}")
        row_id: str = refined_row["row_id"]
        if row_id in refined_by_row_id:
            raise ValueError(f"duplicate refined_text row_id: {row_id}")
        refined_by_row_id[row_id] = refined_row

    final_rows: list[dict] = []
    used_row_ids: set[str] = set()
    for raw_row in raw_rows:
        shape_error: str = raw_saved_row_shape_check(raw_row)
        if shape_error:
            raise ValueError(f"bad raw_asr row: {shape_error}")
        row_id: str = raw_row["row_id"]
        if row_id in used_row_ids:
            raise ValueError(f"duplicate raw_asr row_id: {row_id}")
        used_row_ids.add(row_id)

        refined_row: dict | None = refined_by_row_id.get(row_id)
        if refined_row is None:
            raise ValueError(f"missing refined_text row for {row_id}")

        scores: dict = refined_row["scores"]
        final_rows.append(
            {
                "input": {
                    "raw_asr": raw_row["raw_asr"],
                    "refined_text": refined_row["refined_text"],
                },
                "output": {
                    "faithfulness": scores["faithfulness"],
                    "noise_removed": scores["noise_removed"],
                    "errors_fixed": scores["errors_fixed"],
                    "formatting": scores["formatting"],
                },
            }
        )

    extra_row_ids: set[str] = set(refined_by_row_id) - used_row_ids
    if extra_row_ids:
        raise ValueError(f"{len(extra_row_ids)} refined_text rows have no raw_asr row")

    output_file = Path(output_path)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(final_rows, f, indent=2, ensure_ascii=False)
    return len(final_rows)


def save_in_file(wave_samples, output_path, procs_id):
    ckpt_path = _procs_checkpoint_path(Path(output_path), procs_id)
    ckpt_path.parent.mkdir(parents=True, exist_ok=True)

    written = 0
    with ckpt_path.open("a", encoding="utf-8") as f:
        for wave_idx in sorted(wave_samples):
            for sample in wave_samples[wave_idx]:
                f.write(json.dumps(sample, ensure_ascii=False) + "\n")
                written += 1

    print(f"[PROC {procs_id}] Saved {written} rows to {ckpt_path}", flush=True)


def save_failed_rows(
    failed_rows: list[dict], failed_rows_path: str | Path, procs_id: int
) -> None:
    """Append rows that still failed after all retries to one JSONL file."""
    if not failed_rows:
        return

    output_path = Path(failed_rows_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("a", encoding="utf-8") as f:
        for failed_row in failed_rows:
            f.write(json.dumps(failed_row, ensure_ascii=False, default=str) + "\n")

    log_banner(
        f"PROC {procs_id} | DROPPED {len(failed_rows)} rows after retries "
        f"| path={output_path}"
    )


async def run_generation(
    llm: Any,
    wave_prompt_batch_objects: list[PromptBatch],
    retries: int,
    phase: str,
    validation_func: WaveValidator,
    procs_id: int | None = None,
    failed_rows_path: str | Path | None = None,
) -> dict[int, list[dict]]:
    """
    Run generation and repair retries for one group (wave) of prompt batches.

    wave is list of batch and batch have 3-5 samples to generate.

    phase tells build_failure_prompt which fields the model may change on repair.
    validation_func checks the rows and returns (failed reports, passed rows).
    """

    def get_base_message(system_prompt: str, user_prompt: str) -> list[dict]:
        # Build one chat message pair for one batch.
        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

    # repair_context is used in the repair phase. Later we update this list from the
    # validation result: we remove the samples that pass validation, because the next
    # generation and validation iteration does not need information about passed samples.
    # The same applies to batch_row_plans and batch_indexes.
    wave_repair_contexts: list[list[str]] = []
    wave_row_plans: list[list[dict]] = []
    wave_system_prompts: list[str] = []
    wave_user_prompts: list[str] = []
    for prompt_object in wave_prompt_batch_objects:
        wave_repair_contexts.append(prompt_object.repair_contexts)
        wave_row_plans.append(prompt_object.row_plans)
        wave_system_prompts.append(prompt_object.system_prompt)
        wave_user_prompts.append(prompt_object.user_prompt)

    wave_batch_indexes: list[int] = list(range(len(wave_prompt_batch_objects)))
    wave_messages: list[list[dict]] = []

    for system_prompt, user_prompt in zip(wave_system_prompts, wave_user_prompts):
        base_messages = get_base_message(system_prompt, user_prompt)
        wave_messages.append(base_messages)

    passed_samples: dict[int, list[dict]] = {
        batch_index: [] for batch_index in wave_batch_indexes
    }
    # Keep the last failure details so rows that never pass can be logged.
    last_failure_details: dict[int, dict] = {}

    process_label: str = f"PROC {procs_id}" if procs_id is not None else "RUN"
    for try_number in range(1, retries + 1):
        if not wave_batch_indexes:
            break
        log_banner(
            f"{process_label} | TRY {try_number}/{retries} | active_batches={len(wave_batch_indexes)}"
        )

        result: list[tuple[Any, str]] = await llm.generate(messages=wave_messages)

        # result has one item per active batch. Build the matching plan list
        # in the same order, so result index 0 matches plan index 0.
        active_row_plans: list[list[dict]] = [
            wave_row_plans[batch_index] for batch_index in wave_batch_indexes
        ]
        validation_failed_samples: list[dict]
        validation_passed_samples: list[list[dict]]
        validation_failed_samples, validation_passed_samples = validation_func(
            result, active_row_plans
        )
        passed_count: int = sum(len(rows) for rows in validation_passed_samples)
        failed_count: int = sum(
            len(report["failed_row_indexes"]) for report in validation_failed_samples
        )
        print(
            f"[{process_label}] pass={passed_count} | fail={failed_count}", flush=True
        )

        next_batch_indexes_to_try: list[int] = []
        next_retry_messages: list[list[dict]] = []

        # result_idx is the position in this attempt's result list.
        # batch_index is the original position in the wave.
        # broken_rows are model outputs that failed validation.
        # broken_failure_reason explains why each bad row failed.
        # broken_row_indexes are the positions of failed rows inside this batch.
        for result_idx, batch_index in enumerate(wave_batch_indexes):
            passed_samples[batch_index].extend(validation_passed_samples[result_idx])

            failed_report: dict = validation_failed_samples[result_idx]
            broken_rows: list[Any] = failed_report["broken_row_outputs"]
            broken_failure_reason: list[str] = failed_report["failure_messages"]
            broken_row_indexes: list[int] = failed_report["failed_row_indexes"]

            if not broken_rows:
                continue

            last_failure_details[batch_index] = {
                "broken_rows": broken_rows,
                "failure_messages": broken_failure_reason,
                "failed_row_indexes": broken_row_indexes,
            }

            # Update step: remove the sample row plan lines and row plan dicts that
            # pass validation, and keep the failed sample plans and dicts for the next retry iteration.
            wave_repair_contexts[batch_index] = [
                plan_line
                for row_index, plan_line in enumerate(wave_repair_contexts[batch_index])
                if row_index in broken_row_indexes
            ]
            wave_row_plans[batch_index] = [
                plan_dict
                for row_index, plan_dict in enumerate(wave_row_plans[batch_index])
                if row_index in broken_row_indexes
            ]
            # Build a failure prompt for the failed samples and use this prompt as a user_prompt,
            # so in the next iteration the model should repair them.
            # Update batch_index so the next iteration only cares about those batch indexes
            # and the samples left in them.
            repair_prompt: str = build_failure_prompt(
                broken_rows,
                broken_failure_reason,
                wave_repair_contexts[batch_index],
                phase,
            )
            # Add this batch to the next retry list. Do not change the current
            # wave_batch_indexes while the loop is still using it.
            next_batch_indexes_to_try.append(batch_index)
            next_retry_messages.append(
                get_base_message(
                    system_prompt=wave_system_prompts[batch_index],
                    user_prompt=repair_prompt,
                )
            )

        # Move to the next attempt with only the batches that still have failures.
        wave_batch_indexes = next_batch_indexes_to_try
        wave_messages = next_retry_messages

    # Any batch still active here failed every retry. Save its rows with the
    # matching broken output and error so they can be inspected later.
    failed_rows: list[dict] = []
    for batch_index in wave_batch_indexes:
        failure_detail: dict | None = last_failure_details.get(batch_index)
        if not failure_detail:
            continue
        batch_id: str = wave_prompt_batch_objects[batch_index].batch_id
        for row_plan, broken_row, error_message in zip(
            wave_row_plans[batch_index],
            failure_detail["broken_rows"],
            failure_detail["failure_messages"],
        ):
            failed_rows.append(
                {
                    "procs_id": procs_id,
                    "batch_id": batch_id,
                    "phase": phase,
                    "row_plan": row_plan,
                    "broken_output": broken_row,
                    "error": error_message,
                }
            )

    if failed_rows and failed_rows_path:
        save_failed_rows(failed_rows, failed_rows_path, procs_id or 0)
    elif failed_rows:
        print(json.dumps(failed_rows, indent=2, ensure_ascii=False), flush=True)

    return passed_samples


def worker(procs_id: int, procs_batches: list, phase: str, args) -> None:
    asyncio.run(worker_async(procs_id, procs_batches, phase, args))


async def worker_async(
    procs_id: int,
    procs_batches: list[tuple[int, PromptBatch]],
    phase: str,
    args,
) -> None:
    # The phase picks both the output schema and the validator.
    response_format: dict = get_response_format(phase)
    validation_func: WaveValidator = get_wave_validator(phase)

    # Import here so the build subcommand and --help do not need openai/pydantic.
    from llm.utilities import build_llm_client

    # build_llm_client is async only to keep one call style for both clients.
    # Both constructors are blocking, so this await adds no real concurrency.
    llm_client = await build_llm_client(
        device_id=procs_id,
        is_vllm=args.backend == "vllm",
        args=args,
        response_format=response_format,
    )

    log_banner(f"PROC {procs_id} READY | batches={len(procs_batches)}")
    total_waves: int = (len(procs_batches) + args.batch_size - 1) // args.batch_size

    for i in range(0, len(procs_batches), args.batch_size):
        wave_num: int = i // args.batch_size + 1
        wave: list[tuple[int, PromptBatch]] = procs_batches[i : i + args.batch_size]
        wave_prompt_batch_objects: list[PromptBatch] = [
            prompt_batch for _, prompt_batch in wave
        ]

        log_banner(
            f"PROC {procs_id} | WAVE {wave_num}/{total_waves} | batches={len(wave)}"
        )
        wave_samples = await run_generation(
            llm=llm_client,
            wave_prompt_batch_objects=wave_prompt_batch_objects,
            retries=args.retries,
            phase=phase,
            validation_func=validation_func,
            procs_id=procs_id,
            failed_rows_path=Path(str(args.output_path) + ".failed_rows.jsonl"),
        )
        save_in_file(wave_samples, args.output_path, procs_id)
        print_sample_preview(wave_samples, procs_id, wave_num)


GENERATION_PHASE_BY_COMMAND: dict[str, str] = {
    "raw": "raw-asr-generation",
    "refined": "refined-text-generation",
}


def build_arg_parser() -> argparse.ArgumentParser:
    """Build the command-line parser with raw, refined, and build subcommands."""
    project_root = Path(__file__).resolve().parent.parent
    data_taxonomy_dir = project_root / "data" / "taxonomy"
    data_output_dir = project_root / "data" / "output"

    def add_generation_args(command_parser: argparse.ArgumentParser) -> None:
        """Add model and process flags shared by both generation commands."""
        command_parser.add_argument("--model", type=str, default="Qwen/Qwen3-8B-AWQ")
        command_parser.add_argument("--backend", choices=["vllm", "api"], default="api")
        command_parser.add_argument("--tensor-parallel-size", type=int, default=1)
        command_parser.add_argument(
            "--batch-size",
            type=int,
            default=12,
            help="number of prompt batches per wave, not rows per model call",
        )
        command_parser.add_argument(
            "--rows-per-prompt",
            type=int,
            choices=[3, 4, 5],
            default=4,
            help="rows in one model call",
        )
        command_parser.add_argument("--seed", type=int, default=42)
        command_parser.add_argument("--temperature", type=float, default=0.7)
        command_parser.add_argument("--max-tokens", type=int, default=3500)
        command_parser.add_argument("--n-procs", type=int, default=2)
        command_parser.add_argument("--max-model-len", type=int, default=16384)
        command_parser.add_argument(
            "--gpu-memory-utilization", type=float, default=0.90
        )
        command_parser.add_argument("--dtype", default="half")
        command_parser.add_argument("--quantization", default="awq")
        command_parser.add_argument("--retries", type=int, default=3)

    parser = argparse.ArgumentParser(
        description="Generate the two-pass judge dataset, then build the final JSON."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    raw_parser = subparsers.add_parser(
        "raw", help="Pass 1: generate raw_asr and save row plans"
    )
    raw_parser.add_argument(
        "--taxonomy", type=Path, default=data_taxonomy_dir / "taxonomy.json"
    )
    raw_parser.add_argument(
        "--refined_text_failure",
        type=Path,
        default=data_taxonomy_dir / "refined_text_failure.json",
    )
    raw_parser.add_argument(
        "--raw-asr-output",
        type=Path,
        default=data_output_dir / "raw_asr.json",
    )
    raw_parser.add_argument(
        "--row-plans",
        type=Path,
        default=data_output_dir / "row_plans.json",
    )
    add_generation_args(raw_parser)

    refined_parser = subparsers.add_parser(
        "refined", help="Pass 2: generate refined_text from raw_asr and row plans"
    )
    refined_parser.add_argument(
        "--refined_text_failure",
        type=Path,
        default=data_taxonomy_dir / "refined_text_failure.json",
    )
    refined_parser.add_argument(
        "--raw-asr-output",
        type=Path,
        default=data_output_dir / "raw_asr.json",
    )
    refined_parser.add_argument(
        "--refined-text-output",
        type=Path,
        default=data_output_dir / "refined_text.json",
    )
    refined_parser.add_argument(
        "--row-plans",
        type=Path,
        default=data_output_dir / "row_plans.json",
    )
    add_generation_args(refined_parser)

    build_parser = subparsers.add_parser(
        "build", help="join raw_asr and refined_text by row_id"
    )
    build_parser.add_argument(
        "--raw-asr-output",
        type=Path,
        default=data_output_dir / "raw_asr.json",
    )
    build_parser.add_argument(
        "--refined-text-output",
        type=Path,
        default=data_output_dir / "refined_text.json",
    )
    build_parser.add_argument(
        "--output_path",
        type=Path,
        default=data_output_dir / "judge_dataset.json",
    )

    return parser


async def main():
    parser = build_arg_parser()
    args = parser.parse_args()

    if args.command == "build":
        final_count: int = build_final_dataset(
            args.raw_asr_output,
            args.refined_text_output,
            args.output_path,
        )
        log_banner(f"BUILD DONE | rows={final_count} | path={args.output_path}")
        return

    phase: str = GENERATION_PHASE_BY_COMMAND[args.command]
    # Each generation command writes to its own path.
    if args.command == "raw":
        args.output_path = args.raw_asr_output
    else:
        args.output_path = args.refined_text_output

    batch_prompts: list[PromptBatch] = build_prompt(
        phase=phase,
        taxonomy_path=getattr(args, "taxonomy", None),
        failure_catalog_path=args.refined_text_failure,
        raw_asr_output_path=args.raw_asr_output,
        row_plans_path=args.row_plans,
        seed=args.seed,
        rows_per_prompt=args.rows_per_prompt,
    )

    if args.command == "raw":
        plan_count: int = save_row_plans(batch_prompts, args.row_plans)
        log_banner(f"SAVED PLANS | rows={plan_count} | path={args.row_plans}")

    all_batchs = list(enumerate(batch_prompts))

    clear_old_checkpoints(args.output_path)
    Path(str(args.output_path) + ".failed_rows.jsonl").unlink(missing_ok=True)

    log_banner(
        f"START | command={args.command} | batches={len(all_batchs)} | "
        f"n_procs={args.n_procs} | batch_size={args.batch_size}"
    )

    ctx = multiprocessing.get_context("spawn")
    processes = []
    for procs_idx in range(args.n_procs):
        procs_batches = all_batchs[procs_idx :: args.n_procs]
        process = ctx.Process(
            target=worker,
            args=(
                procs_idx,
                procs_batches,
                phase,
                args,
            ),
        )
        process.start()
        processes.append(process)

    for process in processes:
        process.join()

    collect_batchs_results(args.output_path, args.n_procs)


if __name__ == "__main__":
    asyncio.run(main())
