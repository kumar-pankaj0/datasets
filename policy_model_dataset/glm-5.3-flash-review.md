# glm-5.3-flash Review

## My Mistake Is Not One Bad Prompt

My mistake is not one bad prompt. I have two rulebooks in the repo that disagree, and my code gate is set to lenient. Subagents follow whatever can actually fail them. Here is where the conflicts are.

## Conflict 1: The Dataset Shape (Two Different Ratios in Two Files)

My active skill says one thing. In `.agents/skills/dataset-generator/SKILL.md:15`:

> "Active Batch Distribution: 4 Short, 6 Medium, 10 Long [20 samples total]"

But `docs/generation_workflow.md:23-31` says the opposite:

> "Tier 1: Short Utterances — Target: 40% of dataset"
> "Tier 3: Long Utterances (90+ words) — Target: 20% of dataset"

Same repo, two different targets: skill says Long = 50%, workflow doc says Long = 20%. My subagents read both, and the health report even picked a third rule, a "20% floor". So I got 27% Long. Not because a subagent disobeyed, but because "obeying" was ambiguous.

## Conflict 2: Numbered Lists (One Doc Bans Them, the Other Allows Them)

My master prompt at `prompt/subagent_dataset_generator.md:50` says:

> "Zero numbered checklist stereotypes."

But `docs/generation_workflow.md:33` says:

> "Numbered or bulleted lists only when describing an explicit sequential checklist."

That is why 86 of my Long rows contain "1. ... 2. ..." lists nobody spoke. The subagent that wrote those was obeying file B while I was auditing against file A.

## Conflict 3: The Noise Layer Rule Exists Only as Prose, Not as a Check

This is the biggest one. My skill at `SKILL.md:17` demands at least 4 stacked noise layers. My validator can enforce this — the parameter exists. But look at what my own workflow tells the subagent to run, at `prompt/subagent_dataset_generator.md:136-139`:

```
validate_pair(pair)
validate_batch(batch, min_short=4, min_medium=6, min_long=10)
```

No `min_noise_layers` argument anywhere. And in `code/validator.py:234` the default is `min_noise_layers: int = 0`, which means the check is skipped. So every subagent ran the validation exactly as I instructed, the check that would have caught the weak samples never executed, everything "passed", and 61% of the rows went in too clean. The subagents did not cut a corner. I wrote the rule in prose and forgot to wire it into the exit condition they use.

## Conflict 4: Purpose Clauses, Prose vs Code Behavior

My master prompt says spoken rationales must become gerunds like "by preventing...". But `code/cleaner.py:48-54` only drops "to prevent..." when the surrounding words do not exist in the raw speech. When the raw truly says "two prevent... uh prevent incident recurrence", the code keeps it as "to prevent...". That is why 54 rows kept the infinitive form instead of the gerund form.

## Why Delegating to Subagents Made This Worse

A subagent is not staying aware of my whole spec. Its real exit condition is one thing: the validator must return True. When my prose and my code disagree, the code always wins, because code is the pass/fail gate and prose is just background reading. Every wave added another 100–200 rows that all "passed the checks", so each wave looked like a success while quietly shipping the drift. My health report even celebrated "0% validation failure" — that number only means the failing checks were never turned on.

## Where to Fix It — Three Chokepoints, No Sample Editing

First, make `code/validator.py` the single law. Set `min_noise_layers: int = 4` as the default, since it already handles the Short tier at `validator.py:213` by allowing one layer less. Add the missing vetoes there: numbered lists in refined text, uppercase or punctuation in raw, and the exact tier composition I decide on.

Second, fix the workflow steps in the master prompt. Change the example calls at `prompt/subagent_dataset_generator.md:136-139` to pass `min_noise_layers=4` explicitly, so the prose and the actual command finally match.

Third, kill the contradicting document. `docs/generation_workflow.md` lines 23-33 and 145-149 either get rewritten to point at `SKILL.md` as the only source of truth, or the ratio gets decided once and written in one place. Two active specs means every batch re-rolls the dice on which one the subagent remembers.

## Then the Existing 7500 Rows

I am right that I should never hand-edit samples. The repair also happens by delegation, not by editing. My files say the weak rows are mostly the older 3660-row baseline; the newer 3840 replenished waves averaged 5.89 layers, so they are mostly fine. The repair loop is: filter out the rows that fail the now-strict validator, and send those counts back to the subagents as a repair batch against the new gates. Nothing in the JSONL file itself needs to be touched by code or by hand — the bad rows get filtered, and fresh compliant rows replace them.
