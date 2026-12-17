# Phase 1: Generate Parent Domains

## Inputs
You will receive the target counts from the caller (or choose balanced counts that fit the task if none are given):
- `TECH_COUNT`: target number (or range) of `technical` parent domains.
- `EVERYDAY_COUNT`: target number (or range) of `everyday` parent domains.

## Goal
Create the parent domain list for an Automatic Speech Recognition (ASR) post-refinement dataset. Save the result to `outputs/domains.json`.

## Output Format
Write one valid JSON object to `outputs/domains.json` with exactly two keys:
- `technical`: lowercase kebab-case domain names matching `TECH_COUNT` (example: `operating-systems`, `database-systems`).
- `everyday`: lowercase kebab-case domain names matching `EVERYDAY_COUNT` (example: `cooking-conversations`, `travel-discussions`).

```json
{
  "technical": [
    "operating-systems",
    "database-systems"
  ],
  "everyday": [
    "cooking-conversations",
    "travel-discussions"
  ]
}
```

## Rules
- Keep every domain name unique across both `technical` and `everyday`.
- Keep every domain broad enough to hold multiple distinct spoken scenarios, yet separate from every other domain in the list.
- Avoid overlapping technical pairs. Merge closely related areas into one clear domain instead of splitting them (for example, keep CI/CD inside `devops`, or keep containers inside `cloud-infrastructure`).
- Keep `technical` domains focused on real engineering areas: Linux/OS, backend APIs, cloud/containers, databases, embedded systems/hardware, machine learning, frontend, mobile, networking, security, testing, DevOps, and observability.
- Keep `everyday` domains focused on non-technical spoken life: cooking, travel, shopping/errands, personal finance, health appointments, study notes, family/friends chats, home maintenance, and non-technical workplace scheduling.
- Write only parent domain names. Leave out subdomains, scenarios, counts, and metadata.

## Steps
1. Generate `TECH_COUNT` distinct `technical` domains and `EVERYDAY_COUNT` distinct `everyday` domains.
2. Save the JSON object to `outputs/domains.json`.
3. Run:
   ```bash
   python3 validate.py --phase 1
   ```
   (Optionally pass `--tech-min`, `--tech-max`, `--everyday-min`, `--everyday-max` to enforce exact count bounds.)
4. If validation reports an error, fix `outputs/domains.json` and run the command again until it passes.
5. Run:
   ```bash
   python3 merge_domains.py --init
   ```
   This writes the initial domain keys with empty lists to `../domain.json`.
