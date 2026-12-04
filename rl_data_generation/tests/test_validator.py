"""Unit tests for trajectory planner, 6-gate validator, and GRPO exporter."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from export_grpo import export_grpo_dataset  # noqa: E402
from trajectory_planner import build_trajectory_plan  # noqa: E402
from validator import (  # noqa: E402
    audit_gold_calibration,
    load_config,
    load_records,
    merge_and_split_batch,
    validate_dataset,
    validate_sample,
)


class ValidatorAndPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.root_dir, cls.config = load_config(ROOT / "config.json")
        cls.gold_rows = [
            r
            for r in load_records(cls.root_dir / cls.config["paths"]["gold_calibration"])
            if r.get("record_type") == "gold"
        ]

    def test_gold_calibration_passes_and_rejected_fail(self) -> None:
        report = audit_gold_calibration(self.root_dir, self.config)
        self.assertTrue(report["passed"], msg=json.dumps(report, indent=2))
        self.assertEqual(report["gold_total"], 45)
        self.assertEqual(report["gold_passed"], 45)
        self.assertEqual(report["rejected_total"], 5)
        self.assertEqual(report["rejected_caught"], 5)

    def test_rejects_markdown_leak(self) -> None:
        sample = dict(self.gold_rows[10])  # clean short sample idx 10
        sample["raw_asr"] = "Please push your `rebase` branch before noon so we can run smoke."
        sample["refined_text"] = "Please push your `rebase` branch before noon so we can run smoke."
        ok, reasons, _ = validate_sample(sample, self.config)
        self.assertFalse(ok)
        self.assertTrue(any("markdown" in r.lower() for r in reasons))

    def test_rejects_non_word_truncation_but_allows_real_1e_and_homophones(self) -> None:
        # idx 1 has valid 1e 'crashed' -> 'crash', idx 22 has homophone 'bread' -> 'bred'
        ok, reasons, _ = validate_sample(self.gold_rows[1], self.config)
        self.assertTrue(ok, msg=reasons)
        ok_hom, reasons_hom, _ = validate_sample(self.gold_rows[22], self.config)
        self.assertTrue(ok_hom, msg=reasons_hom)
        # Phonetic digraph reduction 'daemon' -> 'demon' should also be allowed cleanly
        from validator import is_mechanical_truncation  # noqa: E402
        self.assertFalse(is_mechanical_truncation("daemon", "demon"))
        self.assertFalse(is_mechanical_truncation("bread", "bred"))

        bad = json.loads(json.dumps(self.gold_rows[10]))
        bad["trajectory"]["difficulty"] = "medium"
        bad["trajectory"]["error_mix"] = ["1"]
        bad["trajectory"]["acoustic_subtypes"] = ["1e"]
        bad["applied_errors"] = [{"category": "1e", "clean_span": "configure", "noisy_span": "configur"}]
        bad["raw_asr"] = "Please configur your rebase branch before noon so we can run smoke suite."
        bad["refined_text"] = "Please configure your rebase branch before noon so we can run smoke suite."
        ok_bad, reasons_bad, _ = validate_sample(bad, self.config)
        self.assertFalse(ok_bad)
        self.assertTrue(any("truncation" in r.lower() for r in reasons_bad))

    def test_rejects_lazy_space_only_splits(self) -> None:
        bad = json.loads(json.dumps(self.gold_rows[11]))  # idx 11 short/light
        bad["applied_errors"] = [
            {"category": "5", "clean_span": "", "noisy_span": "uh"},
            {"category": "4", "clean_span": "Please", "noisy_span": "please"},
            {"category": "1c", "clean_span": "instead", "noisy_span": "in stead"},
        ]
        bad["trajectory"]["acoustic_subtypes"] = ["1c"]
        bad["raw_asr"] = "uh please mail the heavy parcel to 14 Oak Lane in stead of my home office"
        ok, reasons, _ = validate_sample(bad, self.config)
        self.assertFalse(ok)
        self.assertTrue(any("lazy" in r.lower() for r in reasons))

    def test_rejects_wrong_field_order(self) -> None:
        bad = {
            "index": self.gold_rows[10]["index"],
            "trajectory": self.gold_rows[10]["trajectory"],
            "raw_asr": self.gold_rows[10]["raw_asr"],
            "refined_text": self.gold_rows[10]["refined_text"],
            "applied_errors": self.gold_rows[10]["applied_errors"],
        }
        ok, reasons, _ = validate_sample(bad, self.config, check_field_order=True)
        self.assertFalse(ok)
        self.assertTrue(any("field order" in r.lower() for r in reasons))

    def test_rejects_surface_only_errors_on_hard_or_medium(self) -> None:
        bad = json.loads(json.dumps(self.gold_rows[11]))  # short/light
        bad["trajectory"]["error_mix"] = ["4"]
        bad["trajectory"]["acoustic_subtypes"] = []
        bad["applied_errors"] = [{"category": "4", "clean_span": "Please", "noisy_span": "please"}]
        bad["raw_asr"] = "please mail the heavy parcel to 14 Oak Lane instead of my home office"
        ok, reasons, _ = validate_sample(bad, self.config)
        self.assertFalse(ok)
        self.assertTrue(any("core_errors" in r.lower() or "distortion" in r.lower() for r in reasons))

    def test_rejects_sft_leakage(self) -> None:
        sft_eval = json.loads(
            (self.root_dir / self.config["paths"]["dedup_sources"][0]).read_text(encoding="utf-8")
        )
        leak = json.loads(json.dumps(self.gold_rows[10]))
        leak["refined_text"] = sft_eval[0]["refined_text"]
        leak["raw_asr"] = sft_eval[0]["refined_text"].replace("`", "")
        report = validate_dataset([leak], self.config, self.root_dir, check_sft_leakage=True)
        self.assertFalse(report["passed"])
        self.assertEqual(report["valid_count"], 1)
        self.assertTrue(any("sft leakage" in w.lower() for w in report["corpus_warnings"]))

    def test_trajectory_planner_matches_locked_proportions(self) -> None:
        plan = build_trajectory_plan(ROOT / "config.json", total_samples=2000, batch_size=10, seed=42)
        summary = plan["summary"]
        self.assertEqual(summary["total_samples"], 2000)
        self.assertEqual(summary["num_batches"], 200)
        self.assertEqual(summary["lengths"], {"short": 700, "medium": 800, "long": 500})
        self.assertEqual(summary["difficulties"], {"hard": 800, "medium": 800, "light": 300, "clean": 100})
        self.assertEqual(summary["domains"], {"tech": 1500, "everyday": 500})

        core_cats = set(self.config["core_word_error_categories"])
        for batch in plan["batches"]:
            self.assertEqual(len(batch["items"]), 10)
            for item in batch["items"]:
                if item["difficulty"] == "clean":
                    self.assertEqual(item["error_mix"], ["10"])
                    self.assertEqual(item["acoustic_subtypes"], [])
                else:
                    self.assertTrue(any(c in core_cats for c in item["error_mix"]))

    def test_planner_category_balance_and_feasibility(self) -> None:
        from collections import Counter

        plan = build_trajectory_plan(ROOT / "config.json", total_samples=2000, batch_size=10, seed=42)
        items = [it for batch in plan["batches"] for it in batch["items"]]
        core = set(self.config["core_word_error_categories"])
        caps = self.config["category_allocation"]["max_errors_per_category_per_sample"]
        default_cap = int(caps.get("default", 6))
        occurrence: Counter[str] = Counter()

        for item in items:
            if item["difficulty"] == "clean":
                self.assertEqual(item["category_counts"], {})
                continue
            lt, dt = item["length_tier"], item["difficulty"]
            core_n = sum(v for c, v in item["category_counts"].items() if c in core)
            cmin, cmax = self.config["difficulty_tiers"][dt]["core_errors_range"][lt]
            self.assertTrue(cmin <= core_n <= cmax, msg=f"{item['index']} core={core_n}")
            k = len(item["category_counts"])
            self.assertTrue(
                self.config["length_tiers"][lt]["min_error_types"]
                <= k
                <= self.config["length_tiers"][lt]["max_error_types"],
                msg=f"{item['index']} types={k}",
            )
            self.assertEqual(
                item["category_counts"].get("1", 0), len(item["acoustic_subtypes"])
            )
            for c, v in item["category_counts"].items():
                self.assertLessEqual(v, int(caps.get(c, default_cap)), msg=f"{item['index']} cap {c}")
                occurrence[c] += v

        total = sum(occurrence.values())
        expected_cat1 = self.config["categories"]["1_acoustic_phonetic"]["target_share"] / 0.95
        self.assertLess(abs(occurrence["1"] / total - expected_cat1), 0.03)

    def test_rejects_category_counts_mismatch(self) -> None:
        bad = json.loads(json.dumps(self.gold_rows[0]))
        bad["trajectory"]["category_counts"] = {"1": 999}
        ok, reasons, _ = validate_sample(bad, self.config)
        self.assertFalse(ok)
        self.assertTrue(any("category_counts" in r for r in reasons))

    def test_merge_feedback_and_replan_escalation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            batch_path = tmp_dir / "batch.json"
            passed_path = tmp_dir / "passed.jsonl"
            failed_path = tmp_dir / "left.json"
            bad_row = json.loads(json.dumps(self.gold_rows[1]))
            bad_row["raw_asr"] = "`AddressSanitizer` leaked"
            batch_path.write_text(
                json.dumps([bad_row], ensure_ascii=False), encoding="utf-8"
            )

            for expected_attempt in (1, 2, 3):
                res = merge_and_split_batch(
                    batch_path, passed_path, failed_path, self.config, self.root_dir
                )
                self.assertEqual(res["failed_count"], 1)
                queue = json.loads(failed_path.read_text(encoding="utf-8"))
                self.assertEqual(queue[0]["attempt_count"], expected_attempt)
                self.assertIn("issues", queue[0]["feedback"])
                self.assertIn("history", queue[0]["feedback"])
                if expected_attempt < 3:
                    self.assertFalse(queue[0].get("needs_replan", False))
                else:
                    self.assertTrue(queue[0].get("needs_replan"))
                    self.assertEqual(res["needs_replan_count"], 1)

    def test_merge_split_and_export_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            batch_path = tmp_dir / "batch.json"
            passed_path = tmp_dir / "passed.jsonl"
            failed_path = tmp_dir / "left.json"
            export_path = tmp_dir / "grpo_train.json"

            bad_row = json.loads(json.dumps(self.gold_rows[1]))
            bad_row["raw_asr"] = "`AddressSanitizer` leaked"
            batch_path.write_text(
                json.dumps([self.gold_rows[10], bad_row], ensure_ascii=False),
                encoding="utf-8",
            )

            res = merge_and_split_batch(
                batch_path, passed_path, failed_path, self.config, self.root_dir
            )
            self.assertEqual(res["passed_count"], 1)
            self.assertEqual(res["failed_count"], 1)
            self.assertEqual(len(load_records(passed_path)), 1)
            self.assertEqual(len(json.loads(failed_path.read_text(encoding="utf-8"))), 1)

            exp = export_grpo_dataset(
                passed_path,
                output_path=export_path,
                config_path=ROOT / "config.json",
                require_empty_retry_queue=False,
            )
            self.assertEqual(exp["exported_count"], 1)
            out_data = json.loads(export_path.read_text(encoding="utf-8"))
            self.assertEqual(out_data[0], {"input": {"raw_asr": self.gold_rows[10]["raw_asr"]}})


if __name__ == "__main__":
    unittest.main()
