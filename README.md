# Aveli

Aveli is a learning and booking platform built with Flutter, FastAPI and PostgreSQL. This source preview covers course publishing, calendars, payments, live classes and AI-assisted offers.

**[Open the Review Lab](https://odenhjalm.github.io/aveli-oss/)** · [Architecture](docs/ARCHITECTURE.md) · [Review notes](docs/REVIEW.md) · [CI results](https://github.com/Odenhjalm/aveli-oss/actions/workflows/checks.yml)

## Would you merge a change that drops a late payment?

A buyer pays after a reservation has been released. The same receipt arrives twice. A proposed shortcut returns success and discards the event. **Who still owes the buyer money?**

[Inspect the released reservation](https://odenhjalm.github.io/aveli-oss/#booking/released), then switch to a temporary write failure. Compare the results with [the fulfillment code](backend/app/services/session_stripe_receipts.py). One input calls for a refund request. The other needs a retry.

The browser shows 21 recorded observations across four review exercises. There is no sign-in, installation or live provider call. The proposals are fictional. The [runner](examples/review_lab.py) executes selected Aveli functions against synthetic inputs and in-memory substitutes.

| Try a case | Check the implementation | What to look for |
| --- | --- | --- |
| [Late payment](https://odenhjalm.github.io/aveli-oss/#booking/released) | [Payment fulfillment](backend/app/services/session_stripe_receipts.py) | Two sequential calls produce one refund request and no booking. Neither a concurrent buyer nor a completed refund is simulated. |
| [Meta delivery](https://odenhjalm.github.io/aveli-oss/#meta/zero) | [Conversion reporting](backend/app/services/meta_capi_service.py) | A purchase can be recorded as sent even when the response reports zero accepted events. |
| [Live recording](https://odenhjalm.github.io/aveli-oss/#recording/other) | [Recording authorization](backend/app/services/classroom_recording_control_service.py) | A teacher who does not own the classroom is refused. |
| [Generated offers](https://odenhjalm.github.io/aveli-oss/#campaign/revision) | [Offer generation worker](backend/app/services/teacher_offer_campaign_generation_worker.py) | A changed revision, provenance, content hash or replacement target invalidates a saved snapshot. |

## Technical responsibility

**Odenhjalm** leads Aveli and directs the AI coding agents used in development. The project lead defines requirements, evaluates architectural decisions, sets acceptance criteria, reviews proposed changes and takes responsibility for verification. AI agents assist with implementation, analysis and tests.

The [payment review](docs/REVIEW.md#1-late-payment) illustrates that responsibility. The design separates evidence of payment from permission to book. The acceptance check counts refund requests and bookings across repeated calls. Proving that two buyers cannot take the same slot requires a separate concurrency test with real transactions.

In [How I work with AI coding agents](docs/AI_WORKFLOW.md), Odenhjalm explains how the risk of sending an email twice changed the acceptance criteria. The [engineering history](docs/HISTORY.md) traces the first public snapshot through v0.1.0 and shows how to verify the changes with Git.

## Screenshots of the Review Lab

These are unedited browser captures of the static lab using synthetic data, taken offline in Chrome at a width of 1,280 pixels. They show the review exercise. The application and its service providers were not running.

[![Late payment review showing two calls, no booking and one refund request](docs/images/booking.png)](https://odenhjalm.github.io/aveli-oss/#booking/released)

<details>
<summary>Compare the Meta response with zero accepted events</summary>

[![Meta review showing a sent purchase and zero registration receipt calls](docs/images/meta.png)](https://odenhjalm.github.io/aveli-oss/#meta/zero)

</details>

## Reproduce the results offline

Open [examples/index.html](examples/index.html) from a local checkout to use the selector offline. To inspect the recorded inputs and outputs, see [observations.json](examples/observations.json).

From a trusted checkout, use Python 3.11 or later. These commands need only the standard library. The source check also uses Git when run inside a Git checkout.

```sh
python3 -IB examples/review_lab.py
python3 -IB examples/review_lab.py --check
python3 -IB tools/check_source.py
```

The [verification workflow](.github/workflows/checks.yml) compares observations and source digests, checks the SQL inventory and guide links, compiles Python in memory and runs Node tests for campaign handoff, consent and local media setup. Only after these checks pass can a separate job publish the lab. Pages serves the HTML and the recorded JSON. Source links point to the checked commit.


## Explore the system

- [Authentication](backend/app/auth.py), [entitlements](backend/app/services/entitlement_service.py) and [membership access](backend/app/services/membership_access.py) separate identity from the decision to grant access.
- [Calendar projection](backend/app/services/booking_calendar_projection_service.py), [session routes](backend/app/routes/session_bookings.py) and [booking money](backend/app/services/booking_money_service.py) show how availability and settlement interact.
- [Live recording controls](backend/app/repositories/classroom_live_recording_controls.py) and [media delivery](backend/app/services/gathering_recording_media_delivery.py) show how capture and playback are handled.
- [Flutter and web clients](frontend/README.md), [server](backend/README.md), [database sources](backend/supabase/baseline_v2_slots) and [Aveli OS](aveli_os/AVELI_OPERATING_SYSTEM.md) provide the implementation and review workflow.

## Scope of this distribution

This is a **source preview with a runnable review lab**. The database manifest records source integrity only. The server requires a measured baseline before startup. Database replay, complete application builds, simultaneous checkouts, live payments and external delivery remain unverified here. See [integration boundaries](docs/REVIEW.md#integration-boundaries).

Product text and language-sensitive tests retain Swedish. Developer guides and review notes are in English. The examples use substitute documents, identities, artwork and course forms. You supply any operator settings or service accounts for integration work. The distribution excludes model weights and production data.

[Apache License 2.0](LICENSE) applies to original project contributions. See [third-party notices](THIRD_PARTY_NOTICES.md), [contributing](CONTRIBUTING.md) and [security reporting](SECURITY.md).
