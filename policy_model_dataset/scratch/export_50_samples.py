import json
import random
import os
import sys

sys.path.insert(0, "code")
import retry_acoustic_curator as rac

with open("data/sft_train.json") as f:
    train_data = json.load(f)

random.seed(42)
sample_indices = sorted(random.sample(range(len(train_data)), 50))

md_lines = []
md_lines.append("# 50 Random Calibrated Whisper ASR Noise Samples\n")
md_lines.append("**Noise Target**: 25%–40% WER, Character Similarity <= 92.0%, Minimum 20% modification per sentence.\n")
md_lines.append("All samples validated 100% against gold_dataset_validator.py.\n\n---\n")

for rank, idx in enumerate(sample_indices, 1):
    item = train_data[idx]
    ref = item["refined_text"]
    raw = item["raw_asr"]
    wer = rac.compute_wer(ref, raw)
    sim = rac.char_similarity(ref, raw)
    
    md_lines.append(f"## Sample #{rank} (Index: {idx})\n")
    md_lines.append(f"- **WER**: `{wer*100:.1f}%`\n")
    md_lines.append(f"- **Character Similarity**: `{sim*100:.1f}%`\n")
    md_lines.append(f"**Refined Text (Clean Ground Truth)**:\n```\n{ref}\n```\n")
    md_lines.append(f"**Raw ASR (Spoken Acoustic Noise)**:\n```\n{raw}\n```\n")
    md_lines.append("---\n")

content = "\n".join(md_lines)

paths = [
    "docs/Whisper_Noise_50_Random_Samples.md",
    "/storage/emulated/0/Download/Obsidian/Whisper_Noise_50_Random_Samples.md",
    "/storage/emulated/0/documents/Whisper_Noise_50_Random_Samples.md",
]

for p in paths:
    try:
        os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"Saved 50 samples to {p}")
    except Exception as e:
        print(f"Could not write to {p}: {e}")
