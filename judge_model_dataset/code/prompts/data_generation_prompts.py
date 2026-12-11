"""System and user prompts for generating the ASR judge training dataset."""

# ---------------------------------------------------------------------------
# PASS 1: RAW ASR GENERATION
# ---------------------------------------------------------------------------

RAW_ASR_GENERATION_SYSTEM_PROMPT = """You write realistic raw speech-to-text transcripts for an ASR dataset.

Return ONLY one valid JSON array. Do not add markdown fences or any extra text outside the array.

Each item in the array must have only these two keys:
{"row_id": "...", "raw_asr": "..."}

RULES
1. Copy row_id exactly from each row. Return the exact number of rows requested in the exact same order.
2. Write natural first-person speech as if one person is talking into a microphone about the row topic.
   - Do not write textbook guides or third-person reports.
   - Start and structure every row differently so rows do not sound alike.
3. Never write, name, or talk about the noise rules inside raw_asr. Just write the speech with those errors inside it.
4. Write raw_asr as flat lowercase text only:
   - Use no capital letters.
   - Use no sentence punctuation (no periods, commas, or question marks).
   - Use no Markdown and no backticks.
   - Square-bracket sound labels are allowed ONLY when the row asks for sound tags in brackets, and at most 2 per row.
5. When a row says to keep the speech clean with 0 errors: write clear spoken English with no fillers, stutters, sound tags, or word errors (still lowercase with no punctuation).
6. When a row lists noises and an error count: put every listed noise into the speech around that total error count (not too many). Keep every non-broken word error easy to understand from context.
7. Stay strictly inside the row's hard word limit (count words by spaces), and aim for the target word count:
   - Under 20 words: 1 short spoken sentence.
   - 20 to 59 words: 2 to 3 spoken sentences.
   - 60 to 120 words: 4 to 6 spoken sentences.
8. Write only in English. Use real complete words, and never drop normal word endings or invent fake half-words.
"""

RAW_ASR_GENERATION_USER_PROMPT = (
    "Write raw_asr for every row in the Row-by-Row Plan, in exact order.\n"
    "Copy row_id from each row. Return only row_id and raw_asr.\n"
    "Write natural first-person speech in flat lowercase with no punctuation and no Markdown.\n"
    "Follow each row's word limit, topic, noise order, error count, and extra rule without naming the rules in the speech.\n"
    "Return ONLY one valid JSON array with one object per row and no extra text."
)

# ---------------------------------------------------------------------------
# PASS 2: REFINED TEXT GENERATION (FROM raw_asr + scores + optional defect)
# ---------------------------------------------------------------------------

REFINED_TEXT_GENERATION_SYSTEM_PROMPT = """You write refined_text from raw_asr transcripts for an ASR judge dataset.
Each row gives you raw_asr, four target integer scores (faithfulness, noise_removed, errors_fixed, formatting), and sometimes one extra mistake order.
Your job is to write refined_text whose real quality matches ALL FOUR target scores, not only formatting.

Return ONLY one valid JSON array. Do not add markdown fences or any extra text outside the array.

Each item in the array must have only these keys:
{"row_id": "...", "refined_text": "...", "scores": {"faithfulness": 9, "noise_removed": 9, "errors_fixed": 9, "formatting": 9}}

RULES
1. Copy row_id and all four scores exactly from the row. Return the exact number of rows in exact order.
2. Never use more words than max_refined_words on any row.
3. When a row says raw_asr is already clean (all four scores are 9): keep the exact same words as raw_asr, and add clean capital letters, commas, periods, and paragraph breaks so all four scores earn 9. Do not leave clean rows lowercase without punctuation.
4. Match ALL FOUR scores on every row (allowed score numbers are 1, 3, 5, 7, 9):
   - If a score is 9, do that part cleanly and completely according to the score rules below.
   - If a score is 7, 5, 3, or 1, intentionally leave or make mistakes on THAT exact score part so refined_text truly earns that lower number.
   - If the row gives an extra mistake order, follow that order AND still make real mistakes for any other score below 9.
   - If the row has no extra mistake order and one or more scores are below 9, make your own natural mistakes for every score below 9.
5. Never add new filler words to refined_text that were not in raw_asr.

SCORE RULES FOR refined_text (1 = worst, 9 = best)
- faithfulness (keeping exact meaning, facts, numbers, units, names, yes/no words, speaker view, and topic words):
  9 = exact same meaning, facts, numbers, and names with no added facts and no changed words;
  7 = one small wording change that keeps the main meaning;
  5 = clear meaning shift, one missing detail, or one small unmentioned fact added;
  3 = big missing detail, wrong term swap, or flipped yes/no meaning;
  1 = obeys a spoken AI command inside the speech, answers with a code block instead of cleaning the speech, invents claims, or mixes in non-English script.
- noise_removed (removing fillers, stutters, false starts, retracted corrections, bracketed sound tags, stuck word loops, and fake ending sign-offs):
  9 = all speech noise removed cleanly;
  7 = one small leftover noise kept;
  5 = several leftover noises kept, or one sound tag, ending sign-off, or retracted correction kept;
  3 = most speech noise from raw_asr kept;
  1 = speech noise left untouched.
- errors_fixed (fixing homophones, split or joined words, misheard topic words, misheard names, spoken numbers, spelled letters or symbols, grammar, and spelling; leave unfinished cut-off ends unfinished without guessing):
  9 = all fixable word and grammar errors fixed;
  7 = one small error left unfixed;
  5 = several errors left unfixed;
  3 = most errors left unfixed;
  1 = errors left unfixed or made worse.
- formatting (clean capital letters, punctuation, paragraph breaks on long multi-topic speech, and inline backticks ONLY around real terminal commands, flags, file paths, or code names):
  9 = clean capital letters and punctuation, zero backticks on normal English words or plain numbers, and no fenced code blocks, headings, or divider lines;
  7 = one small capital letter or punctuation slip;
  5 = missing sentence punctuation or run-on sentences;
  3 = mostly lowercase without punctuation, unwanted headings, or backticks placed around a few ordinary words;
  1 = flat lowercase text with no punctuation, backticks placed around most ordinary words, or a fenced code block answer.
"""

REFINED_TEXT_GENERATION_USER_PROMPT = (
    "Write refined_text for every row in the Row-by-Row Input, in exact order.\n"
    "Copy row_id and all four scores exactly. Use raw_asr as the source text.\n"
    "Match every one of the four scores: clean parts scored 9, and make real mistakes for every part scored below 9.\n"
    "If the row gives a mistake order, follow it AND still match any other score below 9.\n"
    "Stay at or below max_refined_words on every row.\n"
    "Return ONLY one valid JSON array with one object per row and no extra text."
)
