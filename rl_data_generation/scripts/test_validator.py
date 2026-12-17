"""Unit tests for sentence-based RL validator, taxonomy, prompts, and pipeline."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "code"))
sys.path.insert(0, str(ROOT / "taxonomy"))

from data_generation_pipeline import (  # noqa: E402
    build_grpo_dataset,
    save_in_file,
)
from prompt.prompts import make_retry_prompts, make_user_prompts  # noqa: E402
from taxonomy_generation import (  # noqa: E402
    DIFFICULTY_RULES,
    SENTENCE_RANGES,
    build_taxonomy,
    load_noises,
)
from validator import validate_sample, validate_samples  # noqa: E402


class ValidatorAndPipelineTests(unittest.TestCase):
    SAMPLE_TEXT = "please check the staging queue worker logs before we deploy tomorrow"

    def test_rejects_markdown_leak(self) -> None:
        sample = {
            "index": 10,
            "size": "short",
            "difficulty": "medium",
            "raw_asr": "Please push your `rebase` branch before noon so we can run smoke.",
        }
        ok, reasons = validate_sample(sample)
        self.assertFalse(ok)
        self.assertTrue(any("markdown" in r.lower() for r in reasons))

    def test_rejects_clean_sample_tags_and_cutoffs(self) -> None:
        tagged = {"index": 1, "size": "short", "difficulty": "clean", "raw_asr": "Push [cough] now."}
        ok_tag, reasons_tag = validate_sample(tagged)
        self.assertFalse(ok_tag)
        self.assertTrue(any("tag" in r.lower() for r in reasons_tag))

        cutoff = {"index": 2, "size": "short", "difficulty": "clean", "raw_asr": "Push branch now..."}
        ok_cut, reasons_cut = validate_sample(cutoff)
        self.assertFalse(ok_cut)
        self.assertTrue(any("cut-off" in r.lower() for r in reasons_cut))

    def test_rejects_wrong_sentence_count(self) -> None:
        bad_exact = {
            "index": 500,
            "size": "medium",
            "sentence_count": 3,
            "difficulty": "medium",
            "sentences": ["only one sentence"],
        }
        ok, reasons = validate_sample(bad_exact)
        self.assertFalse(ok)
        self.assertTrue(any("sentence count" in r.lower() for r in reasons))

        bad_tier = {
            "index": 501,
            "size": "long",
            "difficulty": "medium",
            "sentences": ["one", "two"],
        }
        ok_t, reasons_t = validate_sample(bad_tier)
        self.assertFalse(ok_t)
        self.assertTrue(any("sentence count" in r.lower() for r in reasons_t))

    def test_taxonomy_uses_shared_noises_and_difficulty_groups(self) -> None:
        samples = build_taxonomy(total_samples=2000, seed=42)
        self.assertEqual(len(samples), 2000)
        self.assertEqual(Counter(s["size"] for s in samples), {"short": 700, "medium": 800, "long": 500})
        self.assertEqual(
            Counter(s["difficulty"] for s in samples),
            {"hard": 800, "medium": 800, "light": 300, "clean": 100},
        )
        valid_noise_ids = {n["id"] for n in load_noises()}
        for idx, sample in enumerate(samples):
            self.assertEqual(sample["index"], idx)
            s_min, s_max = SENTENCE_RANGES[sample["size"]]
            self.assertTrue(s_min <= sample["sentence_count"] <= s_max)
            self.assertIn(sample["category"], {"technical", "everyday"})
            if sample["difficulty"] == "clean":
                self.assertEqual(sample["noises"], [])
                self.assertEqual(sample["total_noise_count"], 0)
            else:
                rules = DIFFICULTY_RULES[sample["size"]][sample["difficulty"]]
                t_min, t_max = rules["noise_type_range"]
                n_min, n_max = rules["noise_count_range"]
                self.assertTrue(t_min <= len(sample["noises"]) <= t_max)
                self.assertTrue(n_min <= sample["total_noise_count"] <= n_max)
                self.assertEqual(sum(n["count"] for n in sample["noises"]), sample["total_noise_count"])
                for noise in sample["noises"]:
                    self.assertIn(noise["id"], valid_noise_ids)

    def test_prompts_render_shared_noises_and_retries(self) -> None:
        samples = build_taxonomy(total_samples=20, seed=42)
        prompts = make_user_prompts(samples[:2])
        self.assertEqual(len(prompts), 2)
        self.assertIn("Exact sentence count:", prompts[0])
        self.assertIn("Noises:", prompts[0])

        failed = [{"index": samples[0]["index"], "reason": "Sentence count 1 != expected 2."}]
        retries = make_retry_prompts(failed, [samples[0]])
        self.assertEqual(len(retries), 1)
        self.assertIn("Sentence count 1 != expected 2.", retries[0])

    def test_validate_samples_and_build_grpo_dataset(self) -> None:
        sample_good = {
            "index": 10,
            "size": "short",
            "sentence_count": 1,
            "difficulty": "medium",
            "category": "technical",
            "domain": "devops",
            "scenario": "checking logs",
        }
        sample_bad = dict(sample_good, index=11, sentence_count=2)
        results = [
            {"output": json.dumps({"index": 10, "sentences": [self.SAMPLE_TEXT]}), "error": None, "finish_reason": "stop"},
            {"output": json.dumps({"index": 11, "sentences": ["only one sentence"]}), "error": None, "finish_reason": "stop"},
        ]

        passed, failed = validate_samples(results, [sample_good, sample_bad])
        self.assertEqual(len(passed), 1)
        self.assertEqual(len(failed), 1)
        self.assertEqual(passed[0]["raw_asr"], self.SAMPLE_TEXT)

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            raw_path = tdir / "generated_raw_asr.jsonl"
            export_path = tdir / "grpo_train.json"
            save_in_file(passed, output_file=raw_path)
            build_grpo_dataset(input_path=raw_path, output_path=export_path)
            out_data = json.loads(export_path.read_text(encoding="utf-8"))
            self.assertEqual(out_data, [{"input": {"raw_asr": self.SAMPLE_TEXT}}])


if __name__ == "__main__":
    unittest.main()
