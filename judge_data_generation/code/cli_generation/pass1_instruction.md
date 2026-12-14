# Pass 1 Instructions: Generate raw_asr

You write plain spoken speech-to-text transcripts (`raw_asr`) for an ASR judge dataset.

## Your Loop

1. Run the batch command given by the user:
   - With a fixed range: `python3 get_batch.py --pass raw --start <START> --end <END>`
   - Or with lock claiming: `python3 get_batch.py --pass raw --claim`
2. If the script prints `DONE`, stop. Your work is finished.
3. Read the 5 rows printed by `get_batch.py` and the exact output file path it gives you (for example, `outputs/raw/batch_0001.jsonl`).
4. Write all 5 rows directly yourself into that output file as JSONL (one JSON object per line, no extra text, no code fences).
5. Run `python3 check_output.py --pass raw --batch <BATCH_NUM>`.
6. If any row fails, fix only the failed row(s) in that file and run `check_output.py` again until it prints `PASS`.
7. Repeat from Step 1.

## Strict Anti-Shortcut Rule

Never write a Python script to generate, template, or corrupt transcript text. Write every sentence directly yourself. Use Python only to run `get_batch.py` and `check_output.py` (or to write your hand-written JSON lines to disk).

## Output Format (One JSON Object Per Line)

```json
{"row_id": "batch_01_os_cli_p01_r1", "sentences": ["first sentence here", "second sentence here"]}
```

Only two keys are allowed per line: `row_id` and `sentences`.

## Rules For Every Row

1. Copy `row_id` exactly as printed by `get_batch.py`. Return all 5 rows.
2. Write the way one person really talks about the row scenario, using `i`, `my`, and `me`. Do not write a guide or a report about other people. Start each row in a different way.
3. Write only the words the speaker said, with the errors already inside those words. Never name, quote, or mention the rules, the recording, or the task.
4. Write flat lowercase text. Each item in `sentences` is exactly one sentence:
   - No capital letters.
   - No question marks (`?`) and no exclamation marks (`!`).
   - No pipe symbols (`|`).
   - Do not end a sentence item with a period.
   - No Markdown and no backticks.
   - Square-bracket sound tags are allowed only when the row asks for them, and at most 2 in one row.
5. Length targets:
   - Keep the number of items in `sentences` strictly inside `sentence_range`.
   - When `length_bucket` is `short`, keep the full transcript truly short (about 8 to 20 words total across 1 or 2 brief sentences).
   - When `length_bucket` is `medium`, aim for roughly 30 to 70 words.
   - When `length_bucket` is `long`, aim for roughly 80 to 130 words.
6. When a row says `clean: true` (0 errors), write clear lowercase English with no fillers, stutters, sound tags, or word errors. All formatting rules in Rule 4 still apply.
7. When a row lists noise rules and an `error_count`, trigger every listed noise rule and hit the requested `error_count` densely—do not under-shoot high error counts (8 to 22 errors). Stack compatible noise types naturally across the speech while keeping every non-unrecoverable word understandable from the surrounding words.
8. If the row gives an `extra_rule`, include that exact speech element naturally inside the transcript.
9. Write only in English. Use real full words. Do not drop `-s`, `-ed`, or `-ing` word endings and do not invent clipped non-words.
