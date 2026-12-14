import sys
sys.path.insert(0, "code")
import gold_dataset_validator as gdv
import json

with open("data/sft_eval.json") as f:
    eval_data = json.load(f)

ref_69 = eval_data[69]["refined_text"]
cand_69 = "Build HLSL compute shader employing dxc.exe dash t cs_6_6 -E CSMain compute.hlsl."
print("69:", gdv.validate_sample(cand_69, ref_69))

ref_79 = eval_data[79]["refined_text"]
cand_79 = "Avert shadow map clipping through enabling depth clamping via glEnable(GL_DEPTH_CLAMP)."
print("79:", gdv.validate_sample(cand_79, ref_79))

ref_57 = eval_data[57]["refined_text"]
cand_57 = "Fire base cloud logger is unable to resolve native iOS crash reports lacking proper dSYM debug symbol bundles. Add an Xcode after build step stage invoking /path/towards/FirebaseCrashlytics/run to publish debug symbols automatically throughout production packaging. In other cases, push missing debug bundles by hand employing upload-symbols -gsp GoogleService-Info.plist -p ios <path-to-dsym> when shipping binaries through external C I release pipelines."
print("57:", gdv.validate_sample(cand_57, ref_57))

ref_356 = eval_data[356]["refined_text"]
cand_356 = """Tally single-cell RNA sequencing micro drops and produce cellular barcode tally matrices using Alevin. 1. Index the reference transcriptome FASTA with Salmon through salmon index -t gentrome.fa.gz -d decoys.txt -i salmon_index -k 31. 2. Perform micro drop cellular barcode de-grouping and transcript quantification employing salmon alevin -l ISR dash single barcodes dot f q dash two reads dot f q dash dash chromium dash eye salmon_index dash o alevin_output dash dash tgMap txp2gene dot t s v. 3. Load the resulting binary tally matrix into Seurat or Scanpy to filter empty micro drops and carry out downstream cell clustering analysis."""
print("356:", gdv.validate_sample(cand_356, ref_356))
