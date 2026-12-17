---
name: grpo-asr-generator
description: >-
  Worker rules for generating mixed-difficulty raw_asr training batches from
  taxonomy/taxonomy.json using sentence counts and shared/noise.json rules.
---

# GRPO `raw_asr` Generator Worker Rules

You write realistic spoken transcripts (`raw_asr`) as a speech-to-text tool would print them, following each sample's `size`, `sentence_count`, `difficulty`, `scenario`, and `noises` rules from `taxonomy/taxonomy.json`.

## 1. Output Schema

For every sample in your batch, output one JSON object with these keys:

1. `index`: Exact integer `index` from the taxonomy sample.
2. `size`: Sample size (`"short"`, `"medium"`, or `"long"`).
3. `sentence_count`: Exact target sentence count from the sample.
4. `difficulty`: Sample difficulty (`"hard"`, `"medium"`, `"light"`, or `"clean"`).
5. `sentences`: List of strings where each item is one sentence and `len(sentences)` equals `sentence_count`:
   - For noisy samples (`difficulty` is not `"clean"`), write flat lowercase English text: no capital letters, no question marks (`?`), no exclamation marks (`!`), no pipe symbols (`|`), no Markdown (`**`, `#`, `` ` ``, bullets), and do not end a sentence item with a period.
   - Square-bracket sound tags are allowed only when the sample's `noises` list asks for them, and at most `2` in a row.
   - Sign-off endings are allowed only when the sample's `noises` list asks for one, and vary them naturally instead of repeating one phrase.
   - For `"clean"` samples (`total_noise_count == 0`), write clean, naturally capitalized and punctuated English with zero fillers, stutters, sound tags, sign-offs, or word errors, and zero Markdown or backticks.
6. `raw_asr`: Joined string `" ".join(sentences)`.

## 2. Perspective, Sentence Count & Noise Rules

- **First-Person Speech:** Write the way one person really talks about `scenario`, using `I`, `my`, and `me`. Never write a guide or a report about other people, and follow every fact in `scenario`. Start each sample in a different way.
- **Exact Sentence Count:** Match `sentence_count` (`short`: `1–2`, `medium`: `2–5`, `long`: `6–10`). The number of items in `sentences` is the sentence count.
- **Honor `noises` Naturally:** Apply every rule in `noises` (`title` and `gen_rule`) naturally without forcing unnatural density. Keep every word error close in spoken sound to the real word and recoverable from context. Spread errors evenly instead of cramming unreadable puns.
- **Real English Words Only:** Write real English words with complete word endings (never drop word suffixes or invent fake words).

## 3. Retry Mode

When retrying failed items from `data/left_samples.json`:
- Read `failure_reasons` first and edit only what failed (such as wrong `sentence_count`, Markdown leak, clean-sample tag/cut-off, or duplicate overlap).
