# Phase 2: Generate Scenarios for One Domain

## Inputs
You will receive three values from the caller:
- `DOMAIN`: exact parent domain name from `outputs/domains.json` (example: `embedded-systems`).
- `BUCKET`: either `technical` or `everyday`.
- `COUNT`: target number (or range) of scenarios to generate for this domain.

## Goal
Generate `COUNT` unique spoken scenarios for `DOMAIN` and save them to `outputs/subdomains/<domain_slug>.json`.
Convert `<domain_slug>` by replacing `-` and spaces with `_` in lowercase (example: `embedded-systems` -> `outputs/subdomains/embedded_systems.json`).

## Output Format
Write one valid JSON object with exactly two keys:
- `domain`: exact string matching `DOMAIN`.
- `subdomains`: JSON array of `COUNT` spoken scenario strings.

```json
{
  "domain": "embedded-systems",
  "subdomains": [
    "firmware engineer debugging an SPI DMA transfer glitch on an STM32F4 board during sensor calibration"
  ]
}
```

## Scenario Rules
- Write each scenario as a single concrete spoken situation of 10 to 18 words (minimum 10 words).
- Use one consistent phrasing style: start directly with the speaker role in lowercase (omit leading "A", "An", or "The") and omit any trailing period.
- State who is speaking, what is happening, and specific real-world details.
- Make every scenario unique inside your file. Vary the speaker role, the task, and the specific tools or setting across every item.
- Stay strictly inside `DOMAIN` so your scenarios do not repeat topics owned by other domains.
- If `BUCKET` is `technical`: include exact technical anchors such as real CLI tools, protocols, frameworks, hardware chips, or error symptoms (for example: `nginx`, `PostgreSQL`, `STM32`, `Kubernetes`, `502 Bad Gateway`, `I2C`).
- If `BUCKET` is `everyday`: keep every scenario strictly non-technical. Use real daily-life details (times, places, household items, appointments, budgets, recipes) and keep software, servers, and DevOps terms out.

## Examples
- Weak (too short and abstract): `"code debugging"`, `"error handling"`, `"grocery shopping"`.
- Strong (`technical`): `"backend engineer explaining in a morning standup why a 502 Bad Gateway timeout hit nginx after a Kubernetes rollout"`.
- Strong (`everyday`): `"commuter dictating a quick voice reminder to pick up blood pressure refills and milk before the pharmacy closes at 6 PM"`.

## Steps
1. Write `COUNT` unique scenarios for `DOMAIN` into `outputs/subdomains/<domain_slug>.json`.
2. Run:
   ```bash
   python3 validate.py --phase 2 --file outputs/subdomains/<domain_slug>.json
   ```
   (Optionally pass `--min-count`, `--max-count`, or `--max-similarity` to adjust bounds.)
3. If validation reports a schema error, word-count error, or exact/near duplicate scenario, replace only the failing items and run the command again until it passes.
4. Leave `../domain.json` untouched. The final merge script updates it after all agents finish.
