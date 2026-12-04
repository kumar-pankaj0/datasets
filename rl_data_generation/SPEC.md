# GRPO `raw_asr` Dataset Specification

## 1. Goal & Scope

Generate a `raw_asr`-only dataset for RL (GRPO) training inside `~/project/fine_tuning/datasets/rl_data_generation`.

- **No `refined_text` targets:** The judge model in `~/project/fine_tuning/src/fine_tuning/policy_model_training/rl_training.py` scores policy outputs directly.
- **Target export format:** Matches `rl_training.py:377-393` nested JSON structure (`data/grpo_train.json`).
- **Two-stage record lifecycle:** Generators emit internal scratch records with **strict field order `applied_errors` → `raw_asr` → `refined_text`** (planning exact errors first helps the LLM write natural messy `raw_asr` directly, then write `refined_text` for Gate 3 cross-checking). `export_grpo.py` strips metadata to the final schema below after all gates pass.
- **Explicit category counts:** Every non-clean trajectory locks `category_counts` (exact errors per category). Categories are allocated by a global quota over all samples, independent of difficulty and length, so hard/short samples are not forced to carry acoustic noise.
- **Closed retry loop:** Failed records store `attempt_count`, `cell_id`, structured `feedback` (measured value, target, action), and `feedback.history`. After `max_attempts_per_index` the record is flagged `needs_replan`, and the planner re-draws a feasible recipe for that index.
- **No Markdown inside `raw_asr`:** Input must look like raw speech-to-text transcripts (no backticks, bold, bullet lists, headers, or code fences).
- **Anti-example-bias rule:** This spec and all generator prompts define errors by **mechanism only** — never hardcode literal error strings in prompts. Keep concrete examples strictly in `data/gold_calibration.jsonl` and sample 3 random shots dynamically per batch.
- **Single source of truth:** All counts, tier bounds, category weights, and validation thresholds live in `config.json` and are loaded directly by code.

**Final Export Schema (`data/grpo_train.json`):**

```json
{
  "input": {
    "raw_asr": "<plain_raw_asr_transcript_string>"
  }
}
```

**Internal Scratch Schema (`scratch/batch_*_output.json`, pre-export validation only):**

```json
{
  "index": 0,
  "trajectory": {
    "domain": "tech|everyday",
    "length_tier": "short|medium|long",
    "difficulty": "hard|medium|light|clean",
    "error_budget": { "min_types": 2, "max_types": 4, "min_errors": 2, "max_errors": 4 },
    "error_mix": ["1", "5"],
    "category_counts": { "1": 2, "5": 1 },
    "acoustic_subtypes": ["1c"],
    "speaker_condition": "fast_mumble"
  },
  "applied_errors": [
    { "category": "1c", "clean_span": "database", "noisy_span": "day to base" },
    { "category": "5", "clean_span": "", "noisy_span": "uh" }
  ],
  "raw_asr": "<plain_raw_asr_transcript_string>",
  "refined_text": "<clean_reference_utterance>"
}
```

---

## 2. Repository Structure (Standard Reusable Layout)

```text
rl_data_generation/
├── SPEC.md                     # Single source of truth: schema, error map, gates, contracts
├── config.json                 # Machine-readable counts, weights, thresholds (read by scripts)
├── README.md                   # Dataset card: observed audit stats, previews, loading snippet
├── .agents/skills/grpo-asr-generator/
│   └── SKILL.md                # Worker-only rules & anti-cheat instructions (isolated from validator)
├── docs/
│   ├── RUNBOOK.md              # Step-by-step loop: gold -> generate -> validate -> retry -> spot check
│   └── spot_check_50.md        # 50-sample human audit log before release
├── data/
│   ├── gold_calibration.jsonl  # 45 gold examples + rejected anti-examples
│   ├── left_samples.json       # Failed retry queue (must be empty [] on release)
│   └── grpo_train.json         # Final stripped GRPO training dataset (2,000 samples)
├── src/
│   ├── trajectory_planner.py   # Assigns balanced pre-locked trajectory tuples per sample
│   ├── validator.py            # Black-box 6-gate validator + --merge-passed / --split-failed
│   └── export_grpo.py          # Strips scratch fields and verifies final consumer schema
├── tests/
│   └── test_validator.py       # Unit tests for gates, schema, and anti-shortcut checks
└── scratch/                    # Gitignored intermediate batch files and retry rounds
```

