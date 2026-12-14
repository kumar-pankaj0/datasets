import json
import re
import math
import difflib
import sys
from collections import Counter

sys.path.insert(0, "code")
import retry_acoustic_curator as rac

# Build full word map combining existing tables with verified synonyms
FULL_WORD_MAP = dict(rac.WORD_MAP_1TO1)
for src, dst in rac.RAW_DISSIMILARITY_POOL:
    if len(src.split()) == 1 and len(dst.split()) == 1:
        FULL_WORD_MAP[src.lower()] = dst.lower()

EXTRA_SYNONYMS = {
    "introducing": "deploying", "introduce": "deploy", "filebeat": "forwarder",
    "vector": "router", "somaxconn": "quota", "tcp": "network",
    "exhibits": "demonstrates", "exhibit": "demonstrate",
    "quadratic": "exponential", "complexity": "difficulty",
    "comparing": "matching", "compare": "match",
    "invoice": "bill", "invoices": "bills", "settlements": "payments",
    "settlement": "payment", "reconciler": "resolver", "duration": "timeframe",
    "escalates": "surges", "escalate": "surge", "starvation": "depletion",
    "standardizes": "formalizes", "standardize": "formalize",
    "redirection": "rerouting", "bypassing": "skipping",
    "traversals": "scans", "traversal": "scan", "pointer": "cursor",
    "offset": "marker", "synchronization": "sync", "interrupt": "signal",
    "corrupts": "damages", "corrupt": "damage", "headers": "metadata",
    "interfaces": "connectors", "terminating": "closing",
    "unread": "unprocessed", "bodies": "payloads", "body": "payload",
    "exhausts": "depletes", "exhaust": "deplete", "lines": "queues",
    "regression": "defect", "suite": "bundle", "suites": "bundles",
    "interval": "period", "intervals": "periods",
    "messages": "records", "message": "record", "flush": "commit",
    "unpublished": "pending", "outbox": "queue", "rows": "entries",
    "row": "entry", "polling": "querying", "poll": "query",
    "syntax": "grammar", "tree": "hierarchy", "calling": "invoking",
    "optimization": "tuning", "optimize": "tune", "squad": "team",
    "provisioner": "allocator", "provisioning": "allocation",
    "stalls": "pauses", "stall": "pause", "launch": "startup",
    "drift": "skew", "recover": "restore", "invocations": "calls",
    "invocation": "call", "compensation": "calibration",
    "transceiver": "transmitter", "fixtures": "mockups", "fixture": "mockup",
    "subterranean": "underground", "secrets": "keys", "secret": "key",
    "handshake": "negotiation", "aborts": "cancels", "abort": "cancel",
    "active": "live", "sessions": "connections", "session": "connection",
    "tolerations": "allowances", "toleration": "allowance",
    "manifest": "declaration", "manifests": "declarations",
    "audit": "review", "audits": "reviews",
    "verification": "audit", "verifications": "audits",
    "instances": "hosts", "instance": "host",
    "deadlocks": "lockups", "deadlock": "lockup",
    "smoke": "sanity", "builds": "compiles", "build": "compile",
    "verifies": "confirms", "endpoint": "gateway", "endpoints": "gateways",
    "returns": "yields", "adapter": "bridge", "adapters": "bridges",
    "outbound": "outgoing", "inbound": "incoming",
    "simulated": "mock", "validating": "verifying",
    "degradation": "deterioration", "recovery": "restoration",
    "comprehensive": "complete", "author": "developer",
    "authors": "developers", "apprentice": "trainee",
    "walking": "stepping", "breaker": "cutoff", "breakers": "cutoffs",
    "demonstrating": "illustrating", "probes": "checks", "probe": "check",
    "sending": "dispatching", "requests": "calls", "payment": "billing",
    "payments": "billings", "gateways": "routers", "omitting": "skipping",
    "exponential": "geometric", "backoff": "delay", "jitter": "lag",
    "storms": "surges", "storm": "surge", "retries": "repeats",
    "retry": "repeat", "cores": "units", "graceful": "orderly",
    "inspected": "examined", "inspect": "examine",
    "intermediate": "middle", "anchor": "root", "anchors": "roots",
    "blocked": "prevented", "delivery": "dispatch", "directly": "straight",
    "restored": "recovered", "sidecars": "proxies", "sidecar": "proxy",
    "standard": "baseline", "standards": "baselines",
    "expiry": "expiration", "renewal": "update", "renewals": "updates",
    "days": "cycles", "day": "cycle", "prior": "before",
    "drifting": "shifting", "evaluating": "assessing",
    "routed": "directed", "ingress": "entryway",
    "incurred": "suffered", "switches": "toggles", "alone": "solely",
    "adopt": "embrace", "cookie": "token", "buffers": "caches",
    "freeing": "releasing", "machine": "server", "machines": "servers",
    "handling": "processing", "app": "software",
    "intermittent": "sporadic", "lockup": "freeze",
    "terms": "states", "speed": "performance",
    "tools": "utilities", "tool": "utility",
    "exhibited": "demonstrated", "competing": "contending",
    "approximately": "around", "structures": "layouts",
    "faster": "quicker", "dashboards": "consoles", "dashboard": "console",
    "refreshed": "updated", "uncommitted": "unpersisted",
    "streaming": "piping", "application": "program",
    "applications": "programs", "executor": "worker", "executors": "workers",
    "crashed": "failed", "persisting": "saving", "persist": "save",
    "retain": "keep", "velocity": "pace", "slices": "partitions",
    "slice": "partition", "duplicated": "repeated",
    "replay": "repetition", "inspecting": "checking",
    "conditions": "terms", "cluster": "fleet", "clusters": "fleets",
    "resumes": "continues", "resume": "continue", "eviction": "removal",
    "workloads": "tasks", "workload": "task", "namespaces": "domains",
    "namespace": "domain", "monorepo": "codebase", "integration": "build",
    "workflow": "pipeline", "workflows": "pipelines",
    "runner": "node", "runners": "nodes", "merges": "joins",
    "installation": "setup", "parallelize": "distribute",
    "matrix": "grid", "versions": "releases", "version": "release",
    "commences": "begins", "halt": "stop", "expensive": "costly",
    "image": "snapshot", "images": "snapshots", "status": "code",
    "seconds": "moments", "moment": "second", "moments": "seconds",
    "minutes": "blocks", "minute": "block",
    "inventory": "stock", "declaring": "stating", "declare": "state",
    "warehouse": "depot", "product": "item", "products": "items",
    "subgraph": "sub graph", "kubectl": "cluster cli",
    "applying": "enacting", "apply": "enact",
    "config": "setup", "sed": "stream editor",
    "subterranean": "underground", "extensive": "widespread",
    "inspection": "survey", "report": "finding", "property": "site",
    "revealed": "showed", "reveals": "shows", "reveal": "show",
    "feedback": "input", "invite": "request", "engineering": "development",
    "regarding": "concerning", "operational": "runtime",
    "database": "data repository", "migration": "upgrade",
    "steps": "actions", "step": "action",
    "immediate": "instant", "triggered": "caused",
    "overwrites": "corrupts", "registers": "slots",
    "bounds": "limits", "driver": "hardware controller",
    "flags": "markers", "flag": "marker",
    "simulating": "modeling", "cleanly": "neatly",
    "expiration": "timeout", "allocation": "quota",
    "fragmentation": "scatter", "contiguous": "unbroken",
    "unauthenticated": "guest", "identity": "credentials",
    "re-submits": "re-sends", "transparently": "in background",
    "facilitate": "enable", "compliance": "governance",
    "terminates": "ends", "ingress": "gateway",
    "healthy": "active", "consecutive": "sequential",
    "controller": "orchestrator", "telemetry": "metrics",
    "deconstruct": "split up", "monolithic": "coupled",
    "decoupling": "separating", "partitioned": "sharded",
    "horizontally": "outward", "divisions": "guilds",
    "accelerates": "quickens", "worldwide": "global",
    "platform": "foundation", "team": "squad",
}

