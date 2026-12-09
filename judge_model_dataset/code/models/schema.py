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
            "output": {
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
            },
        },
    },
}