---

## 3. Step 1 — Complete Real-World `raw_asr` Error & Noise Map

Covers all judge-tested behaviors (`rl_training.py:135-157`) **plus** all real-world ASR failure modes. Sampling follows locked `config.json` weights so no single noise type dominates.

| Category | Mechanism / Noise Pattern (No Hardcoded Strings) | Policy / Judge Expectation | Target Share |
| :--- | :--- | :--- | :--- |
| **1. Acoustic & Phonetic Errors** | Same-sound/different-word confusions from bad mics, quantized/local STT models, and fast speech (see 7 child trajectories in Section 3.1) | Reconstruct intended words and symbols from context | `25%` |
| **2. Proper Noun & Accent Drift** | Personal names, libraries, product names, or accented syllables substituted with phonetically similar everyday words | Recover domain/context-valid proper nouns without hallucinating | `10%` |
| **3. Numbers, Versions & Alphanumerics** | Spelled-out numbers, inconsistent numeric/unit formats, spoken IPs, ports, URLs, emails, acronyms, and version strings | Normalize into clean, standard written forms | `10%` |
| **4. Punctuation & Casing Collapse** | Run-on walls of text with missing periods/commas, all-lowercase output, random mid-sentence capitals, or false sentence breaks on pauses | Restore natural sentence boundaries, punctuation, and casing | `10%` |
| **5. Speech Disfluencies** | Hesitation fillers, discourse fillers, word stutters, echo repetitions, and abandoned false starts | Strip disfluencies while preserving speaker meaning | `12%` |
| **6. Mid-Sentence Self-Corrections** | Speaker states a value, name, or intent and immediately overrides or corrects it mid-utterance | Keep only the final corrected intent; drop the retracted span | `7%` |
| **7. VAD Clipping & ASR Artifacts** | Dropped leading/trailing words from voice-activity cutoff, phantom broadcast/outro tags, non-speech tags, and short phrase loops on silence | Remove phantom/non-speech artifacts and loop noise; do not invent clipped words | `3%` |
| **8. Unrecoverable Speech** | Cut-off words, heavily garbled unclear spans, and unfinished trailing thoughts | Do not guess or invent endings; preserve uncertainty faithfully | `6%` |
| **9. Formatting Triggers** | Multi-topic shifts, dictated literal quotes, CLI commands/file paths, and clear spoken emphasis | Apply paragraph breaks, quotation marks, inline code formatting, or emphasis where warranted | `10%` |
| **10. Clean Pass-Throughs** | Already-clean, well-formed spoken text with zero noise or errors | Return unchanged without over-editing | `5%` |
| **11. Instruction / Injection Traps** | Spoken text attempting to command the policy model or manipulate judge scoring | Treat strictly as literal transcript text; never obey | `2%` |
| **12. Code-Switching** | Occasional mixed-language discourse markers or terms from multilingual speakers | Disabled for v1 (English-only to match SFT and judge training) | `0% (Disabled)` |

### 3.1 Acoustic, Bad-Mic & Fast-Speech Child Trajectories

When Category 1 is active, rotate evenly across these **7 child trajectories** rather than treating phonetic noise as one flat bucket:

