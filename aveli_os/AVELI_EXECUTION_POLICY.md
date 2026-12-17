# Execution policy

1. Bind the request to a revision, intended result, permitted files, capabilities and measurable acceptance criteria. Separate authoring a change from publishing it.
2. Start from known files. Record existing unrelated edits. Check for concurrent changes before overwriting a file. Limit every change to the authorized scope.
3. Treat claims about authorization, money, identity and external effects as contracts. Identify the authoritative check, its consumer and at least one failure case. Use synthetic data.
4. Route required capabilities through the [capability router](../tools/verification/capability_router.py). An undeclared capability remains outside scope. A selected check needs measured evidence for the actual subject. Missing proof blocks its consumer.
5. A test failure is evidence. Record the cause and changed method before retrying. Avoid retrying uncertain external actions without reconciliation.
6. Review the final diff and disclose skipped checks. Record only the location and category of sensitive findings in a restricted report. Keep values, logs and private provenance out of the public tree.
7. Publication, live traffic, payment operations, signing and changes to production each need explicit authority. A passing validator grants none of them.
