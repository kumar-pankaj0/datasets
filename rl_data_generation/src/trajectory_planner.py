"""Stratified trajectory planner for the GRPO raw_asr dataset."""

from __future__ import annotations

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import random
import sys
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validator import load_config


DEFAULT_ROOT = Path(__file__).resolve().parent.parent

# Speaker conditions appropriate per difficulty tier so clean_mic stays realistic.
SPEAKER_POOLS: Dict[str, List[str]] = {
    "hard": ["fast_mumble", "bad_mic_low_hw", "noisy_room", "interrupted_thought"],
    "medium": [
        "fast_mumble",
        "bad_mic_low_hw",
        "noisy_room",
        "interrupted_thought",
        "dictation",
    ],
    "light": ["dictation", "noisy_room", "interrupted_thought", "clean_mic"],
    "clean": ["clean_mic"],
}


def allocate_counts(total: int, weights: Dict[str, float]) -> Dict[str, int]:
    """Allocate integer counts summing exactly to total using largest remainder."""
    if total < 0:
        raise ValueError(f"total must be non-negative, got {total}")
    weight_sum = sum(weights.values())
    if weight_sum <= 0:
        raise ValueError("weights must sum to a positive value")

    exact = {k: (v / weight_sum) * total for k, v in weights.items()}
    counts = {k: int(val) for k, val in exact.items()}
    remainder = total - sum(counts.values())
    order = sorted(weights.keys(), key=lambda k: exact[k] - counts[k], reverse=True)
    for key in order[:remainder]:
        counts[key] += 1
    return counts


def load_tech_scenarios(taxonomy_path: Path) -> List[Dict[str, str]]:
    """Flatten simula/taxonomy.json into concrete technical scenario seeds."""
    raw = json.loads(taxonomy_path.read_text(encoding="utf-8"))
    items: List[Dict[str, str]] = []
    for cat in raw.get("level_1_categories", []):
        cat_id = cat["id"]
        cat_name = cat.get("name", cat_id)
        for branch in cat.get("branches", []):
            branch_name = branch.get("name", "")
            for sub in branch.get("sub_branches", []):
                sub_name = sub.get("name", "")
                for scenario in sub.get("scenarios", []):
                    items.append(
                        {
                            "domain": f"tech:{cat_id}",
                            "category_name": cat_name,
                            "branch": branch_name,
                            "sub_branch": sub_name,
                            "scenario_seed": scenario,
                        }
                    )
    if not items:
        raise ValueError(f"No scenarios extracted from {taxonomy_path}")
    return items


def build_everyday_seeds(topics: List[str]) -> List[Dict[str, str]]:
    """Expand everyday topics with realistic settings for diverse scenarios."""
    settings = [
        "morning voice memo",
        "quick update while commuting",
        "phone call follow-up",
        "household checklist note",
        "customer support call recap",
        "weekend planning message",
        "evening wrap-up voice note",
    ]
    seeds: List[Dict[str, str]] = []
    for topic in topics:
        for setting in settings:
            seeds.append(
                {
                    "domain": f"everyday:{topic}",
                    "category_name": topic,
                    "branch": "everyday_spoken_life",
                    "sub_branch": setting,
                    "scenario_seed": f"{topic} ({setting})",
                }
            )
    return seeds


def _category_weights(config: Dict[str, Any], ids: List[str]) -> Dict[str, float]:
    """Return enabled target weights for the requested short category ids."""
    wanted = set(ids)
    weights: Dict[str, float] = {}
    for full_key, meta in config["categories"].items():
        short_id = full_key.split("_", 1)[0]
        if short_id in wanted and meta.get("enabled", False):
            weights[short_id] = float(meta["target_share"])
    return weights


def _weighted_sample_without_replacement(
    pool: List[str], weights: List[float], k: int, rng: random.Random
) -> List[str]:
    """Draw k distinct items, weighted, without replacement."""
    pool = list(pool)
    weights = list(weights)
    chosen: List[str] = []
    while pool and len(chosen) < k:
        pick = rng.choices(pool, weights=weights, k=1)[0]
        idx = pool.index(pick)
        chosen.append(pick)
        pool.pop(idx)
        weights.pop(idx)
    return chosen


