# Aveli OSS engineering history

Aveli was already running as a learning and booking platform when I opened this repository. I wanted another engineer to be able to answer a concrete question from the code. If payment confirmation arrives after a reservation has been released, what does the system still owe the buyer?

This page records how the public project began and what a reviewer can check at each milestone. [How I work with AI coding agents](AI_WORKFLOW.md) gives my account of the decisions behind the work.

## Before the first public commit

As Aveli grew, publishing a course came to involve more than editing a lesson. A learner might pay for access, join a live class and later watch the recording. A teacher could also offer a private session. A payment receipt, a free time slot and permission to view a recording each answer a different question.

That distinction shaped the examples I chose to publish. A reviewer can follow [the path from checkout to fulfillment](ARCHITECTURE.md) or inspect [which teacher can start a recording](REVIEW.md#3-live-recording) with synthetic inputs.

The public Git history starts with a source snapshot. It preserves the code available for review at that point. The earlier product work described here is a maintainer retrospective. The original development history, operational records and customer data stayed outside the release.

## 17 December 2026 · First public snapshot

[Root commit `e20de8c`](https://github.com/Odenhjalm/aveli-oss/commit/e20de8c72a73a3957e19ce6ce4907a8906e08938) · 3,341 tracked files

The [original README](https://github.com/Odenhjalm/aveli-oss/blob/e20de8c72a73a3957e19ce6ce4907a8906e08938/README.md) invited readers to run a local experiment. The [runner](https://github.com/Odenhjalm/aveli-oss/blob/e20de8c72a73a3957e19ce6ce4907a8906e08938/examples/review_lab.py) loads selected service functions, supplies in-memory substitutes and compares the results with recorded observations. It covers late payments, conversion reporting, live recording permissions and delayed content generation.

I chose this format so a reviewer could inspect a decision without a merchant account, a live classroom or production credentials. The trade-off is visible in the payment exercise. The simulated store supplies the availability decision. The exercise can count refund requests, but it cannot tell us how PostgreSQL schedules competing transactions.

## 17 December 2026 · Review Lab on the web

[Release commit `c43f56b`](https://github.com/Odenhjalm/aveli-oss/commit/c43f56bc7fb7995058a897c26b9e2aa11b6e8cdc) · `v0.1.0` · 3,345 tracked files

The [eight-file change](https://github.com/Odenhjalm/aveli-oss/compare/e20de8c72a73a3957e19ce6ce4907a8906e08938...c43f56bc7fb7995058a897c26b9e2aa11b6e8cdc) published the existing local exercises on GitHub Pages. It added an architecture guide, two screenshots and a packaging script. It also updated the README, the lab page, the source checker and the GitHub Actions workflow. The service implementations, Python runner and recorded observations stayed unchanged.

The [packager](https://github.com/Odenhjalm/aveli-oss/blob/c43f56bc7fb7995058a897c26b9e2aa11b6e8cdc/tools/package_review_lab.py) reads two files from the checked commit and binds the page's source links to that revision. The [workflow](https://github.com/Odenhjalm/aveli-oss/blob/c43f56bc7fb7995058a897c26b9e2aa11b6e8cdc/.github/workflows/checks.yml) runs the source and Node checks before publishing. The [live lab](https://odenhjalm.github.io/aveli-oss/) can advance with `main`. The [21 observations in the release](https://github.com/Odenhjalm/aveli-oss/blob/c43f56bc7fb7995058a897c26b9e2aa11b6e8cdc/examples/observations.json) remain available for comparison.

## Reproduce the comparison

From a trusted clone with the release tag and its parent, run these read-only Git commands.

```sh
git rev-list --parents -n 1 v0.1.0
git ls-tree -r --name-only v0.1.0^ | wc -l
git ls-tree -r --name-only v0.1.0 | wc -l
git diff --name-status v0.1.0^ v0.1.0
git diff --exit-code v0.1.0^ v0.1.0 -- backend frontend examples/review_lab.py examples/observations.json
```

The first command should show the release commit followed by its one parent. Expect 3,341 and 3,345 paths, four additions and four modifications. The final comparison should print nothing and exit successfully. It checks the listed paths across those two commits only.

## A verification rule worth keeping

A checksum can tell me that a listed file is intact. What if the file and its entry both disappear? Every remaining checksum could still pass.

The [release source check](https://github.com/Odenhjalm/aveli-oss/blob/c43f56bc7fb7995058a897c26b9e2aa11b6e8cdc/tools/check_source.py#L75-L115) has a separate expectation for the database sources. It requires the complete sequence of 231 numbered SQL files, compares the listed names with the directory and checks two additional files by path before verifying the digests. Removing a numbered file and its entry breaks the sequence. That is a useful completeness check for this particular inventory. It says nothing about whether the database can be rebuilt from it.

## What remains open

The [database inventory](https://github.com/Odenhjalm/aveli-oss/blob/c43f56bc7fb7995058a897c26b9e2aa11b6e8cdc/backend/supabase/baseline_v2_slots.lock.json) records source integrity. The [backend startup check](ARCHITECTURE.md) requires a measured baseline before the server can start. The release inventory is marked `SOURCE_ONLY`. A complete application build, database replay, concurrent bookings and live provider behavior each need separate evidence. The [review notes](REVIEW.md#integration-boundaries) describe those limits.

For future changes, I want the history to preserve the original problem, the decision, the counterexample, the exact revision tested and any remaining uncertainty. Sensitive findings belong in the [private reporting process](../SECURITY.md).
