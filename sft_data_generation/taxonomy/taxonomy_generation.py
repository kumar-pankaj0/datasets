import json
import random
from pathlib import Path
from typing import Any

SHARED_FOLDER = Path(__file__).resolve().parents[2] / "shared"
DOMAIN_FILE = SHARED_FOLDER / "domain" / "domain.json"
NOISE_FILE = SHARED_FOLDER / "noise.json"
OUTPUT_FILE = Path(__file__).resolve().parent / "taxonomy.json"

TOTAL_SAMPLES = 9000
RANDOM_SEED = 42
CLEAN_SHARE = 0.08

SIZE_SHARES = {
    "short": 0.30,
    "medium": 0.40,
    "large": 0.30,
}

# Each size sets min and max counts for sentences, noise types, and total noises.
SIZE_RULES: dict[str, dict[str, tuple[int, int]]] = {
    "short": {
        "sentence_count_range": (1, 2),
        "noise_type_range": (2, 3),
        "noise_count_range": (2, 5),
    },
    "medium": {
        "sentence_count_range": (2, 3),
        "noise_type_range": (4, 5),
        "noise_count_range": (8, 17),
    },
    "large": {
        "sentence_count_range": (4, 6),
        "noise_type_range": (5, 6),
        "noise_count_range": (18, 28),
    },
}

# These noise types apply to the whole text or are rare, so use each at most 1 time per sample.
ONE_TIME_NOISE_IDS = {
    "vad_clipping_and_loops",
    "phantom_broadcast_outros",
    "unrecoverable_cutoffs",
    "spoken_formatting_triggers",
    "prompt_injection_traps",
}


def load_domain_scenarios(domain_file: Path = DOMAIN_FILE) -> list[dict[str, str]]:
    """Read every category, domain, and scenario from the domain JSON file."""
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
    """Read all noise types and their weights from the noise JSON file."""
    with noise_file.open("r", encoding="utf-8") as file:
        data = json.load(file)
    return data["noises"]


def count_samples_per_size(
    short_share: float,
    medium_share: float,
    large_share: float,
    total_samples: int,
) -> tuple[int, int, int]:
    """Split total_samples into short, medium, and large counts."""
    total_share = short_share + medium_share + large_share
    if abs(total_share - 1.0) > 1e-6:
        raise ValueError(f"Size shares must add up to 1.0, got {total_share}")

    short_count = int(round(total_samples * short_share))
    medium_count = int(round(total_samples * medium_share))
    # Give any rounding leftover to large so all three counts add up to total_samples.
    large_count = total_samples - short_count - medium_count
    return short_count, medium_count, large_count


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

    # Each one-time noise gets 1 count, and the remaining counts go to word-level noises.
    word_noise_budget = max(len(word_noises), total_noise_count - len(one_time_noises))

    noise_list = [_make_noise_entry(noise, 1) for noise in one_time_noises]
    if not word_noises:
        return noise_list

    total_weight = sum(noise["weight"] for noise in word_noises)
    counts = [1 for _ in word_noises]
    extra_count = max(0, word_noise_budget - len(word_noises))

    # Give each word-level noise a share matching its weight, then give leftovers to the top weights.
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
    """Copy and shuffle all scenarios in full rounds until sample_count is reached, so every scenario is used once before any repeats."""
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
    """Build and return sample_list for size_name using these steps:

    - Read the rules for size_name.
    - Pick sentence_count, type_count, and target_noise_count using random_picker.
    - Pick the noise types and split the noise counts across them.
    - Build the sample description dict and add it to sample_list.
    - Return sample_list.
    """
    rules = SIZE_RULES[size_name]
    min_sentences, max_sentences = rules["sentence_count_range"]
    min_types, max_types = rules["noise_type_range"]
    min_noises, max_noises = rules["noise_count_range"]

    sample_list: list[dict[str, Any]] = []
    clean_count = round(len(chosen_scenarios) * CLEAN_SHARE)
    clean_flags = [True] * clean_count + [False] * (len(chosen_scenarios) - clean_count)
    random_picker.shuffle(clean_flags)

    for scenario_item, is_clean in zip(chosen_scenarios, clean_flags):
        if is_clean:
            noise_list = []
        else:
            type_count = random_picker.randint(min_types, max_types)
            target_noise_count = random_picker.randint(min_noises, max_noises)

            # List of unique noise dicts picked by weight (for example, 3 types for short).
            picked_noises = pick_weighted_noises(noises, type_count, random_picker)
            noise_list = split_noise_counts(picked_noises, target_noise_count)

        sentence_count = random_picker.randint(min_sentences, max_sentences)
        sample_list.append(
            {
                "size": size_name,
                "sentence_count": sentence_count,
                # Top-level group from domain.json: "technical" or "everyday".
                "category": scenario_item["category"],
                "domain": scenario_item["domain"],
                "scenario": scenario_item["scenario"],
                "total_noise_count": sum(item["count"] for item in noise_list),
                "noises": noise_list,
            }
        )

    return sample_list


def save_all_samples(
    output_file: Path,
    short_samples: list[dict[str, Any]],
    medium_samples: list[dict[str, Any]],
    large_samples: list[dict[str, Any]],
    random_picker: random.Random,
) -> list[dict[str, Any]]:
    """Join all sample sizes, shuffle the full list, and save it to JSON."""
    all_samples = short_samples + medium_samples + large_samples
    random_picker.shuffle(all_samples)

    output_file.parent.mkdir(parents=True, exist_ok=True)
    with output_file.open("w", encoding="utf-8") as file:
        json.dump(all_samples, file, indent=2)

    return all_samples


def main() -> None:
    random_picker = random.Random(RANDOM_SEED)
    all_scenarios = load_domain_scenarios(DOMAIN_FILE)
    noises = load_noises(NOISE_FILE)

    short_count, medium_count, large_count = count_samples_per_size(
        SIZE_SHARES["short"],
        SIZE_SHARES["medium"],
        SIZE_SHARES["large"],
        TOTAL_SAMPLES,
    )

    planned_scenarios = repeat_shuffled_scenarios(
        all_scenarios, TOTAL_SAMPLES, random_picker
    )
    short_scenarios = planned_scenarios[:short_count]
    medium_scenarios = planned_scenarios[short_count : short_count + medium_count]
    large_scenarios = planned_scenarios[short_count + medium_count :]
    short_samples = make_samples_for_size(
        "short", short_scenarios, noises, random_picker
    )
    medium_samples = make_samples_for_size(
        "medium", medium_scenarios, noises, random_picker
    )
    large_samples = make_samples_for_size(
        "large", large_scenarios, noises, random_picker
    )

    all_samples = save_all_samples(
        OUTPUT_FILE,
        short_samples,
        medium_samples,
        large_samples,
        random_picker,
    )
    print(f"Saved {len(all_samples)} samples to {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
