# CLI Domain Generation Kit

Two-phase CLI agent workflow to build `shared/domain/domain.json` with dynamic domain and scenario counts.

## Files

- `phase1_domains.md` — Prompt for the single Phase 1 agent that creates parent domains.
- `phase2_scenarios.md` — Prompt for Phase 2 agents.
- `validate.py` — Checks schema, word counts, exact duplicates, and Jaccard word-overlap near-duplicates (default threshold `0.65`, overridable via `--max-similarity`). Count bounds are optional CLI flags.
- `merge_domains.py` — Initializes `../domain.json` after Phase 1 and updates `../domain.json` with all scenarios after Phase 2.
- `outputs/domains.json` — Parent domains generated in Phase 1.
- `outputs/subdomains/<domain_slug>.json` — Per-domain scenario files generated in Phase 2.

## Step 1: Run Phase 1 (One Agent)

Start one CLI agent with your target counts:
> Follow `phase1_domains.md` with `TECH_COUNT=<N>` and `EVERYDAY_COUNT=<M>` to create `outputs/domains.json`, validate it, and initialize `../domain.json`.

Verify manually if needed:
```bash
python3 validate.py --phase 1
python3 merge_domains.py --init
```

## Step 2: Run Phase 2 (Parallel Agents)

For smaller runs, spawn one CLI agent per domain:
> Follow `phase2_scenarios.md` with `DOMAIN=<domain-name>`, `BUCKET=<technical|everyday>`, and `COUNT=<N>`.

For large runs (such as 20 to 40 domains), assign 4 to 5 domains per parallel agent so you spawn fewer agents while keeping full speed. Each agent still writes one separate file per domain into `outputs/subdomains/<domain_slug>.json`, so parallel agents never overwrite each other.

## Step 3: Validate All Files and Update `domain.json`

After all Phase 2 agents finish, run:
```bash
python3 validate.py --phase 2 --all
python3 merge_domains.py
```

If `validate.py --phase 2 --all` flags an exact or near duplicate between two domains, re-run only the affected domain agent and run `python3 merge_domains.py` again.
