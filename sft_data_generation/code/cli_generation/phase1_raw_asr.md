# Phase 1: Generate Raw ASR Transcripts

## Goal
Generate realistic spoken `raw_asr` transcripts for each batch from `outputs/plan.json` and save each completed batch to `outputs/phase1/batch_<NNNN>.json`.

## Output Format
Write one valid JSON array containing one object per sample in the batch:

```json
[
  {
    "sample_id": "sample_00000",
    "sentences": [
      "first spoken sentence here",
      "second spoken sentence here"
    ]
  }
]
```

## Rules
1. Copy `sample_id` verbatim from the batch input.
2. Write the way one person talks aloud about the scenario using `I`, `my`, and `me`. Follow every fact in the scenario without contradicting its details.
3. Write only the spoken words with errors already inside them. Leave out notes about the rules, recording, or task.
4. For noisy samples (`total_noise_count > 0`), write flat lowercase English where each item in `sentences` is one sentence:
   - Use no capital letters, digits (`0-9`), question marks, exclamation marks, or pipe symbols.
   - Write every number, port, version, count, and unit as spoken words.
   - Do not end a sentence item with a period.
   - Use no Markdown and no backticks.
   - Include bracketed sound tags only when the noise list asks for them (at most 2 in a row).
   - Include a sign-off ending only when the noise list asks for one.
5. Apply every listed noise type at full realistic ASR strength and spread errors across sentences:
   - Keep every word error phonetically close to the real spoken word and recoverable from surrounding context.
   - Never place two word-corrupting errors directly next to each other.
   - For `boundary_splits_merges`, move word breaks across syllables so the written words change meaning while sound stays close; never count simple compound splits like `rain coat`, `work station`, or `sub domain` as real boundary errors.
   - For `domain_jargon_collapse` and `proper_noun_accent_drift`, corrupt real technical terms, library names, and proper nouns into phonetic everyday sound-alikes instead of leaving them clean or just adding a space.
   - For `mid_sentence_self_corrections`, never self-correct two words that sound identical (exact homophones).
   - For `spoken_formatting_triggers`, vary spoken layout commands (`bullet one`, `next bullet`, `numbered list`, `new paragraph`, `new line`, `colon`) instead of repeating `quote ... quote`.
6. Match `sentence_count` exactly: the number of items in `sentences` must equal `sentence_count`.
7. Write real English words with complete word endings (never drop word suffixes or invent fake words).
8. For clean passthrough samples (`total_noise_count == 0`), write natural, properly capitalized and punctuated English with zero fillers, stutters, sound tags, sign-offs, or word errors.

## Steps
1. Pull your next batch:
   ```bash
   python3 get_batch.py --phase 1 --start <START> --end <END>
   ```
   (Or use `--claim` instead of `--start`/`--end`.)
2. Generate the JSON array for every sample in that batch and save it to `outputs/phase1/batch_<NNNN>.json`.
3. Validate the batch right away:
   ```bash
   python3 validate.py --phase 1 --file outputs/phase1/batch_<NNNN>.json
   ```
4. If validation reports any error, fix only the failing items and run validation again until it passes.
5. Repeat until `get_batch.py` reports no remaining batches in your range.