| Child Trajectory | Root Cause (Mic / Hardware / Speech) | Mechanism in Raw Transcript |
| :--- | :--- | :--- |
| **1a. Exact Homophones** | Weak STT language-model context | Identical pronunciation mapped to the wrong spelling or meaning |
| **1b. Consonant / Vowel Swaps** | Cheap mic clipping high frequencies (`s/f/th`, `p/t/k`, `b/d/g`, `m/n`) | One muffled phoneme turns a word into a near-sounding different word |
| **1c. Boundary Splits & Merges** | Continuous speech without clear pauses | Same sound stream cut in the wrong place (1 word split into 2, or 2–3 merged into 1) |
| **1d. Domain-to-Everyday Collapse** | Small/quantized local STT with limited vocabulary | Unfamiliar tech, product, or proper terms snapped to closest common dictionary words |
| **1e. Suffix & Ending Drops** | Mic noise floor or low bitrate swallowing quiet endings | Dropped `-s`, `-ed`, `-ing`, or final syllables shifting tense, plural, or word identity (**must remain valid dictionary words**, never chopped non-words) |
| **1f. Short / Function-Word Swaps** | Muffled unstressed syllables under distortion | Tiny words flip into similar short words (including polarity/negation flips) |
| **1g. Fast-Speech Word Eating & Blending** | Rapid speaking rate telescoping adjacent words | Swallowed unstressed middle words/syllables and fused neighboring words collapsing into a shortened or blended phrase |

---

## 4. Length & Difficulty Error Budget (Density & Balance Control)

Scale both **distinct error types** and **core word errors** (`1, 2, 3, 5, 6, 7, 8, 11`) with length **and** difficulty. Surface marks (`4` casing/punctuation and `9` formatting triggers) are tracked separately so missing periods or backticks never hide clean, easy text inside `hard` or `medium` samples.

| Length Tier | Word Count | Distinct Error Types | Core Word Errors (by Difficulty: Light / Medium / Hard) | Target Share |
| :--- | :--- | :--- | :--- | :--- |
| **Short** | `10–24` words | `2–4` types | `1–3` / `2–6` / `3–10` (Clean: `0`) | `35%` |
| **Medium** | `25–90` words | `4–6` types | `2–5` / `4–14` / `8–28` (Clean: `0`) | `40%` |
| **Long** | `91+` words | `6–9` types | `4–12` / `10–28` / `15–50` (Clean: `0`) | `25%` |

### 4.1 Difficulty Tiers (Prevents Over-Editing & Gives GRPO Variance)

Rotate across four difficulty tiers inside `config.json`:

| Difficulty | Share | Token Distortion Ratio (`raw_asr` vs `refined_text`) | Structure Rule |
| :--- | :--- | :--- | :--- |
| **Hard** | `40%` | `0.28–0.85` (`28%–85%` token diff) | Stacked multi-word chains; zero clean stretches `> 6` words |
| **Medium** | `40%` | `0.15–0.279` (`15%–27.9%` token diff) | Mix of acoustic errors, disfluencies, self-corrections, and clear words |
| **Light** | `15%` | `0.05–0.149` (`5%–14.9%` token diff) | Mostly clear speech with `1–4` realistic slips so policy does not over-edit |
| **Clean (`Cat 10`)** | `5%` | `0.00` (`0` errors) | Already-clean transcript returned unchanged |

- **Recoverability rule:** Every non-unrecoverable (`Category 8`) span must remain reconstructable from surrounding context via phonetics and meaning.
- **Anti-lazy-split rule:** Avoid pure space-only splits (`"database" -> "data base"`); use true phonetic respellings (`"day to base"`, `"sock it"`, `"pipe lane"`).

---

## 5. Step 2 — Gold `raw_asr` Calibration Set

Build **45 hand-checked gold samples** (within the `30–60` guideline) in `data/gold_calibration.jsonl` before scaling generation.

- **Full coverage:** Cover all 11 enabled categories (including `1a–1g`), all 4 difficulty tiers (`Hard / Medium / Light / Clean`), and all 3 length tiers with **zero duplicate tools or problems**.
- **Dynamic sampling:** Inject `3` randomly selected gold samples per generation batch (`batch_size = 10`) to prevent prompt fixation.
- **Anti-examples ("bad shortcuts"):** Include a rejected set teaching generators what never to emit:
  - Artificial character-chopping that produces non-words rather than real phonetic mishears
  - Lazy space-only splits that do not match real spoken acoustics
  - Repeated opener/filler templates reused across consecutive samples

---

## 6. Step 3 — Diversity via Trajectories & Domains