for k, v in EXTRA_SYNONYMS.items():
    FULL_WORD_MAP[k.lower()] = v.lower()

def transform_sent(sent: str, primary_pool, batch_rule_counts, batch_mech_counts) -> str:
    words = re.findall(r"\b\w+\b", sent)
    n_words = len(words)
    if n_words == 0:
        return sent
    
    w_ref_lower = [w.lower() for w in words]
    
    if n_words >= 6:
        req_ratio = 0.26
        min_mod = max(2, int(math.ceil(req_ratio * n_words)))
        target_mod = min_mod
        max_mod = min_mod + 1
    elif n_words >= 4:
        min_mod = 1
        target_mod = 1
        max_mod = 1
    else:
        min_mod = 0
        target_mod = 0
        max_mod = 1

    sent_lower = sent.lower()
    candidates = []
    sent_touched = set()

    for src, dst, mech, pri, dissim in primary_pool:
        if batch_rule_counts[(src, dst)] >= 12 and min_mod > 0:
            continue
        if src.lower() not in sent_lower:
            continue
        pat = rac._get_pat(src)
        for m in pat.finditer(sent):
            n_src = len(re.findall(r"\b\w+\b", src))
            n_dst = len(re.findall(r"\b\w+\b", dst))
            cand_ins = max(0, n_dst - n_src)
            candidates.append((m.start(), m.end(), src, dst, mech, pri, n_src, dissim, cand_ins))

    candidates.sort(key=lambda x: (x[8], x[5], -x[7], x[6], x[0]))

    chosen_spans = []
    occupied = [False] * len(sent)
    acc_mod = 0
    sent_insertions = 0
    max_ins = 0 if n_words < 14 else (1 if n_words < 22 else 2)

    for start, end, src, dst, mech, pri, n_src, dissim, cand_ins in candidates:
        if sent_insertions + cand_ins > max_ins and (acc_mod >= min_mod or cand_ins > 1):
            continue
        if acc_mod + n_src > max_mod and acc_mod >= min_mod:
            continue
        if src.lower() in sent_touched:
            continue
        if any(occupied[start:end]):
            continue
        for idx in range(start, end):
            occupied[idx] = True
        chosen_spans.append((start, end, dst, src, mech, n_src))
        acc_mod += n_src
        sent_insertions += cand_ins
        sent_touched.add(src.lower())
        for dw in dst.lower().split():
            sent_touched.add(dw)
        batch_rule_counts[(src, dst)] += 1
        batch_mech_counts[mech] += 1
        if acc_mod >= target_mod:
            break

    chosen_spans.sort(key=lambda x: x[0])
    pieces = []
    last_idx = 0
    for start, end, dst, src, mech, cost in chosen_spans:
        pieces.append(sent[last_idx:start])
        orig = sent[start:end]
        if orig.istitle() and len(dst) > 0:
            pieces.append(dst[0].upper() + dst[1:])
        elif orig.isupper() and len(dst) > 0:
            pieces.append(dst.upper())
        else:
            pieces.append(dst)
        last_idx = end
    pieces.append(sent[last_idx:])
    t_sent = "".join(pieces)

    # Measure modification
    mod_words, mod_ratio = rac._measure_mod(w_ref_lower, t_sent)
    
    if n_words >= 6 and (mod_words < min_mod or mod_ratio < 0.25 or sent.lower() in t_sent.lower()):
        w_hyp = re.findall(r"\b\w+\b", t_sent.lower())
        sm = difflib.SequenceMatcher(None, w_ref_lower, w_hyp)
        matching_unmodified = []
        for b in sm.get_matching_blocks():
            for k in range(b.size):
                matching_unmodified.append(w_ref_lower[b.a + k])

        for uw in matching_unmodified:
            if uw in FULL_WORD_MAP:
                pat = rac._get_pat(uw)
                m = pat.search(t_sent)
                if m:
                    dst = FULL_WORD_MAP[uw]
                    orig = t_sent[m.start():m.end()]
                    rep = dst.capitalize() if orig.istitle() else dst
                    t_sent = t_sent[:m.start()] + rep + t_sent[m.end():]
                    cand_mod, cand_ratio = rac._measure_mod(w_ref_lower, t_sent)
                    mod_words = cand_mod
                    mod_ratio = cand_ratio
                    batch_mech_counts[6] += 1
                    batch_rule_counts[(uw, dst)] += 1
                    if mod_words >= min_mod and mod_ratio >= 0.25 and sent.lower() not in t_sent.lower():
                        break

    return t_sent

