import os
import sys
from pathlib import Path

# Add code directory to python path
sys.path.insert(0, str(Path(__file__).resolve().parent / "code"))

from cleaner import clean_sample, sanitize_jsonl, sanitize_json

def main():
    # 1. Step-by-step debugger target: clean_sample
    raw_text = "cube ctl drain node one"
    ref_text = "`kubectl drain node1` to safely evict active workloads and block incoming scheduling requests."

    # Press 's' (step) in the debugger on the line below to step into clean_sample
    res, status = clean_sample(raw_text, ref_text)
    print(f"clean_sample result: {res}, status: {status}")

    # 2. Step-by-step debugger target: sanitize_jsonl
    temp_in = "temp_debug_input.jsonl"
    temp_out = "temp_debug_output.jsonl"

    with open(temp_in, "w", encoding="utf-8") as f:
        f.write('{"raw_asr": "cube ctl get pods dash n default", "refined_text": "Run `kubectl get pods -n default`."}\n')
        f.write('{"raw_asr": "cube ctl drain node one", "refined_text": "`kubectl drain node1` to safely evict active workloads."}\n')

    # Press 's' (step) in the debugger on the line below to step into sanitize_jsonl
    stats = sanitize_jsonl(temp_in, temp_out)
    print(f"sanitize_jsonl stats: {stats}")

    # Cleanup temporary debug files
    for path in (temp_in, temp_out):
        if os.path.exists(path):
            os.remove(path)

if __name__ == "__main__":
    main()
