alter table app.dpp_evidence_repairs
  alter column round_id drop not null,
  alter column pin_id drop not null,
  add column attempt_id uuid references app.assessment_attempts(id),
  add constraint dpp_evidence_repairs_anchor_check check(
    (round_id is not null and pin_id is not null and attempt_id is null)
    or (round_id is null and pin_id is null and pass_binding_id is null
        and receipt_id is null and attempt_id is not null));

create index dpp_evidence_repairs_attempt_idx
  on app.dpp_evidence_repairs(attempt_id) where attempt_id is not null;