def _distribute_counts(
    total: int,
    chosen: List[str],
    remaining: Dict[str, int],
    cap_map: Dict[str, Any],
    default_cap: int,
    rng: random.Random,
) -> Dict[str, int]:
    """Split `total` errors across chosen categories, preferring deficit-heavy ones."""
    if not chosen:
        return {}
    counts = {c: 1 for c in chosen}
    left = max(0, total - len(chosen))
    guard = 0
    while left > 0 and guard < 10000:
        candidates: List[Tuple[int, float, str]] = []
        for c in chosen:
            cap = int(cap_map.get(c, default_cap))
            if counts[c] < cap:
                candidates.append((remaining.get(c, 0), rng.random(), c))
        if not candidates:
            break
        candidates.sort(reverse=True)
        counts[candidates[0][2]] += 1
        left -= 1
        guard += 1
    # Fallback: spread the remainder while respecting caps; overflow only if unavoidable.
    i = 0
    while left > 0:
        moved = False
        for _ in range(len(chosen)):
            c = chosen[i % len(chosen)]
            i += 1
            if counts[c] < int(cap_map.get(c, default_cap)):
                counts[c] += 1
                left -= 1
                moved = True
                if left <= 0:
                    break
        if not moved:
            counts[chosen[0]] += left
            left = 0
    return counts


