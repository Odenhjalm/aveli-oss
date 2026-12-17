# Execution workflow

Read the request and its sources. Bind requirements to concrete rules, identify prerequisites, then state what outcome can be observed. Review the proposed work with the owner before changing scope.

### MODE: generate

For a formal order, materialize task cards, requirement citations, prerequisites and the feasible prefix in a fenced `plan-feasibility` JSON block. The [validator module](../tools/verification/plan_feasibility.py) describes the schema. Run from the repository root with a local interpreter.

```sh
python3 -B -m tools.verification.plan_feasibility ORDER.md
```

The author can prepare an order and explain a stop. Its scope and digest must be approved independently. Ordinary source checks need no order file.

### MODE: execute

Use [the task procedure](tasks/RUN_DETERMINISTIC_DAG.md) for a formal order. Confirm each task's inputs when it becomes eligible. Keep unapproved tasks outside the run.

### MODE: verify

Repeat the relevant observations on the changed revision. Report failures, capabilities used, checks omitted and remaining risks. Ask a separate reviewer to reproduce the acceptance cases before treating work as independently verified.