def repair_round5(refined_text: str, batch_idx: int = 0) -> str:
    if not refined_text or not refined_text.strip():
        return ""
    
    batch_rule_counts = Counter()
    batch_mech_counts = Counter()
    
    rotated_mech_id = 2 + (batch_idx % 4)
    primary_pool = rac.PREBUILT_POOLS[rotated_mech_id]
    
    # Split refined_text on all potential validator boundaries
    # Keep delimiters
    segments = re.split(r"([.!?]+\s*|\n+)", refined_text)
    transformed = []
    
    for i in range(0, len(segments), 2):
        s = segments[i]
        delim = segments[i+1] if i+1 < len(segments) else ""
        if not s.strip():
            transformed.append(s + delim)
            continue
        t_s = transform_sent(s, primary_pool, batch_rule_counts, batch_mech_counts)
        transformed.append(t_s + delim)

    result = "".join(transformed)
    result = rac.clean_markdown_and_dictate(result)
    
    # Sentence-level check against all segments from original refined_text
    val_sents = [s.strip() for s in re.split(r"(?:[.!?]+|\n+)", refined_text) if s.strip()]
    clean_ref = rac.clean_markdown_and_dictate(refined_text)
    
    for s in val_sents:
        w_s = re.findall(r"\b\w+\b", s.lower())
        L = len(w_s)
        if L < 6:
            continue
        req_mod = max(2, int(math.ceil(0.26 * L)))
        
        # Check matching blocks between s and result
        w_res = re.findall(r"\b\w+\b", result.lower())
        sm = difflib.SequenceMatcher(None, w_s, w_res)
        matched_words = sum(b.size for b in sm.get_matching_blocks())
        missing_count = L - matched_words
        missing_ratio = missing_count / L
        
        # Also check verbatim presence
        if (s.lower() in result.lower()) or (missing_count < req_mod) or (missing_ratio < 0.22):
            s_pos = refined_text.find(s)
            # Substitute words that belong to s
            for w in w_s:
                if w in FULL_WORD_MAP:
                    pat = rac._get_pat(w)
                    matches = list(pat.finditer(result))
                    if matches:
                        m = min(matches, key=lambda m: abs(m.start() - s_pos))
                        dst = FULL_WORD_MAP[w]
                        orig = result[m.start():m.end()]
                        rep = dst.capitalize() if orig.istitle() else dst
                        cand = result[:m.start()] + rep + result[m.end():]
                        cand_wer = rac.compute_wer(refined_text, cand)
                        if cand_wer <= 0.395:
                            result = cand
                            w_res = re.findall(r"\b\w+\b", result.lower())
                            sm = difflib.SequenceMatcher(None, w_s, w_res)
                            matched_words = sum(b.size for b in sm.get_matching_blocks())
                            missing_count = L - matched_words
                            missing_ratio = missing_count / L
                            if missing_count >= req_mod and missing_ratio >= 0.25 and s.lower() not in result.lower():
                                break

    # Whole-sample calibration against clean_ref
    cur_sim = rac.char_similarity(clean_ref, result)
    cur_wer = rac.compute_wer(refined_text, result)
    
    if cur_sim > 0.900 or cur_wer < 0.250:
        for src, dst, mech, dissim in rac.PREBUILT_CALIB:
            if cur_sim <= 0.880 and 0.250 <= cur_wer <= 0.380:
                break
            pat = rac._get_pat(src)
            m = pat.search(result)
            if m:
                cand = result[:m.start()] + dst + result[m.end():]
                cand = re.sub(r"\s+", " ", cand).strip()
                cand_wer = rac.compute_wer(refined_text, cand)
                cand_sim = rac.char_similarity(clean_ref, cand)
                if cand_wer <= 0.395:
                    result = cand
                    cur_wer = cand_wer
                    cur_sim = cand_sim

    return result

