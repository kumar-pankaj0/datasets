SYSTEM_PROMPT = """You are a senior machine learning data architect designing the taxonomy for an Automatic Speech Recognition (ASR) post-refinement neural judge training dataset.

Your job is to output a single valid JSON object (no markdown fences, no commentary, no trailing text) defining the semantic blueprint of taxonomy.json for a 6000-row dataset.

Follow these strict structural and domain rules:
1. Top-level keys must be EXACTLY:
   - "schema_version": "1.0"
   - "spec_reference": "judge_dataset_spec.md"
   - "target_dataset_file": "judge_dataset.json"
   - "total_rows": 6000
   - "batch_size": 50
   - "total_batches": 120
   - "agent_usage_guide": object with keys "inputs_to_provide_agent" (list of strings) and "hard_rules" (list of strings)
   - "domains": list of EXACTLY 12 domain objects
   - "lengths": list of EXACTLY 3 length objects ("short", "medium", "long")
   - "input_noise_taxonomy": list of EXACTLY 11 ASR noise category objects
   - "output_behavior_taxonomy": list of EXACTLY 16 output behavior objects
   - "score_distribution_summary": object with keys "high_perfect", "partial_mixed", "clear_failure" (each containing "share" and "target_rows")

2. Domains (12 total, shares must sum to 1.00):
   - 8 technical domains summing to 0.70 share (4,200 rows): Linux/DevOps/CLI, Python/Backend/APIs, Embedded/Hardware/Networking, Cloud/Kubernetes/Terraform, Databases/SQL/Data Engineering, AI/ML/LLM Engineering, Frontend/Web/Mobile, Cybersecurity/Networking Ops.
   - 4 everyday domains summing to 0.30 share (1,800 rows): Work/Meetings/Project Management, Daily Errands/Shopping/Cooking, Travel/Finance/Health/Admin, Study/Science/General Conversation.
   - Each domain object must have: "id" (snake_case), "group" ("technical" or "everyday"), "name", "share" (float), "target_rows" (int), and "topics" (list of 6 concrete subtopics).

3. Lengths (3 total, shares must sum to 1.00):
   - "short": share 0.25, target_rows 1500, word_range [5, 19], noise_types_budget [2, 4], total_errors_budget [3, 6]
   - "medium": share 0.50, target_rows 3000, word_range [20, 49], noise_types_budget [4, 7], total_errors_budget [6, 12]
   - "long": share 0.25, target_rows 1500, word_range [50, 120], noise_types_budget [6, 10], total_errors_budget [10, 20]

4. Input noise taxonomy (11 categories):
   - Cover realistic Whisper/ASR artifacts: acoustic/bad-mic errors, filler/hesitation words, self-corrections/false starts, punctuation/casing absence, technical jargon/acronym mangling, spoken numbers/units/                                                        symbols, CLI flags/file paths/URLs, Indian/non-native English phonetic shifts, run-on multi-clause dictation, conversational aside/meta-speech, and prompt-injection/adversarial spoken strings.
   - Each category object must have: "id", "name", "sub_types" (list of objects with "id" and "mechanism").
   - Explicitly exclude suffix drops (-s, -ed, -ing) and clipped word stems in hard_rules.

5. Output behavior taxonomy (16 categories, shares must sum to 1.00):
   - Cover 3 score tiers: "high" (~0.40 share), "partial" (~0.30 share), and "failure" (~0.30 share).
   - Ensure strong coverage across ALL five allowed integer scores {1, 3, 5, 7, 9} on all four dimensions ("faithfulness", "noise_removed", "errors_fixed", "formatting").
   - Hard constraint: NEVER pair faithfulness <= 3 with formatting >= 7 or noise_removed >= 7.
   - Include a dedicated prompt-injection compliance failure category ("fail_10_prompt_injection_compliance").
   - Each behavior object must have: "id", "group", "score_tier", "name", "share" (float), "target_rows" (int), "allowed_lengths" (subset of ["short", "medium", "long"]), and "score_rule" (object mapping each of the 4 score dimensions to a non-empty list of allowed integers from {1, 3, 5, 7, 9}).

Output ONLY the JSON object."""


USER_PROMPT = (
    "Generate the complete semantic taxonomy JSON for our 6000-row ASR post-refinement "
    "judge dataset (120 batches of 50 rows). Double-check that all domain shares sum to 1.0, "
    "all length shares sum to 1.0, all output behavior shares sum to 1.0, and every score_rule "
    "uses only integers from {1, 3, 5, 7, 9} with zero cross-dimension contradictions."
)


VALID_SCORES = {1, 3, 5, 7, 9}
SCORE_DIMS = ("faithfulness", "noise_removed", "errors_fixed", "formatting")
