"""Validate and export stripped GRPO training records matching rl_training.py."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validator import load_config, load_records, validate_dataset


def export_grpo_dataset(
    input_path: Path,
    output_path: Optional[Path] = None,
    config_path: Optional[Path] = None,
    require_empty_retry_queue: bool = True,
) -> Dict[str, Any]:
    """Verify Gates 1-5 on scratch records, strip metadata, and export final JSON."""
    root_dir, config = load_config(config_path)
    out_file = output_path if output_path else (root_dir / config["paths"]["final_export"]).resolve()

    if require_empty_retry_queue:
        retry_path = (root_dir / config["paths"]["retry_queue"]).resolve()
        if retry_path.exists():
            pending = json.loads(retry_path.read_text(encoding="utf-8"))
            if pending:
                raise ValueError(
                    f"Retry queue {retry_path} is not empty ({len(pending)} items remaining)"
                )

    records = load_records(input_path)
    report = validate_dataset(
        records, config, root_dir, check_sft_leakage=True, check_field_order=True
    )
    if not report["passed"]:
        raise ValueError(
            f"Validation failed ({report['failed_count']} invalid rows, warnings={report['corpus_warnings']})"
        )

    exported: List[Dict[str, Dict[str, str]]] = [
        {"input": {"raw_asr": rec["raw_asr"]}} for rec in sorted(records, key=lambda r: int(r["index"]))
    ]

    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(exported, indent=2, ensure_ascii=False), encoding="utf-8")

    # Round-trip verify schema matching rl_training.py _formatting_policy_model_func
    loaded = json.loads(out_file.read_text(encoding="utf-8"))
    assert len(loaded) == len(exported)
    for item in loaded:
        assert list(item.keys()) == ["input"]
        assert list(item["input"].keys()) == ["raw_asr"]
        assert isinstance(item["input"]["raw_asr"], str) and item["input"]["raw_asr"].strip()

    return {
        "exported_count": len(loaded),
        "output_path": str(out_file),
        "balance": report["balance"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Export stripped GRPO training dataset")
    parser.add_argument("input_path", type=Path, help="Verified scratch JSONL/JSON path")
    parser.add_argument("--out", type=Path, default=None, help="Output JSON path override")
    parser.add_argument("--config", type=Path, default=None, help="Path to config.json")
    parser.add_argument(
        "--ignore-retry-queue",
        action="store_true",
        help="Skip checking that data/left_samples.json is empty",
    )
    args = parser.parse_args()

    result = export_grpo_dataset(
        input_path=args.input_path,
        output_path=args.out,
        config_path=args.config,
        require_empty_retry_queue=not args.ignore_retry_queue,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
