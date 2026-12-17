alter table app.teacher_offer_campaigns
  add column preview_sent_at timestamptz,
  add column content_updated_at timestamptz not null default now(),
  add column cancelled_by uuid,
  add column cancellation_reason text;

alter table app.teacher_offer_campaigns
  add constraint teacher_offer_campaigns_cancelled_by_fkey
    foreign key (cancelled_by) references app.auth_subjects (user_id),
  add constraint teacher_offer_campaigns_teacher_discard_audit_check
    check (
      (cancelled_by is null and cancellation_reason is null)
      or (
        lifecycle_status = 'cancelled'
        and cancelled_by is not null
        and cancellation_reason = 'teacher_discarded_draft'
      )
    );

create or replace function app.touch_teacher_offer_campaign_updated_at()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  new.updated_at := clock_timestamp();

  if row(
       new.letter_subject,
       new.letter_title,
       new.letter_heading,
       new.letter_body,
       new.letter_paragraph_secondary,
       new.letter_cta_label
     ) is distinct from row(
       old.letter_subject,
       old.letter_title,
       old.letter_heading,
       old.letter_body,
       old.letter_paragraph_secondary,
       old.letter_cta_label
     ) then
    new.content_updated_at := clock_timestamp();
  else
    new.content_updated_at := old.content_updated_at;
  end if;

  return new;
end;
$$;
