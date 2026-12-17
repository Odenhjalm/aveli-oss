# Aveli

Aveli is a learning and booking platform built with Python, PostgreSQL and Flutter. This source preview includes course publishing, calendars, payments, live classes and offer generation. The review lab below runs independently of the application.

**Start with a code review.** A payment receipt arrives after its reservation has been released. What happens when the same receipt is processed twice? Follow the [fulfillment code](backend/app/services/session_stripe_receipts.py), then compare a bookable reservation, a released reservation and a temporary write failure. Each case uses one reservation and two sequential calls.

## Run the review lab

From a trusted checkout, use Python 3.11 or later. These commands need only the standard library. No accounts, package installation, database or credentials are required. The source check also uses Git when run inside a Git checkout.

```sh
python3 -IB examples/review_lab.py
python3 -IB examples/review_lab.py --check
python3 -IB tools/check_source.py
```

Open [examples/index.html](examples/index.html) locally to explore all 21 cases, or read the [scenario names and results](examples/observations.json). The page works offline. The runner loads selected function definitions from the service files and supplies in-memory substitutes for infrastructure. The check compares both the observations and the service file digests.

| Review question | Source | What you can observe |
| --- | --- | --- |
| [What happens to a late payment?](docs/REVIEW.md#1-late-payment) | [Payment fulfillment](backend/app/services/session_stripe_receipts.py) | Two calls for a released reservation produce one refund request and no booking. The lab records neither a second buyer nor a completed refund. |
| [What does a successful HTTP response prove?](docs/REVIEW.md#2-meta-delivery) | [Meta delivery](backend/app/services/meta_capi_service.py) | A purchase can be recorded as sent even when the response reports zero accepted events. |
| [Can any teacher start a recording?](docs/REVIEW.md#3-live-recording) | [Recording authorization](backend/app/services/classroom_recording_control_service.py) | A second teacher is refused. A cancelled class or ambiguous session produces a conflict. |
| [Can a delayed AI job overwrite a manual edit?](docs/REVIEW.md#4-generated-offers) | [Offer generation worker](backend/app/services/teacher_offer_campaign_generation_worker.py) | Changing the revision, provenance, content hash or replacement target invalidates the snapshot. |

## Explore the system

- [Authentication](backend/app/auth.py), [entitlements](backend/app/services/entitlement_service.py) and [membership access](backend/app/services/membership_access.py) separate identity from the decision to grant access.
- [Calendar projection](backend/app/services/booking_calendar_projection_service.py), [session routes](backend/app/routes/session_bookings.py) and [booking money](backend/app/services/booking_money_service.py) show how availability and settlement interact.
- [Live recording controls](backend/app/repositories/classroom_live_recording_controls.py) and [media delivery](backend/app/services/gathering_recording_media_delivery.py) show how capture and playback are handled.
- [Flutter and web clients](frontend/README.md), [server](backend/README.md), [database sources](backend/supabase/baseline_v2_slots) and [Aveli OS](aveli_os/AVELI_OPERATING_SYSTEM.md) provide the implementation and review workflow.

## Scope of this distribution

This is a **source preview with a runnable review lab**. The database manifest records source integrity only. The server requires a measured baseline before startup. Database replay, complete application builds, simultaneous checkouts, live payments and external delivery remain unverified here. See [integration boundaries](docs/REVIEW.md#integration-boundaries).

Product text and language-sensitive tests retain Swedish. Developer guides and review notes are in English. The examples use substitute documents, identities, artwork and course forms. You supply any operator settings or service accounts for integration work. The distribution excludes model weights and production data.

Aveli was developed with AI coding agents. The project lead directed their work and took responsibility for requirements, review and verification. The proposed edits in the lab are fictional review prompts. The observations are reproducible from this checkout.

[Apache License 2.0](LICENSE) applies to original project contributions. See [third-party notices](THIRD_PARTY_NOTICES.md), [contributing](CONTRIBUTING.md) and [security reporting](SECURITY.md).
