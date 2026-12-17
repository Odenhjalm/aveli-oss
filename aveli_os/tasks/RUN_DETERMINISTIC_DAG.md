# Run an ordered task graph

## STATE 0 — ADMIT THE ORDER

Read the approved bytes and ordered task list from the approval record. Replace HEX with the approved SHA-256 digest and repeat `--task ID` for each approved ID in sequence.

```sh
python3 -B -m tools.verification.plan_feasibility ORDER.md --approved-sha256 HEX --task ID
```

If the digest, candidate, scope or selected tasks differ, stop. A locally calculated hash alone cannot establish approval.

## FOR EACH TASK

1. Follow the admitted order. Verify dependencies and evidence for the task's current inputs. Stop before a missing prerequisite.
2. Check the declared write set and capabilities. Perform only the authorized work.
3. Reproduce the success and refusal cases. Bind output to the tested revision and record any limitations before proceeding.
4. Compare the final changed files with the approved scope and transfer the evidence to a reviewer. Keep private receipts out of the public repository.
