-- SELECT body for P02/P05's read interface. Deployment requires the approved source
-- relations; booking_adjustment is the P05 producer, never populated by the API.
-- Relation names are supplied only by the SQL composition root / isolated drill.
with payments as (
  select booking_id,seller,buyer,mode,charge_ref,currency,evidence_ref,verified_at,amount_ore
  from {ledger}
  where kind='payment_verified' and booking_id is not null
)
select booking_id,seller,buyer,mode,(verified_at at time zone 'Europe/Stockholm')::date as booked_on,
       'payment'::text as event_kind,amount_ore,null::bigint as fee_ore,null::bigint as tax_ore,
       currency,evidence_ref
from payments
union all
select p.booking_id,p.seller,p.buyer,a.mode,a.booked_on,a.event_kind,a.amount_ore,a.fee_ore,a.tax_ore,
       p.currency,a.evidence_ref
from {adjustments} a left join payments p
  on (a.booking_id,a.mode,a.charge_ref,a.payment_evidence_ref) =
     (p.booking_id,p.mode,p.charge_ref,p.evidence_ref)