def _allocate_categories(items: List[Dict[str, Any]], config: Dict[str, Any], rng: random.Random) -> None:
    """Assign category_counts, error_mix, and acoustic_subtypes using global quotas.

    Categories are sampled independently of difficulty and length, so hard/short
    samples are not forced to carry acoustic noise. Corpus-level occurrence
    shares follow config weights instead of being dominated by Category 1.
    """
    alloc_cfg = config["category_allocation"]
    core_ids = [str(c) for c in config["core_word_error_categories"]]
    surface_ids = [str(c) for c in config["surface_trigger_categories"]]
    core_weights = _category_weights(config, core_ids)
    surface_weights = _category_weights(config, surface_ids)
    cap_map = alloc_cfg.get("max_errors_per_category_per_sample", {})
    default_cap = int(cap_map.get("default", 6))
    max_subs = int(alloc_cfg.get("max_subtypes_per_sample", 4))

    for it in items:
        if it["difficulty"] == "clean":
            it["error_mix"] = ["10"]
            it["category_counts"] = {}
            it["acoustic_subtypes"] = []
            it["error_budget"] = {"min_types": 0, "max_types": 0, "min_errors": 0, "max_errors": 0}
            it["core_target"] = 0
            it["core_errors_planned"] = 0

    non_clean = [it for it in items if it["difficulty"] != "clean"]
    if not non_clean:
        return

    for it in non_clean:
        it["core_target"] = int(
            alloc_cfg["core_targets"][it["length_tier"]][it["difficulty"]]
        )

    total_core = sum(it["core_target"] for it in non_clean)
    core_weight_sum = sum(core_weights.values()) or 1.0
    surface_weight_sum = sum(surface_weights.values()) or 1.0
    target_core = allocate_counts(total_core, core_weights)
    surface_total = int(round(total_core * surface_weight_sum / core_weight_sum))
    target_surface = allocate_counts(surface_total, surface_weights)

    remaining_core = dict(target_core)
    remaining_surface = dict(target_surface)

    all_subs = [s.split("_", 1)[0] for s in config["acoustic_subtypes"]]
    subtype_cursor = 0
    order = list(non_clean)
    rng.shuffle(order)

    # Pass 1: allocate core error categories and counts.
    for it in order:
        lt = it["length_tier"]
        dt = it["difficulty"]
        lt_cfg = config["length_tiers"][lt]
        min_types = int(lt_cfg["min_error_types"])
        max_types = int(lt_cfg["max_error_types"])
        core_target = it["core_target"]

        max_k_core = max(1, min(max_types, len(core_ids), core_target))
        k_core_lo = max(1, min_types - len(surface_ids))
        k_core = rng.randint(min(k_core_lo, max_k_core), max_k_core)
        while k_core < max_k_core:
            top_caps = sorted(
                (int(cap_map.get(c, default_cap)) for c in core_ids), reverse=True
            )[:k_core]
            if sum(top_caps) >= core_target:
                break
            k_core += 1

        avail_core = [c for c in core_ids if remaining_core.get(c, 0) > 0]
        if len(avail_core) < k_core:
            avail_core = avail_core + [c for c in core_ids if c not in avail_core]
        if not avail_core:
            avail_core = list(core_ids)
        chosen_core = _weighted_sample_without_replacement(
            avail_core,
            [max(1, remaining_core.get(c, 0)) for c in avail_core],
            k_core,
            rng,
        )
        while (
            chosen_core
            and sum(int(cap_map.get(c, default_cap)) for c in chosen_core) < core_target
            and len(chosen_core) < max_k_core
        ):
            extra_pool = [c for c in core_ids if c not in chosen_core]
            if not extra_pool:
                break
            chosen_core.extend(
                _weighted_sample_without_replacement(
                    extra_pool,
                    [max(1, remaining_core.get(c, 0)) for c in extra_pool],
                    1,
                    rng,
                )
            )
        if not chosen_core:
            chosen_core = [core_ids[0]]

        counts = _distribute_counts(
            core_target, chosen_core, remaining_core, cap_map, default_cap, rng
        )
        for c, n in counts.items():
            remaining_core[c] = max(0, remaining_core.get(c, 0) - n)
        it["category_counts"] = counts

        n_cat1 = counts.get("1", 0)
        subs: List[str] = []
        if n_cat1 > 0:
            take = min(n_cat1, max_subs, len(all_subs))
            for _ in range(take):
                subs.append(all_subs[subtype_cursor % len(all_subs)])
                subtype_cursor += 1
            subs = sorted(set(subs))
        it["acoustic_subtypes"] = subs

    # Pass 2: allocate surface triggers (punctuation/formatting). Multiple per
    # sample are allowed so categories 4 and 9 reach their target occurrence share.
    def surface_cap(cat: str) -> int:
        return int(cap_map.get(cat, default_cap))

    for _ in range(4):
        if sum(remaining_surface.values()) <= 0:
            break
        for it in order:
            if sum(remaining_surface.values()) <= 0:
                break
            lt = it["length_tier"]
            max_types = int(config["length_tiers"][lt]["max_error_types"])
            counts = it["category_counts"]
            room = max_types - len(counts)
            candidates = []
            for s in surface_ids:
                if remaining_surface.get(s, 0) <= 0:
                    continue
                if counts.get(s, 0) >= surface_cap(s):
                    continue
                if counts.get(s, 0) > 0 or room > 0:
                    candidates.append(s)
            if not candidates:
                continue
            s = _weighted_sample_without_replacement(
                candidates, [remaining_surface[c] for c in candidates], 1, rng
            )[0]
            add = min(
                remaining_surface[s],
                rng.randint(1, 3),
                surface_cap(s) - counts.get(s, 0),
            )
            if add <= 0:
                continue
            counts[s] = counts.get(s, 0) + add
            remaining_surface[s] -= add

    # Pass 3: finalize fields and guarantee the minimum distinct type count.
    for it in non_clean:
        lt = it["length_tier"]
        dt = it["difficulty"]
        lt_cfg = config["length_tiers"][lt]
        min_types = int(lt_cfg["min_error_types"])
        max_types = int(lt_cfg["max_error_types"])
        counts = it["category_counts"]
        for c in surface_ids + core_ids:
            if len(counts) >= min_types:
                break
            if c not in counts and len(counts) < max_types:
                counts[c] = 1
        it["category_counts"] = {
            k: int(v) for k, v in sorted(counts.items(), key=lambda kv: int(kv[0]))
        }
        it["error_mix"] = sorted(it["category_counts"].keys(), key=lambda x: int(x))
        core_min, core_max = config["difficulty_tiers"][dt]["core_errors_range"][lt]
        it["error_budget"] = {
            "min_types": min_types,
            "max_types": max_types,
            "min_errors": core_min,
            "max_errors": core_max,
        }
        it["core_errors_planned"] = sum(
            v for k, v in it["category_counts"].items() if k in core_ids
        )


