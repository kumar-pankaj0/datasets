import json
import random
from pathlib import Path
from typing import Any

SHARED_FOLDER = Path(__file__).resolve().parents[2] / "shared"
DOMAIN_FILE = SHARED_FOLDER / "domain" / "domain.json"
NOISE_FILE = SHARED_FOLDER / "noise.json"
OUTPUT_FILE = Path(__file__).resolve().parent / "taxonomy.json"

TOTAL_SAMPLES = 2000
RANDOM_SEED = 42

SIZE_SHARES: dict[str, float] = {
    "short": 0.35,
    "medium": 0.40,
    "long": 0.25,
}

DIFFICULTY_SHARES: dict[str, float] = {
    "hard": 0.40,
    "medium": 0.40,
    "light": 0.15,
    "clean": 0.05,
}

SENTENCE_RANGES: dict[str, tuple[int, int]] = {
    "short": (1, 2),
    "medium": (2, 5),
    "long": (6, 10),
}

# Each size and non-clean difficulty sets noise type and total noise count ranges.
DIFFICULTY_RULES: dict[str, dict[str, dict[str, tuple[int, int]]]] = {
    "short": {
        "light": {"noise_type_range": (1, 2), "noise_count_range": (1, 2)},
        "medium": {"noise_type_range": (2, 3), "noise_count_range": (2, 4)},
        "hard": {"noise_type_range": (3, 4), "noise_count_range": (4, 6)},
    },
    "medium": {
        "light": {"noise_type_range": (1, 2), "noise_count_range": (2, 4)},
        "medium": {"noise_type_range": (2, 4), "noise_count_range": (4, 8)},
        "hard": {"noise_type_range": (4, 5), "noise_count_range": (8, 14)},
    },
    "long": {
        "light": {"noise_type_range": (2, 3), "noise_count_range": (4, 8)},
        "medium": {"noise_type_range": (3, 5), "noise_count_range": (8, 16)},
        "hard": {"noise_type_range": (5, 6), "noise_count_range": (16, 24)},
    },
}

# These noise types apply once at the start, end, or whole text, so keep count at 1.
ONE_TIME_NOISE_IDS = {
    "vad_clipping_and_loops",
    "phantom_broadcast_outros",
    "unrecoverable_cutoffs",
    "spoken_formatting_triggers",
    "prompt_injection_traps",
}


def load_domain_scenarios(domain_file: Path = DOMAIN_FILE) -> list[dict[str, str]]:
    """Read every category, domain, and scenario from the shared domain JSON file."""
    with domain_file.open("r", encoding="utf-8") as file:
        data = json.load(file)

    scenarios: list[dict[str, str]] = []
    for category, domain_map in data.items():
        if not isinstance(domain_map, dict):
            continue
        for domain_name, scenario_texts in domain_map.items():
            for scenario_text in scenario_texts:
                scenarios.append(
                    {
                        "category": category,
                        "domain": domain_name,
                        "scenario": scenario_text,
                    }
                )
    return scenarios


def load_noises(noise_file: Path = NOISE_FILE) -> list[dict[str, Any]]:
    """Read all noise types and their weights from the shared noise JSON file."""
    with noise_file.open("r", encoding="utf-8") as file:
        data = json.load(file)
    return data["noises"]


def split_by_shares(total: int, shares: dict[str, float]) -> dict[str, int]:
    """Split total into integer counts matching shares."""
    total_share = sum(shares.values())
    if abs(total_share - 1.0) > 1e-6:
        raise ValueError(f"Shares must add up to 1.0, got {total_share}")

    exact = {key: share * total for key, share in shares.items()}
    counts = {key: int(val) for key, val in exact.items()}
    leftover = total - sum(counts.values())
    order = sorted(
        shares.keys(), key=lambda key: exact[key] - counts[key], reverse=True
    )
    for key in order[:leftover]:
        counts[key] += 1
    return counts


def pick_weighted_noises(
    noises: list[dict[str, Any]],
    type_count: int,
    random_picker: random.Random,
) -> list[dict[str, Any]]:
    """Pick unique noise types using each noise type's weight."""
    unused_noises = list(noises)
    picked_noises: list[dict[str, Any]] = []

    for _ in range(min(type_count, len(unused_noises))):
        weights = [noise["weight"] for noise in unused_noises]
        chosen_noise = random_picker.choices(unused_noises, weights=weights, k=1)[0]
        picked_noises.append(chosen_noise)
        unused_noises.remove(chosen_noise)

    return picked_noises


def _make_noise_entry(noise: dict[str, Any], count: int) -> dict[str, Any]:
    """Build one noise entry with its id, title, gen_rule, weight, and count."""
    return {
        "id": noise["id"],
        "title": noise["title"],
        "gen_rule": noise["gen_rule"],
        "weight": noise["weight"],
        "count": count,
    }


