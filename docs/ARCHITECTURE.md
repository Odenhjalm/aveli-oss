# Aveli architecture

A payment succeeds, but the reservation has already been released by the time the event arrives. Can the buyer still get the slot?

A released reservation cannot become a booking. The Flutter client requests checkout, the Python backend verifies the payment and PostgreSQL checks whether the hold is still valid. Storing the charge separately from the booking lets the backend record what it owes the buyer even after the slot becomes available again.

## Session payments in the source

The arrows show code paths. **Teacher checkout is disabled in this preview.** The [Review Lab](https://odenhjalm.github.io/aveli-oss/#booking/released) runs independently of these components.

```mermaid
flowchart TD
    subgraph Backend["Python backend"]
        API["FastAPI routes"] --> Checkout["Checkout service"]
        API -->|Record event| Receipts["Receipt service"]
        API -->|Wake| Worker["Background worker"]
        Worker -->|Process receipts| Receipts
    end
    Client["Flutter client"] -->|HTTP| API
    Checkout -->|When enabled| Stripe["Stripe test mode"]
    Stripe -->|Signed webhook| API
    Receipts -->|Verify event and charge| Stripe
    Checkout --> DB[("PostgreSQL")]
    Receipts -->|Check and write| DB
```

1. **Request checkout.** [`TeacherSessionRepository.startCheckout`](../frontend/lib/features/payments/data/teacher_session_repository.dart) posts the terms version, document hash and command ID to a [reservation-specific URL](../frontend/lib/api/api_paths.dart). The [`start_checkout` route](../backend/app/routes/teacher_sessions.py) checks [`TEACHER_CHECKOUT_LIT`](../backend/app/services/teacher_checkout_service.py). With the flag set to `False`, the handler returns HTTP 410 before calling `issue`.
2. **Receive payment evidence.** The separate [`session_receipt` webhook](../backend/app/routes/stripe_session_webhooks.py) checks the Stripe signature, calls [`record`](../backend/app/services/session_stripe_receipts.py) and signals the [worker](../backend/app/services/connect_worker.py). The [receipt table](../backend/supabase/baseline_v2_slots/V2_0197_dpp_stripe_session_receipts.sql) uses the Stripe event ID as its primary key.
3. **Decide whether to book.** In the [receipt service](../backend/app/services/session_stripe_receipts.py), `process` retrieves the event and checkout session from Stripe. For a verified payment, `drain` commits the charge before calling `fulfill` in another transaction. A temporary booking failure can then be retried. After checking for an existing booking or refund request, `fulfill` calls [`app.dpp_paid_reservation_convertible`](../backend/supabase/baseline_v2_slots/V2_0228_paid_session_resale_refund.sql). The SQL function locks rows and checks the charge, reservation lifetime and competing claims on the participants' time.
4. **Account for a released hold.** For a released reservation, `fulfill` calls `_owe_unbooked_refund`. The request uses the reservation ID as its primary key. Separate tables track attempts and receipts. In the [late payment case](REVIEW.md#1-late-payment), two sequential calls produce one refund request and zero bookings. A completed refund would need its own evidence.

## Other integration boundaries

| Question | Decision in the source | What the lab exercises |
| --- | --- | --- |
| Who can start a LiveKit recording? | [`_validate_context`](../backend/app/services/classroom_recording_control_service.py) checks the schedule, the course family's teacher and the session. The service commits the recording intent before optional [provider dispatch](../backend/app/services/gathering_recording_provider_service.py). | [Authorization with simulated records](REVIEW.md#3-live-recording) |
| What counts as a sent conversion? | [`report_purchase_for_order`](../backend/app/services/meta_capi_service.py) can mark a purchase as `sent` when a simulated Meta response reports zero accepted events. | [Scripted HTTP responses](REVIEW.md#2-meta-delivery) |
| Can a delayed offer replace an edit? | After a [generation provider](../backend/app/services/teacher_offer_campaign_generation_provider.py) responds, the [worker](../backend/app/services/teacher_offer_campaign_generation_worker.py) uses `_content_matches_snapshot` to compare revision, hash, provenance and replacement target. | [Synthetic snapshots](REVIEW.md#4-generated-offers) |

## How to evaluate the evidence

The [Python runner](../examples/review_lab.py) extracts selected functions from the service files and supplies in-memory substitutes. The interactive page presents [recorded observations](../examples/observations.json). In the payment cases, the substitute supplies the SQL decision and counts writes. Testing concurrent bookings would require real transactions.

[Backend startup](../backend/app/main.py) calls [`verify_v2_runtime`](../backend/bootstrap/baseline_v2.py), which rejects the `SOURCE_ONLY` [database inventory](../backend/supabase/baseline_v2_slots.lock.json). Database replay, full application builds and live provider behavior remain [unverified](REVIEW.md#integration-boundaries).

[Aveli OS](../aveli_os/AVELI_OPERATING_SYSTEM.md) guides people and coding agents reviewing this code. It sits outside the request path. The owner defines scope and acceptance criteria, the implementer records the change and its limits, and a reviewer independently checks the evidence. For the payment example, the [review notes](REVIEW.md#1-late-payment) propose a stronger test with a second buyer and concurrent deliveries.
