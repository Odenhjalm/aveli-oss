# Contributing

Work from the repository root with Git, Python 3.11 or later and Node.js 20 or later. The optional edge tests require npm and the locked development dependencies. The plan tests require pytest.

Start with one observed behavior and one reproducible counterexample. In a pull request, describe the affected user, expected result, changed boundary, tests run and remaining uncertainty. Disclose significant AI assistance and explain what you checked yourself.

Use synthetic data. Keep changes to authorization, money, storage and external delivery easy to review. Include at least one denial, replay or conflict case when relevant. Avoid live credentials, production endpoints, screenshots containing real data and third-party material without redistribution rights.

Run `python3 -IB tools/check_source.py` from the repository root. For the offline campaign, consent and media tests, run `node --test tools/marketing/handoff.test.mjs frontend/test/support/*.test.mjs`. To exercise the edge handlers using test doubles, install the locked Node development dependencies with `npm ci --ignore-scripts` and run `npx --no-install playwright test 'playwright/.*-edge.spec.ts'`. The optional storage adapter uses the dependency declared in [the client package](frontend/package.json). Other browser suites need a separate application and configuration.

The plan validator tests can be run with Git and pytest using `python3 -B -m pytest -p no:cacheprovider tools/verification/tests`.

If a measured service changes, inspect the diff from `python3 -IB examples/review_lab.py --json`. Review the behavior and source digests before updating both `examples/observations.json` and the JSON embedded in `examples/index.html`. Explain every expected behavior change.

By submitting a contribution, you confirm that you have the right to provide it under [Apache-2.0](LICENSE). Keep applicable third-party notices with the code. Read the [security policy](SECURITY.md) before reporting sensitive findings.
