# Review notes

Each case starts with a plausible simplification. Decide whether to merge it, then use the [runner](../examples/review_lab.py) to check your reasoning. The examples deliberately separate observed behavior from a stronger guarantee that would require an integration test.

## 1. Late payment

**Proposed edit** — Return success and discard the payment event whenever the hold has been released.

**Request changes.** Delivery of a verified payment can lag behind availability. A customer who has paid still needs a traceable outcome. In [fulfill](../backend/app/services/session_stripe_receipts.py), an available reservation produces `payment_booked`. The next delivery produces `payment_already_booked`. With a released hold, both calls report `unbooked_refund_requested` and the simulated store has no new booking.

The runner counts the writes. With a released reservation, it checks for exactly one refund request and zero booking writes. With a temporary write failure, the first call requests a retry and the next call books the reservation. A separate settlement receipt would be needed to prove that money moved.

**Further test.** To assess double booking, reserve the same slot for a second customer and race two deliveries of the first payment. Check that the second customer keeps the booking and the first has one outstanding refund. The lab exercises only a single reservation in a scripted store. It cannot establish database lock behavior.

## 2. Meta delivery

**Proposed edit** — Count every successful HTTP response as a confirmed conversion.

**Request changes.** In [the delivery service](../backend/app/services/meta_capi_service.py), a successful purchase request with zero accepted events returns `sent`. A second call returns `already_sent`. A separate registration experiment records no receipt for the zero-count response. Treat transport, acknowledgement and attribution as separate measurements. Reconcile ambiguous outcomes under the original consent and event identity before any retry.

The [arrival counter](../frontend/netlify/edge-functions/arrival-counter.ts) groups campaign visits using an allowlist. The [consent counter](../frontend/netlify/edge-functions/anonymous-consent-counter.ts) handles anonymous events. Both have isolated [edge tests](../playwright).

The [offline handoff example](../tools/marketing/handoff.mjs) models paused campaign preparation and reporting with synthetic identifiers. From the repository root, run `node --test tools/marketing/handoff.test.mjs` with Node.js 20 or later. The example makes no ad purchase. The real provider, browser attribution and delivery pipeline are outside this test.

## 3. Live recording

**Proposed edit** — Trust the teacher role alone.

**Request changes.** [The recording context check](../backend/app/services/classroom_recording_control_service.py) distinguishes the classroom owner from another teacher. The role alone cannot establish that relationship. Follow up with two authenticated sessions and verify that a denied request creates neither a recording intent nor a dispatch. The lab uses simulated classroom records.

## 4. Generated offers

**Proposed edit** — Always apply the last generation job to finish.

**Request changes.** [The worker](../backend/app/services/teacher_offer_campaign_generation_worker.py) compares a saved snapshot to the current revision, provenance, content and intended target. A changed field makes the comparison fail. The next test should pause the worker, save a manual edit, then resume and check the committed record. The lab checks the predicate alone.

## Integration boundaries

| Area | Included | Further work before operating a deployment |
| --- | --- | --- |
| Storage and database | 231 ordered SQL sources, two local substrates and [SHA-256 inventory](../backend/supabase/baseline_v2_slots.lock.json) | Replay on an isolated empty database. Measure schema, invariants and repeatability before admitting startup. Keep the startup gate in place. |
| Accounts and providers | Application adapters and synthetic tests | Supply development-only identity, storage, media and payment settings. Configure redirects, secrets and callbacks outside Git. |
| Clients | Flutter sources and platform projects, web and landing code | Verify SDKs, optional media dependencies, redirect handling and platform packaging. Use your own app identifiers and signing credentials. |
| Content | Example forms, placeholder imagery and example notices | Supply reviewed policies, licenses, course material and branding for your use. |
| Review tools | Aveli OS, plan validators and temporary test fixtures | A validator checks consistency. The owner and reviewer assess the actual authority and evidence. |

The extended test suites include integration checks and assumptions from a larger deployment. Inspect prerequisites before running them. The offline checks in the README are the supported entry point for this preview.