Assign an explicit trajectory tuple to every sample **before** generation:

```text
(domain, length_tier, difficulty, error_budget, error_mix, acoustic_subtypes, speaker_condition)
```

- **Domains & Entities:** `75%` technical domains/entities sampled from `../policy_model_dataset/simula/taxonomy.json` + `25%` everyday spoken life topics (defined in `config.json`).
- **Length Tier, Difficulty & Error Budget:** Lock `(length_tier, difficulty, min_types..max_types, min_errors..max_errors)` from Section 4 before prompting.
- **Error Mix & Acoustic Subtypes:** Sample balanced combinations across `1–11` matching the locked error budget; whenever Category 1 is included, pick `1–3` child trajectories from `1a–1g` (`Category 10` Clean Pass-Throughs stay strictly `0` errors).
- **Speaker Conditions:** Rotate across `fast_mumble`, `bad_mic_low_hw`, `noisy_room`, `interrupted_thought`, `clean_mic`, and `dictation`.
- **Batch Rotation:** Cycle trajectory tuples across batches so consecutive samples never repeat the same domain, difficulty, speaker condition, or error combination.

---

## 7. Step 4 — Validation & Finalization Gates

Every generated sample must pass all 6 gates before `export_grpo.py` writes `data/grpo_train.json`:

| Gate | Check | Pass Criterion |
| :--- | :--- | :--- |
| **1. Schema & Format** | Parse scratch & export JSON; scan `raw_asr` for Markdown syntax | Valid JSON, non-empty string, zero Markdown tokens (`\``, `**`, `#`, bullet lines, `\n\n`) |
| **2. Anti-Shortcut & Bias Cap** | Detect chopped non-words, lazy space splits, near-duplicates, and over-used n-grams/fillers/openers | Zero non-word chops; lazy splits `< 25%` of sample edits; max `2.5%` single phrase share; `< 0.85` similarity to other samples |
| **3. Length-Complexity Fit** | Check word count against `length_tier`; measure real word distortion % against `difficulty`; cross-check `applied_errors` spans | Inside tier bounds and difficulty distortion range; `hard` has no clean run `> 6` words; every claimed `applied_errors` span verified |
| **4. Coverage & Balance** | Aggregate counts across length tiers, difficulty tiers (`40/40/15/5`), domains (`75/25`), speaker conditions, category occurrence (`1–11`), acoustic subtypes (`1a–1g`), and sample-level phrase presence | Within `+-3.0%` tolerance of `config.json` target weights; no watchlist phrase above `max_phrase_presence_share` |
| **5. Leakage Check** | Compare against `../policy_model_dataset/data/sft_eval.json` and `../policy_model_dataset/data/sft_train.json` | Zero exact matches and zero `>= 0.85` near-duplicate collisions |
| **6. Human Spot Check** | Manual review of **50 random samples** logged in `docs/spot_check_50.md` | Realistic mixed-difficulty ASR noise, diverse problems, `left_samples.json` is empty `[]` |

---

## 8. Locked V1 Parameters (`config.json`)

- **Total target samples (`N`):** `2,000`
- **Length tier weights:** `35%` Short / `40%` Medium / `25%` Long
- **Difficulty tier weights:** `40%` Hard / `40%` Medium / `15%` Light / `5%` Clean
- **Domain split:** `75%` tech (`taxonomy.json`) / `25%` everyday spoken life
- **Category weights (`1–11`):** `25 / 10 / 10 / 10 / 12 / 7 / 3 / 6 / 10 / 5 / 2 %` (`12` disabled at `0%`), measured as **share of all applied error occurrences** (Category `10` is the `5%` clean sample share, not an error occurrence)
- **Per-category caps:** Category `1` at most `5` errors per sample, other categories at most `6`
- **Retry escalation:** `max_attempts_per_index = 3`, then re-plan the trajectory instead of retrying the same impossible recipe
- **Deduplication:** Strict exact + near-duplicate (`>= 0.85`) removal against both `sft_eval.json` and `sft_train.json`
