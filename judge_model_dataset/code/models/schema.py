"""JSON schemas for each generation phase."""

SCORE_JSON_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "faithfulness",
        "noise_removed",
        "errors_fixed",
        "formatting",
    ],
    "properties": {
        "faithfulness": {"type": "integer", "enum": [1, 3, 5, 7, 9]},
        "noise_removed": {"type": "integer", "enum": [1, 3, 5, 7, 9]},
        "errors_fixed": {"type": "integer", "enum": [1, 3, 5, 7, 9]},
        "formatting": {"type": "integer", "enum": [1, 3, 5, 7, 9]},
    },
}

# Pass 1 returns one raw ASR row for each plan row.
# The model returns a list of sentences, so the sentence count is the list length.
# Scores, clean, and failure stay in the plan artifact and are never sent to Pass 1.
RAW_ASR_OUTPUT_JSON_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["row_id", "sentences"],
        "properties": {
            "row_id": {"type": "string"},
            "sentences": {
                "type": "array",
                "items": {"type": "string"},
            },
        },
    },
}

# Pass 2 returns one refined row for each raw row.
REFINED_TEXT_OUTPUT_JSON_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["row_id", "refined_text", "scores"],
        "properties": {
            "row_id": {"type": "string"},
            "refined_text": {"type": "string"},
            "scores": SCORE_JSON_SCHEMA,
        },
    },
}

# Kept for the old one-pass prompt. The two-pass pipeline uses the schemas above.
PROMPT_OUTPUT_JSON_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["input", "output"],
        "properties": {
            "input": {
                "type": "object",
                "additionalProperties": False,
                "required": ["raw_asr", "refined_text"],
                "properties": {
                    "raw_asr": {"type": "string"},
                    "refined_text": {"type": "string"},
                },
            },
            "output": SCORE_JSON_SCHEMA,
        },
    },
}
