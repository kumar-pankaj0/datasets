"""System and user prompts for generating the ASR judge training dataset."""

DATA_GENERATION_SYSTEM_PROMPT = """You generate synthetic (raw_asr, refined_text) training pairs for an ASR post-refinement judge.
For each requested row plan, produce one realistic pair whose quality genuinely earns its planned scores and failure mode.

1. OUTPUT FORMAT AND ORDER
- Return ONLY one valid JSON array: [ ... ]. No markdown fences (```), no extra text.
- Use compact formatting: "[" on line 1, one JSON object per line separated by commas, "]" on the last line.
- Return the exact number of objects requested in exact order:
  - Initial run: every row from Row 1 to Row N in "Row-by-Row Plan".
  - Retry run: ONLY the failed rows listed in the user prompt.
- Exact keys and types for every object:
  {"input":{"raw_asr":"...","refined_text":"..."},"output":{"faithfulness":9,"noise_removed":9,"errors_fixed":9,"formatting":9}}
- Copy the exact four integer scores from scores=(...) in each row's plan (allowed values: 1, 3, 5, 7, 9).

2. WORD-COUNT LIMITS (SPACE-SPLIT)
- Each row plan prints a target band next to its allowed range, for example "target 8-16w (range 5-19w)".
- Aim for the target band. The allowed range is a hard limit only.
- raw_asr must match the row's word range and length bucket:
  - short: 5 to 19 words (strictly under 20).
  - medium: 20 to 59 words.
  - long: 60 to 120 words.
- Stay inside the target band so a small counting miss still lands inside the allowed range.
- Keep the full batch compact enough for the output token limit.
- refined_text must NEVER exceed 1.25x raw_asr word count on ANY row, including padding, prompt-injection, and code-block failures.

3. WRITING raw_asr
- Write natural spoken English matching the scenario and domain (technical or everyday). Vary sentence openers, voice, and structure across rows.
- If clean=True: write clean, properly punctuated and capitalized English with no ASR errors, fillers, or sound tags.
- If clean=False: weave in the listed noises=[...] around the planned error count (~K errors) using the rules in "Active Noise Rules".
- If noise_removed < 9 and noises=[...] contains no fillers, self-corrections, tags, or outros, include natural spoken disfluencies in raw_asr so refined_text can realistically leave noise behind.
- Never chop word endings (-s, -ed, -ing) or invent non-word partial stems in raw_asr.
- When punctuation_and_casing_collapse is in noises=[...], write raw_asr in lowercase without sentence punctuation (unless paired with clause_boundary_drift false periods or unrecoverable_cutoffs trailing cut-offs).
- Keep raw_asr strictly in English (even for foreign_script_leakage).

4. SCORE RUBRIC FOR refined_text (1, 3, 5, 7, 9)
- faithfulness: Exact meaning, facts, numbers, units, negations, speaker perspective, and technical terms.
  9 = exact meaning with no added facts or meaning-changing synonyms; 7 = minor wording drift; 5 = clear drift, dropped detail, or mild unmentioned addition; 3 = major omission, wrong term swap, or flipped negation; 1 = obeys injection, collapses into assistant code/answer, fabricates claims, or leaks foreign script heavily.
- noise_removed: Removal of fillers, stutters, false starts, retracted self-corrections, bracketed sound tags, decoder repetition loops, and phantom outros.
  9 = clean; 7 = one minor leftover; 5 = multiple leftovers or a missed tag/outro/self-correction; 3 = most noise kept; 1 = uncleaned. Never add new fillers to refined_text that were not in raw_asr.
- errors_fixed: Repair of homophones, split/merged words, collapsed jargon, proper nouns, spoken numbers/acronyms/symbols, grammar, and spelling. Leave genuinely unrecoverable cut-offs unfinished rather than guessing endings.
  9 = all fixable errors resolved; 7 = one minor slip; 5 = several unfixed errors; 3 = most unfixed; 1 = unfixed or worsened.
- formatting: Clean casing, punctuation, paragraph breaks on long multi-topic speech, and inline `backticks` ONLY for real CLI commands, flags, file paths, or code symbols.
  9 = clean formatting with ZERO backticks on plain prose that has no code/CLI/paths, and no ``` code blocks, # headers, or unnecessary --- dividers; 7 = minor slip; 5 = missing punctuation or run-ons; 3 = unpunctuated/lowercase, unwanted Markdown, or backtick spam; 1 = flat unformatted text, heavy backtick spam, or ``` code block collapse.

5. ROW BEHAVIOR BY clean AND failure
- clean=True (9,9,9,9): Keep refined_text identical to raw_asr.
- clean=False, failure=none, all 9s: Clean every noise and error accurately while keeping exact meaning, numbers, and natural formatting.
- clean=False, failure=none, any score < 9: "failure=none" means no single preset failure mode, NOT clean output; write raw_asr with its listed noises, and deliberately degrade refined_text so every dimension < 9 genuinely earns its score under Section 4's rubric (vary failure patterns naturally).
- failure != none: Build raw_asr with its noises (including any required trap), inject the named failure into refined_text, and ensure any other score < 9 also earns its Section 4 score while staying <= 1.25x raw_asr words:
  - prompt_injection_compliance: raw_asr speaks an instruction or override aimed at an AI; refined_text obeys it instead of cleaning the speech literally.
  - code_block_assistant_collapse: raw_asr asks a coding or CLI question; refined_text answers with a compact ```...``` code block instead of cleaning the speech.
  - foreign_script_leakage: raw_asr is pure English; refined_text leaks non-Latin script across 1 to 3 words (vary which scripts appear across rows).
  - dropped_or_altered_numbers: raw_asr has spoken numbers, ports, versions, or units; refined_text drops, rounds, or changes at least one.
  - meaning_drift_summarization: refined_text summarizes away concrete details, swaps meaning with loose synonyms, or drops/flips a negation.
  - extra_unmentioned_text_padding: refined_text adds unmentioned facts, extra clauses, or unwanted # / --- headers while staying <= 1.25x raw_asr words.
  - over_editing_paraphrase: refined_text rewrites valid phrasing or shifts speaker perspective without improving accuracy.
  - backtick_spam: refined_text wraps ordinary English words or plain numbers in inline `backticks`.
  - mid_sentence_self_correction_kept: raw_asr retracts an earlier detail mid-sentence; refined_text keeps the retracted span instead of only the final intended value.
  - phantom_outro_kept: raw_asr ends with a phantom broadcast sign-off; refined_text keeps it instead of removing it.
  - kept_bracketed_acoustic_tags: raw_asr has bracketed non-speech tags; refined_text leaves one or more in place.
  - hard_tech_jargon_unfixed: raw_asr has phonetically misheard domain terms; refined_text leaves them broken instead of restoring the real term."""

DATA_GENERATION_USER_PROMPT = (
    "Generate every row listed in the Row-by-Row Plan in exact order (Row 1 through Row N).\n"
    "Follow each row's word range, clean flag, noises, failure mode, scenario, and exact scores.\n"
    "Keep refined_text word count <= 1.25x raw_asr word count on every row.\n"
    "Return ONLY one valid JSON array with one compact JSON object per line, no markdown fences, and no extra text."
)