def _feasibility_need(item: Dict[str, Any], config: Dict[str, Any]) -> int:
    """Return minimum token-changing errors needed to satisfy distortion and clean-run gates.

    Uses the length-tier minimum word count as the best case, since longer drafts
    only lower the achievable distortion for a fixed error count.
    """
    n_words = int(item["min_words"])
    dt = item["difficulty"]
    dmin = float(config["difficulty_tiers"][dt]["min_word_distortion_ratio"])
    run_cap = config["difficulty_tiers"][dt].get("max_clean_run_words")
    counts = item["category_counts"]

    def extra_raw_tokens() -> int:
        return (
            counts.get("5", 0) * 1
            + counts.get("6", 0) * 2
            + counts.get("7", 0) * 1
            + counts.get("8", 0) * 1
            + counts.get("11", 0) * 2
        )

    def max_distortion(unmatched: int) -> float:
        raw_len = n_words + extra_raw_tokens()
        matched = n_words - unmatched
        return 1.0 - (2.0 * matched / (n_words + raw_len))

    need_run = 0
    if run_cap is not None:
        need_run = max(0, math.ceil((n_words - int(run_cap)) / (int(run_cap) + 1)))

    need_dist = 0
    for unmatched in range(0, n_words + 1):
        if max_distortion(unmatched) >= dmin:
            need_dist = unmatched
            break
    else:
        need_dist = n_words
    return max(need_run, need_dist)


def _enforce_feasibility(items: List[Dict[str, Any]], config: Dict[str, Any]) -> None:
    """Add token-changing errors (Cat 1/2/3) until each item can pass its gates.

    Long/hard cells otherwise receive too few word-changing errors to reach the
    distortion floor or the clean-run cap. Adding quota here slightly raises the
    Cat 1/2/3 occurrence share but keeps every sample physically generatable.
    """
    alloc_cfg = config["category_allocation"]
    cap_map = alloc_cfg.get("max_errors_per_category_per_sample", {})
    default_cap = int(cap_map.get("default", 6))
    max_subs = int(alloc_cfg.get("max_subtypes_per_sample", 4))
    all_subs = [s.split("_", 1)[0] for s in config["acoustic_subtypes"]]
    token_ids = ["1", "2", "3"]

    for it in items:
        if it["difficulty"] == "clean":
            continue
        counts = it["category_counts"]
        required = _feasibility_need(it, config)
        current = sum(counts.get(c, 0) for c in token_ids)
        delta = required - current
        if delta <= 0:
            continue
        for t in token_ids:
            if delta <= 0:
                break
            room = int(cap_map.get(t, default_cap)) - counts.get(t, 0)
            if room <= 0:
                continue
            add = min(room, delta)
            counts[t] = counts.get(t, 0) + add
            delta -= add
        if delta > 0:
            counts["1"] = counts.get("1", 0) + delta

        max_types = int(config["length_tiers"][it["length_tier"]]["max_error_types"])
        while len(counts) > max_types:
            donor = next(
                (c for c in ("4", "9", "7", "11", "8", "5", "6") if counts.get(c, 0) > 0),
                None,
            )
            if donor is None:
                break
            counts["1"] = counts.get("1", 0) + counts.pop(donor)

        n1 = counts.get("1", 0)
        it["acoustic_subtypes"] = sorted(all_subs[: min(n1, max_subs, len(all_subs))])
        it["category_counts"] = {
            k: int(v) for k, v in sorted(counts.items(), key=lambda kv: int(kv[0]))
        }
        it["error_mix"] = sorted(it["category_counts"].keys(), key=lambda x: int(x))
        core_ids = set(str(c) for c in config["core_word_error_categories"])
        it["core_errors_planned"] = sum(
            v for k, v in it["category_counts"].items() if k in core_ids
        )


