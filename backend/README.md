# Aveli backend

The application code covers access control, bookings, billing, media and live sessions. The tests include synthetic examples. The sample policy text demonstrates data shapes. Operators must supply their own reviewed terms.

## Inspect the source

Use Python 3.11 from the repository root. This check parses and compiles source in memory. It does not start a server or connect to a database.

```sh
python3 -B - <<'PY'
from pathlib import Path
for directory in ("app", "bootstrap", "scripts", "tests"):
    for path in (Path("backend") / directory).rglob("*.py"):
        compile(path.read_bytes(), str(path), "exec")
PY
```

The dependency lock is in this directory. The Dockerfile uses the repository root as its build context. It describes the runtime layout for review and has no deployment target.

## Inspect a checkout decision

From the repository root, this empty synthetic snapshot should produce `operator_review_required` and deny automatic backfill.

```sh
(cd backend && printf '%s\n' '{"snapshot":{},"expected_uid":"reviewer","expected_email":"reviewer@example.invalid"}' | python3 -B -m scripts.review_checkout)
```

## Runtime boundaries

The database inventory is source only. The startup gate requires a measured schema and refuses an unverified inventory. Signing and deployment are outside the scope of this distribution. Service integrations require explicit settings. Use isolated test accounts and local infrastructure for any follow-up integration work. The test corpus includes database and service tests that need separate setup.

For the slot 0192 integration test, the caller must provide `SLOT_0192_PROOF_OUTPUT` with an independent `proof.json`. The test checks the candidate digest, process exit, case outcomes, two replays, controller result and cleanup. This preview supplies the SQL and cases, without a cluster runner or a success report.

Production preflight also requires independent policy documents, tests and deployment evidence. These inputs are absent from this distribution. The gate remains closed without them.

The bootstrap guard and course cover backfill suites test optional local adapters. They are skipped unless you explicitly select them. See the [bootstrap contract](tests/test_dipl_local_bootstrap.py) and [backfill contract](tests/test_course_cover_playback_content_identity_backfill.py) for the module locations and switches. Only supply trusted local code.

Historical replay comparison tests accept explicit local revisions in `AVELI_REPLAY_BASE` and `AVELI_REPLAY_CHANGE`. They need a parent and its direct child. The initial public tree has no earlier revision. Review and sender fingerprints are synthetic placeholders and cannot establish authorization.
