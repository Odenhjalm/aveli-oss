-- Inspect in the restricted operations database session. Identifiers here are
-- order references for case handling. This query never changes financial state.
BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout = '20s';

-- A refused subscription needs remote confirmation, even if the order itself
-- is canceled. Also surface old refusals that predate the durable job.
WITH refused AS (
    SELECT DISTINCT info->>'order_id' AS order_ref
    FROM app.billing_logs WHERE step = 'membership_second_subscription_refused'
),
legacy_confirmed AS (
    SELECT DISTINCT info->>'order_id' AS order_ref
    FROM app.billing_logs
    -- The old "canceled" entry was written directly after a change request.
    -- Only the no-op entry proves that a provider read already saw the state.
    WHERE step = 'membership_second_subscription_cancel_no_op'
      AND info->>'reason' IN ('stripe_subscription_already_canceled',
                              'stripe_subscription_already_canceling')
),
jobs AS (
    SELECT id, metadata->'second_subscription_cancellation' AS job
    FROM app.orders WHERE metadata ? 'second_subscription_cancellation'
)
SELECT id::text AS order_ref, job->>'state' AS job_state,
       job->>'available_at' AS next_attempt_at, job->>'last_error' AS reason,
       job->>'trial_end' AS provider_trial_end_unix
FROM jobs
WHERE job->>'state' <> 'confirmed' OR job->>'operator_review_required' = 'true'
UNION ALL
SELECT r.order_ref, 'historical_check', NULL, 'no_verified_provider_readback', NULL
FROM refused r
WHERE r.order_ref IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.id::text = r.order_ref)
  AND NOT EXISTS (SELECT 1 FROM legacy_confirmed c WHERE c.order_ref = r.order_ref)
ORDER BY order_ref;

-- Paid courses with another paid order for the same user and course, and
-- evidence/fulfillment cases held for review. Counts identify candidates;
-- match the original Stripe payment before any correction.
SELECT o.id AS order_ref, o.status::text AS order_state,
       coalesce(o.metadata->'course_delivery_review'->>'reason',
                o.metadata->'one_off_refund_review'->>'reason',
                'multiple_paid_course_orders') AS reason
FROM app.orders o
WHERE o.metadata ?| ARRAY['course_delivery_review', 'one_off_refund_review']
   OR (o.order_type='one_off' AND o.status='paid' AND o.course_id IS NOT NULL
       AND EXISTS (SELECT 1 FROM app.orders other
                   WHERE other.id<>o.id AND other.user_id=o.user_id
                     AND other.course_id=o.course_id
                     AND other.order_type='one_off' AND other.status='paid'))
ORDER BY o.created_at, o.id;

-- These old ledger rows predate refund-ID reconciliation. Confirm the refund
-- in Stripe and the user's other course rights before changing access.
SELECT p.order_id AS order_ref, p.amount_cents AS recorded_refund_minor,
       p.currency, p.metadata->>'event' AS last_event
FROM app.payments p JOIN app.orders o ON o.id=p.order_id
WHERE p.provider='stripe' AND p.status='refunded'
  AND o.order_type IN ('one_off','bundle')
  AND p.metadata->>'terms_version' IS DISTINCT FROM 'one_off_refund_v1'
ORDER BY p.created_at;
ROLLBACK;
