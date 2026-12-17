# Aveli OS

Aveli OS is a way to review work done by people and coding agents. The same change can be technically correct and still exceed an owner's instructions. This workflow checks both questions separately.

| Role | Decision | Evidence |
| --- | --- | --- |
| Owner | Scope, permitted effects and acceptance criteria | Exact order or issue and its approved revision |
| Implementer | Approach, bounded change and reproduction | Diff, commands, results and remaining uncertainty |
| Reviewer | Accept, request changes or block | Independent observations against the stated criteria |

## Trace a change

Take the late payment example in [the review lab](../examples/review_lab.py). A proposal to accept every completed payment affects both money and access. Record who controls slot availability, how a replay is identified, and which state a second customer owns. A useful counterexample is a provider success after a hold expires and the slot is booked again. Inspect who gets access and whether reconciliation remains possible. An isolated result cannot establish transaction isolation.

[Execution policy](AVELI_EXECUTION_POLICY.md) defines boundaries. [Workflow](AVELI_EXECUTION_WORKFLOW.md) connects approval with [task admission](tasks/RUN_DETERMINISTIC_DAG.md). The [validator tests](../tools/verification/tests/test_plan_feasibility.py) build temporary repositories with complete synthetic examples. Reserved paths in the validators describe the layout for inputs supplied by a project using the tools. This distribution includes no organizational decisions, operational logs or standing grants.
