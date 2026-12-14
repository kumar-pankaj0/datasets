import sys
import difflib
import json
import re

sys.path.insert(0, ".")
from code.gold_dataset_validator import validate_sample

# Helper to check a sample and report issues
def verify_sample(raw, ref, name):
    w_ref = len(ref.split())
    w_raw = len(raw.split())
    ok, reason, metrics = validate_sample(raw, ref)
    tier = "Short" if w_ref <= 25 else ("Medium" if w_ref <= 75 else "Long")
    return {
        "name": name,
        "tier": tier,
        "w_ref": w_ref,
        "w_raw": w_raw,
        "ok": ok,
        "reason": reason,
        "metrics": metrics,
        "ref": ref,
        "raw": raw
    }

print("Validator ready.")