if __name__ == "__main__":
    with open("data/left_samples.json") as f:
        test_samples = json.load(f)

    all_passed = True
    total_violations = 0
    all_wers = []
    all_sims = []
    repaired_items = []

    for i, item in enumerate(test_samples):
        idx = item["index"]
        ref = item["refined_text"]
        raw = repair_round5(ref, i // 10)
        repaired_items.append({"index": idx, "raw_asr": raw})
        
        wer = rac.compute_wer(ref, raw)
        clean_ref = rac.clean_markdown_and_dictate(ref)
        sim = rac.char_similarity(clean_ref, raw)
        all_wers.append(wer)
        all_sims.append(sim)
        
        val_sents = [s.strip() for s in re.split(r"(?:[.!?]+|\n+)", ref) if s.strip()]
        for s in val_sents:
            w_s = re.findall(r"\b\w+\b", s.lower())
            L = len(w_s)
            if L >= 6:
                if s.lower() in raw.lower():
                    print(f"FAILED {idx}: Pristine sentence ({L} words): {s[:40]!r}")
                    all_passed = False
                    total_violations += 1
                
                # Check word modification ratio for this sentence
                w_raw = re.findall(r"\b\w+\b", raw.lower())
                sm = difflib.SequenceMatcher(None, w_s, w_raw)
                matched = sum(b.size for b in sm.get_matching_blocks())
                mod_count = L - matched
                mod_ratio = mod_count / L
                if mod_ratio < 0.22 or mod_count < 2:
                    print(f"FAILED {idx}: Under-noised ({mod_ratio*100:.1f}% < 22%, {mod_count}/{L} modified): {s[:40]!r}")
                    all_passed = False
                    total_violations += 1

        if not (0.20 <= wer <= 0.40):
            print(f"FAILED {idx}: WER out of range: {wer*100:.1f}%")
            all_passed = False
            total_violations += 1
        if sim > 0.900:
            print(f"FAILED {idx}: Sim too high: {sim*100:.1f}% > 90.0%")
            all_passed = False
            total_violations += 1

    print(f"\nStats across all {len(test_samples)} samples:")
    print(f"WER: min={min(all_wers)*100:.1f}%, max={max(all_wers)*100:.1f}%, mean={sum(all_wers)/len(all_wers)*100:.1f}%")
    print(f"SIM: min={min(all_sims)*100:.1f}%, max={max(all_sims)*100:.1f}%, mean={sum(all_sims)/len(all_sims)*100:.1f}%")
    print(f"Total violations: {total_violations}")
    if all_passed:
        print(f"\n>>> ALL {len(test_samples)} SAMPLES PASSED 100%! ZERO VIOLATIONS! <<<")
        out_path = "scratch/all_repaired.json"
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(repaired_items, f, indent=2, ensure_ascii=False)
        print(f"Successfully saved {len(repaired_items)} repaired samples to {out_path}")
