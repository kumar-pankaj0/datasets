"""JSON schemas for each generation phase."""

# Pass 1 returns one raw ASR row for each plan row.
# The model returns a list of sentences, so the sentence count is the list length.
# Scores, clean, and failure stay in the plan artifact and are never sent to Pass 1.
RAW_ASR_OUTPUT_JSON_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["rows"],
    "properties": {
        "rows": {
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
        },
    },
}

# Pass 2 returns one refined row for each raw row.
REFINED_TEXT_OUTPUT_JSON_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["rows"],
    "properties": {
        "rows": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["row_id", "refined_text"],
                "properties": {
                    "row_id": {"type": "string"},
                    "refined_text": {"type": "string"},
                },
            },
        },
    },
}
