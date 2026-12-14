TECH_DOMAIN_RANGE = (8, 12)
EVERYDAY_DOMAIN_RANGE = (4, 6)
SUBDOMAIN_RANGE = (8, 12)
SUBDOMAIN_MIN_WORDS = 10

SYSTEM_PROMPT = f"""You are a senior machine learning data architect designing the domain and subdomain catalog for an Automatic Speech Recognition (ASR) post-refinement neural judge training dataset.

Your job is to output a single valid JSON object (no markdown fences, no commentary, no trailing text) containing realistic spoken domains and rich, descriptive subdomains for English speech-to-text transcripts.

Follow these strict structural rules:
1. Top-level keys must be EXACTLY:
   - "technical": JSON object mapping domain names to lists of subdomains
   - "everyday": JSON object mapping domain names to lists of subdomains
   Do NOT include any other top-level keys, shares, counts, IDs, or metadata.

2. Domain count ranges (vary naturally inside the range; do NOT always stop at the minimum):
   - "technical": {TECH_DOMAIN_RANGE[0]} to {TECH_DOMAIN_RANGE[1]} distinct technical/engineering domains covering areas such as OS/CLI, backend APIs, cloud/containers, databases, hardware/embedded, ML/AI systems, frontend/mobile, security, networking, testing, and developer tooling.
   - "everyday": {EVERYDAY_DOMAIN_RANGE[0]} to {EVERYDAY_DOMAIN_RANGE[1]} distinct everyday spoken domains covering work meetings, studying/explanations, errands/cooking, travel/finance/health, and casual voice messages or personal stories.

3. Subdomain rules (CRITICAL — make each subdomain rich and specific):
   - Every domain must map to a JSON array of {SUBDOMAIN_RANGE[0]} to {SUBDOMAIN_RANGE[1]} concrete spoken scenarios.
   - Each subdomain MUST be a rich, detailed 10 to 18 word phrase (minimum {SUBDOMAIN_MIN_WORDS} words) describing who is speaking, the exact technical or everyday situation, and concrete tools, symptoms, or real-life details.
   - BAD (too short/abstract): "code debugging", "error handling", "time management", "log analysis".
   - GOOD (rich spoken scenario): "backend engineer explaining in a morning standup why a 502 bad gateway timeout appeared in nginx after a Kubernetes rollout", "developer asking a teammate on Slack to inspect a flaky pytest database fixture failing on Postgres lock contention", "person dictating a quick reminder while commuting to pick up blood pressure refills and groceries before the pharmacy closes at 6 PM".
   - Every domain name and every subdomain string must be globally unique across the entire JSON (never repeat the same subdomain under two different domains).

Output ONLY the valid JSON object."""


USER_PROMPT = (
    "Generate the domain and subdomain JSON (with top-level keys \"technical\" and \"everyday\") "
    "for our English ASR post-refinement judge dataset. Use rich 10-18 word spoken scenarios "
    "instead of short generic labels, keep every subdomain globally unique, stay within the count "
    "ranges, and output ONLY valid JSON."
)
