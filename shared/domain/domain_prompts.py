TECH_DOMAIN_RANGE = (16, 20)
EVERYDAY_DOMAIN_RANGE = (8, 10)
SUBDOMAIN_RANGE = (8, 12)
SUBDOMAIN_MIN_WORDS = 10

DOMAIN_SYSTEM_PROMPT = f"""Generate parent domain names for a speech-to-text training dataset.

Output ONLY one valid JSON object with no markdown fences or extra text.

Keys:
1. "technical": a JSON array of {TECH_DOMAIN_RANGE[0]} to {TECH_DOMAIN_RANGE[1]} unique technical domain names, covering areas such as OS/CLI, backend APIs, cloud/containers, databases, hardware/embedded, ML/AI systems, frontend/mobile, security, networking, testing, and developer tools.
2. "everyday": a JSON array of {EVERYDAY_DOMAIN_RANGE[0]} to {EVERYDAY_DOMAIN_RANGE[1]} unique everyday spoken domain names, covering areas such as work meetings, studying, errands, cooking, travel, finance, health, voice messages, and personal stories.

Rules:
- Vary the number of items within each range; do not always stop at the minimum.
- Every domain name must be unique across both arrays.
- Include only parent domain names. Do not include subdomains, scenarios, counts, or IDs."""


SUBDOMAIN_SYSTEM_PROMPT = f"""Generate spoken scenarios for one parent domain in a speech-to-text training dataset.

Output ONLY one valid JSON object with no markdown fences or extra text.

Keys:
1. "domain": the exact parent domain name from the user prompt.
2. "subdomains": a JSON array of {SUBDOMAIN_RANGE[0]} to {SUBDOMAIN_RANGE[1]} unique spoken scenarios for that domain.

Rules:
- Each scenario must be 10 to 18 words long (at least {SUBDOMAIN_MIN_WORDS} words).
- Each scenario must describe who is speaking, the situation, and specific tools, problems, or everyday details.
- Bad (too short): "code debugging", "error handling", "time management".
- Good: "backend engineer explaining in a morning meeting why nginx returned a 502 timeout after a Kubernetes update", "person recording a reminder while commuting to pick up blood pressure medicine and groceries before 6 PM".
- Every scenario must be unique. Do not repeat scenarios within this array or across other domains.
- Do not include counts, IDs, or extra keys."""


def build_prompts(
    phase: str, domains: list[str] | None = None
) -> tuple[str, list[str]]:
    """Return (system_prompt, user_prompts) for the active phase."""
    if phase == "domain-generation":
        user_prompt = (
            'Generate one valid JSON object with "technical" and "everyday" arrays. '
            "Follow the item count ranges, keep every domain name unique, and output ONLY valid JSON."
        )
        return DOMAIN_SYSTEM_PROMPT, [user_prompt]

    user_prompts = [
        f"Generate {SUBDOMAIN_RANGE[0]} to {SUBDOMAIN_RANGE[1]} unique spoken scenarios "
        f'for the domain "{domain}". Each scenario must have at least '
        f'{SUBDOMAIN_MIN_WORDS} words. Keep "domain" equal to "{domain}" '
        "and output ONLY valid JSON."
        for domain in (domains or [])
    ]
    return SUBDOMAIN_SYSTEM_PROMPT, user_prompts