def _interleave_for_diversity(items: List[Dict[str, Any]], rng: random.Random) -> List[Dict[str, Any]]:
    """Order items so consecutive samples avoid repeating domain, difficulty, or speaker."""
    remaining = list(items)
    rng.shuffle(remaining)
    ordered: List[Dict[str, Any]] = []

    while remaining:
        prev = ordered[-1] if ordered else None
        best_idx = 0
        best_score = -1
        probe_limit = min(len(remaining), 40)
        for i in range(probe_limit):
            cand = remaining[i]
            if prev is None:
                best_idx = 0
                break
            score = 0
            if cand["domain"] != prev["domain"]:
                score += 4
            if cand["scenario_seed"] != prev["scenario_seed"]:
                score += 3
            if cand["difficulty"] != prev["difficulty"]:
                score += 2
            if cand["speaker_condition"] != prev["speaker_condition"]:
                score += 2
            if cand["length_tier"] != prev["length_tier"]:
                score += 1
            if score > best_score:
                best_score = score
                best_idx = i
                if score == 12:
                    break
        ordered.append(remaining.pop(best_idx))

    return ordered


def build_trajectory_plan(
    config_path: Optional[Path] = None,
    total_samples: Optional[int] = None,
    batch_size: Optional[int] = None,
    seed: int = 42,
) -> Dict[str, Any]:
    """Generate a stratified, batch-rotated trajectory plan matching config.json."""
    root_dir, config = load_config(config_path)
    rng = random.Random(seed)

    total = total_samples if total_samples is not None else config["generation"]["total_samples"]
    b_size = batch_size if batch_size is not None else config["generation"]["batch_size"]

    tax_path = (root_dir / config["paths"]["taxonomy"]).resolve()
    tech_seeds = load_tech_scenarios(tax_path)
    everyday_seeds = build_everyday_seeds(config["domains"]["everyday_topics"])
    rng.shuffle(tech_seeds)
    rng.shuffle(everyday_seeds)

    length_weights = {k: v["target_share"] for k, v in config["length_tiers"].items()}
    diff_weights = {k: v["target_share"] for k, v in config["difficulty_tiers"].items()}

    length_counts = allocate_counts(total, length_weights)
    cell_specs: List[Tuple[str, str]] = []
    for lt, lt_count in length_counts.items():
        per_diff = allocate_counts(lt_count, diff_weights)
        for dt, dt_count in per_diff.items():
            cell_specs.extend([(lt, dt)] * dt_count)

    # Assign tech (75%) vs everyday (25%) across shuffled (length, difficulty) cells.
    rng.shuffle(cell_specs)
    domain_counts = allocate_counts(
        total,
        {
            "tech": config["domains"]["tech_share"],
            "everyday": config["domains"]["everyday_share"],
        },
    )
    domain_tags = ["tech"] * domain_counts["tech"] + ["everyday"] * domain_counts["everyday"]
    rng.shuffle(domain_tags)

    tech_idx = 0
    everyday_idx = 0
    spk_cursors = {dt: 0 for dt in SPEAKER_POOLS}

    raw_items: List[Dict[str, Any]] = []
    for i, ((lt, dt), dom_tag) in enumerate(zip(cell_specs, domain_tags)):
        if dom_tag == "tech":
            seed_info = tech_seeds[tech_idx % len(tech_seeds)]
            tech_idx += 1
        else:
            seed_info = everyday_seeds[everyday_idx % len(everyday_seeds)]
            everyday_idx += 1

        spk_pool = SPEAKER_POOLS[dt]
        spk = spk_pool[spk_cursors[dt] % len(spk_pool)]
        spk_cursors[dt] += 1

        lt_cfg = config["length_tiers"][lt]
        raw_items.append(
            {
                "domain": seed_info["domain"],
                "category_name": seed_info["category_name"],
                "branch": seed_info["branch"],
                "sub_branch": seed_info["sub_branch"],
                "scenario_seed": seed_info["scenario_seed"],
                "length_tier": lt,
                "min_words": lt_cfg["min_words"],
                "max_words": lt_cfg["max_words"],
                "difficulty": dt,
                "speaker_condition": spk,
                "distortion_range": [
                    config["difficulty_tiers"][dt]["min_word_distortion_ratio"],
                    config["difficulty_tiers"][dt]["max_word_distortion_ratio"],
                ],
                "max_clean_run_words": config["difficulty_tiers"][dt]["max_clean_run_words"],
            }
        )

    _allocate_categories(raw_items, config, rng)

    ordered = _interleave_for_diversity(raw_items, rng)
    batches: List[Dict[str, Any]] = []
    for idx, item in enumerate(ordered):
        item["index"] = idx
        item["batch_id"] = idx // b_size

    for b_id in range(0, (len(ordered) + b_size - 1) // b_size):
        chunk = ordered[b_id * b_size : (b_id + 1) * b_size]
        batches.append(
            {
                "batch_id": b_id,
                "indices": [x["index"] for x in chunk],
                "items": chunk,
            }
        )

    cat_counts: Counter[str] = Counter()
    for x in ordered:
        if x["difficulty"] == "clean":
            cat_counts["10"] += 1
        else:
            for c, n in x["category_counts"].items():
                cat_counts[c] += n

    summary = {
        "total_samples": len(ordered),
        "batch_size": b_size,
        "num_batches": len(batches),
        "lengths": dict(Counter(x["length_tier"] for x in ordered)),
        "difficulties": dict(Counter(x["difficulty"] for x in ordered)),
        "domains": dict(Counter(x["domain"].split(":")[0] for x in ordered)),
        "speakers": dict(Counter(x["speaker_condition"] for x in ordered)),
        "categories": dict(cat_counts),
        "core_errors_total": sum(x.get("core_errors_planned", 0) for x in ordered),
    }
    return {"summary": summary, "batches": batches}


def replan_failed_items(
    failed_records: List[Dict[str, Any]],
    config_path: Optional[Path] = None,
    seed: int = 42,
) -> Dict[str, Any]:
    """Re-plan only the failed indices, preserving their length/difficulty cell.

    Reuses the global quota allocator so re-planned items follow the same
    category distribution instead of repeating an impossible recipe.
    """
    _, config = load_config(config_path)
    rng = random.Random(seed)
    items: List[Dict[str, Any]] = []

    for rec in failed_records:
        traj = rec.get("trajectory", {})
        lt = traj.get("length_tier")
        dt = traj.get("difficulty")
        if lt not in config["length_tiers"] or dt not in config["difficulty_tiers"]:
            continue
        lt_cfg = config["length_tiers"][lt]
        items.append(
            {
                "index": rec.get("index"),
                "domain": traj.get("domain", "tech:unknown"),
                "category_name": traj.get("category_name", ""),
                "branch": traj.get("branch", ""),
                "sub_branch": traj.get("sub_branch", ""),
                "scenario_seed": traj.get("scenario_seed", traj.get("domain", "")),
                "length_tier": lt,
                "min_words": lt_cfg["min_words"],
                "max_words": lt_cfg["max_words"],
                "difficulty": dt,
                "speaker_condition": traj.get("speaker_condition", "clean_mic"),
                "distortion_range": [
                    config["difficulty_tiers"][dt]["min_word_distortion_ratio"],
                    config["difficulty_tiers"][dt]["max_word_distortion_ratio"],
                ],
                "max_clean_run_words": config["difficulty_tiers"][dt]["max_clean_run_words"],
                "replanned": True,
            }
        )

    _allocate_categories(items, config, rng)
    return {
        "summary": {
            "total_items": len(items),
            "lengths": dict(Counter(x["length_tier"] for x in items)),
            "difficulties": dict(Counter(x["difficulty"] for x in items)),
        },
        "items": items,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build stratified trajectory batches from config.json")
    parser.add_argument("--config", type=Path, default=None, help="Path to config.json")
    parser.add_argument("--count", type=int, default=None, help="Total sample count override")
    parser.add_argument("--batch-size", type=int, default=None, help="Samples per batch override")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    parser.add_argument(
        "--replan",
        type=Path,
        default=None,
        help="JSON file of failed records to re-plan instead of building a full plan",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_ROOT / "scratch" / "trajectory_plan.json",
        help="Output trajectory plan path",
    )
    args = parser.parse_args()

    if args.replan:
        failed = json.loads(args.replan.read_text(encoding="utf-8"))
        plan = replan_failed_items(failed, args.config, args.seed)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(plan, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(plan["summary"], indent=2))
        return

    plan = build_trajectory_plan(
        config_path=args.config,
        total_samples=args.count,
        batch_size=args.batch_size,
        seed=args.seed,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(plan, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(plan["summary"], indent=2))


if __name__ == "__main__":
    main()
