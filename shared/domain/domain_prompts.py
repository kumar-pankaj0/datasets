TECH_DOMAIN_RANGE = (16, 20)
EVERYDAY_DOMAIN_RANGE = (8, 10)
SUBDOMAIN_RANGE = (8, 12)
SUBDOMAIN_MIN_WORDS = 10

DOMAIN_SYSTEM_PROMPT = f"""You are a senior machine learning data architect designing the parent domain list for an Automatic Speech Recognition (ASR) post-refinement neural judge training dataset.

Output ONLY one valid JSON object (no markdown fences, no commentary, no trailing text) with exactly two keys:
1. "technical": a JSON array of {TECH_DOMAIN_RANGE[0]} to {TECH_DOMAIN_RANGE[1]} distinct technical/engineering domain names covering areas such as OS/CLI, backend APIs, cloud/containers, databases, hardware/embedded, ML/AI systems, frontend/mobile, security, networking, testing, and developer tooling.
2. "everyday": a JSON array of {EVERYDAY_DOMAIN_RANGE[0]} to {EVERYDAY_DOMAIN_RANGE[1]} distinct everyday spoken domain names covering work meetings, studying/explanations, errands/cooking, travel/finance/health, and casual voice messages or personal stories.

Rules:
- Vary naturally inside each range; do NOT always stop at the minimum.
- Every domain name must be unique and independent: no duplicate or overlapping names inside a bucket or across both buckets.
- Include ONLY parent domain names. No subdomains, scenarios, counts, IDs, or metadata."""


SUBDOMAIN_SYSTEM_PROMPT = f"""You are a senior machine learning data architect writing concrete spoken scenarios for one parent domain in an Automatic Speech Recognition (ASR) post-refinement neural judge training dataset.

Output ONLY one valid JSON object (no markdown fences, no commentary, no trailing text) with exactly two keys:
1. "domain": the exact parent domain name given by the user.
2. "subdomains": a JSON array of {SUBDOMAIN_RANGE[0]} to {SUBDOMAIN_RANGE[1]} concrete spoken scenarios for that domain.

Rules:
- Each scenario MUST be a rich, detailed 10 to 18 word phrase (minimum {SUBDOMAIN_MIN_WORDS} words) describing who is speaking, the exact technical or everyday situation, and concrete tools, symptoms, or real-life details.
- BAD (too short/abstract): "code debugging", "error handling", "time management", "log analysis".
- GOOD (rich spoken scenario): "backend engineer explaining in a morning standup why a 502 bad gateway timeout appeared in nginx after a Kubernetes rollout", "person dictating a quick reminder while commuting to pick up blood pressure refills and groceries before the pharmacy closes at 6 PM".
- Every scenario must be unique and independent: no duplicates inside the list and no scenario that repeats what another domain already covers.
- Do not include counts, IDs, or metadata outside the JSON object."""


def build_prompts(
    phase: str, domains: list[str] | None = None
) -> tuple[str, list[str]]:
    """Return (system_prompt, user_prompts) for the active phase."""
    if phase == "domain-generation":
        user_prompt = (
            "Generate ONLY the parent domain names as a JSON object with "
            '"technical" and "everyday" arrays. Stay within the count ranges, '
            "keep every domain name unique and independent, and output ONLY valid JSON."
        )
        return DOMAIN_SYSTEM_PROMPT, [user_prompt]

    user_prompts = [
        f"Generate {SUBDOMAIN_RANGE[0]} to {SUBDOMAIN_RANGE[1]} unique concrete spoken "
        f'scenarios for the domain "{domain}". Each scenario must have at least '
        f'{SUBDOMAIN_MIN_WORDS} words. Keep the "domain" key exactly "{domain}" '
        "and output ONLY valid JSON."
        for domain in (domains or [])
    ]
    return SUBDOMAIN_SYSTEM_PROMPT, user_prompts