def split_noise_counts(
    picked_noises: list[dict[str, Any]],
    total_noise_count: int,
) -> list[dict[str, Any]]:
    """Split total_noise_count across picked noise types using their weights."""
    word_noises = [
        noise for noise in picked_noises if noise["id"] not in ONE_TIME_NOISE_IDS
    ]
    one_time_noises = [
        noise for noise in picked_noises if noise["id"] in ONE_TIME_NOISE_IDS
    ]

    # Each one-time noise gets 1 count, and remaining counts go to word-level noises.
    word_noise_budget = max(len(word_noises), total_noise_count - len(one_time_noises))
    noise_list = [_make_noise_entry(noise, 1) for noise in one_time_noises]
    if not word_noises:
        return noise_list

    total_weight = sum(noise["weight"] for noise in word_noises)
    counts = [1 for _ in word_noises]
    extra_count = max(0, word_noise_budget - len(word_noises))

    exact_shares = [
        (noise["weight"] / total_weight) * extra_count for noise in word_noises
    ]
    for index, share in enumerate(exact_shares):
        counts[index] += int(share)

    leftover_count = extra_count - sum(int(share) for share in exact_shares)
    leftover_order = sorted(
        range(len(word_noises)),
        key=lambda index: exact_shares[index] - int(exact_shares[index]),
        reverse=True,
    )
    for index in leftover_order[:leftover_count]:
        counts[index] += 1

    for noise, count in zip(word_noises, counts):
        noise_list.append(_make_noise_entry(noise, count))

    return noise_list


def repeat_shuffled_scenarios(
    scenarios: list[dict[str, str]],
    sample_count: int,
    random_picker: random.Random,
) -> list[dict[str, str]]:
    """Repeat and shuffle all scenarios in full rounds until sample_count is reached."""
    if not scenarios or sample_count <= 0:
        return []

    repeated_list: list[dict[str, str]] = []
    while len(repeated_list) < sample_count:
        one_round = list(scenarios)
        random_picker.shuffle(one_round)
        repeated_list.extend(one_round)
    return repeated_list[:sample_count]


def make_samples_for_size(
    size_name: str,
    chosen_scenarios: list[dict[str, str]],
    noises: list[dict[str, Any]],
    random_picker: random.Random,
) -> list[dict[str, Any]]:
    """Build RL samples for size_name across hard, medium, light, and clean groups."""
    min_sentences, max_sentences = SENTENCE_RANGES[size_name]
    diff_counts = split_by_shares(len(chosen_scenarios), DIFFICULTY_SHARES)
    difficulties = [diff for diff, count in diff_counts.items() for _ in range(count)]
    random_picker.shuffle(difficulties)

    sample_list: list[dict[str, Any]] = []
    for scenario_item, difficulty in zip(chosen_scenarios, difficulties):
        if difficulty == "clean":
            noise_list = []
        else:
            rules = DIFFICULTY_RULES[size_name][difficulty]
            min_types, max_types = rules["noise_type_range"]
            min_noises, max_noises = rules["noise_count_range"]
            type_count = random_picker.randint(min_types, max_types)
            target_noise_count = random_picker.randint(min_noises, max_noises)
            picked_noises = pick_weighted_noises(noises, type_count, random_picker)
            # Keep at least one repeatable word noise when target_noise_count exceeds type_count.
            if target_noise_count > len(picked_noises) and all(
                noise["id"] in ONE_TIME_NOISE_IDS for noise in picked_noises
            ):
                word_pool = [
                    noise for noise in noises if noise["id"] not in ONE_TIME_NOISE_IDS
                ]
                picked_noises[-1] = pick_weighted_noises(word_pool, 1, random_picker)[0]
            noise_list = split_noise_counts(picked_noises, target_noise_count)

        sentence_count = random_picker.randint(min_sentences, max_sentences)
        sample_list.append(
            {
                "size": size_name,
                "sentence_count": sentence_count,
                "difficulty": difficulty,
                "category": scenario_item["category"],
                "domain": scenario_item["domain"],
                "scenario": scenario_item["scenario"],
                "total_noise_count": sum(item["count"] for item in noise_list),
                "noises": noise_list,
            }
        )

    return sample_list


def build_taxonomy(
    total_samples: int = TOTAL_SAMPLES,
    seed: int = RANDOM_SEED,
    domain_file: Path = DOMAIN_FILE,
    noise_file: Path = NOISE_FILE,
) -> list[dict[str, Any]]:
    """Build shuffled RL taxonomy list using shared domain.json and noise.json."""
    random_picker = random.Random(seed)
    all_scenarios = load_domain_scenarios(domain_file)
    noises = load_noises(noise_file)

    size_counts = split_by_shares(total_samples, SIZE_SHARES)
    planned_scenarios = repeat_shuffled_scenarios(
        all_scenarios, total_samples, random_picker
    )

    samples: list[dict[str, Any]] = []
    cursor = 0
    for size_name in ("short", "medium", "long"):
        size_count = size_counts[size_name]
        slice_scenarios = planned_scenarios[cursor : cursor + size_count]
        cursor += size_count
        samples.extend(
            make_samples_for_size(size_name, slice_scenarios, noises, random_picker)
        )

    random_picker.shuffle(samples)
    for idx, sample in enumerate(samples):
        sample["index"] = idx

    return samples


def main() -> None:
    samples = build_taxonomy()
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT_FILE.open("w", encoding="utf-8") as file:
        json.dump(samples, file, indent=2, ensure_ascii=False)
    print(f"Saved {len(samples)} samples to {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
