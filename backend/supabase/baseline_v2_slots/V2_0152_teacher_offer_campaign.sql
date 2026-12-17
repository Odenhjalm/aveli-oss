create table if not exists app.teacher_offer_campaigns (
  id uuid not null default gen_random_uuid(),
  teacher_id uuid not null,
  special_offer_id uuid not null,

  starts_at timestamptz not null,
  ends_at timestamptz not null,

  audience_kind text not null default 'all_members',

  letter_subject text not null,
  letter_title text not null,
  letter_heading text not null,
  letter_body text not null,
  letter_paragraph_secondary text not null,
  letter_cta_label text not null,

  lifecycle_status text not null default 'draft',

  audience_total integer not null default 0,
  audience_suppressed_ownership integer not null default 0,
  audience_reachable integer not null default 0,
  audience_resolved_at timestamptz,

  dispatched_at timestamptz,
  elapsed_at timestamptz,
  cancelled_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint teacher_offer_campaigns_pkey primary key (id),

  constraint teacher_offer_campaigns_teacher_id_fkey
    foreign key (teacher_id) references app.auth_subjects (user_id),

  constraint teacher_offer_campaigns_special_offer_id_fkey
    foreign key (special_offer_id) references app.special_offers (id),

  constraint teacher_offer_campaigns_audience_kind_check
    check (audience_kind in ('all_members', 'own_learners')),

  constraint teacher_offer_campaigns_lifecycle_status_check
    check (
      lifecycle_status in ('draft', 'sending', 'sent', 'elapsed', 'cancelled')
    ),

  constraint teacher_offer_campaigns_window_order_check
    check (ends_at > starts_at),

  constraint teacher_offer_campaigns_letter_not_blank_check
    check (
      btrim(letter_subject) <> ''
      and btrim(letter_title) <> ''
      and btrim(letter_heading) <> ''
      and btrim(letter_body) <> ''
      and btrim(letter_paragraph_secondary) <> ''
      and btrim(letter_cta_label) <> ''
    ),

  constraint teacher_offer_campaigns_counts_non_negative_check
    check (
      audience_total >= 0
      and audience_suppressed_ownership >= 0
      and audience_reachable >= 0
    ),

  constraint teacher_offer_campaigns_counts_sum_check
    check (audience_suppressed_ownership + audience_reachable <= audience_total)
);

create unique index if not exists teacher_offer_campaigns_one_live_per_offer_idx
  on app.teacher_offer_campaigns (special_offer_id)
  where lifecycle_status in ('draft', 'sending', 'sent');

create index if not exists teacher_offer_campaigns_teacher_recent_idx
  on app.teacher_offer_campaigns (teacher_id, created_at desc);

create index if not exists teacher_offer_campaigns_elapse_sweep_idx
  on app.teacher_offer_campaigns (ends_at)
  where lifecycle_status in ('draft', 'sending', 'sent');

create or replace function app.touch_teacher_offer_campaign_updated_at()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  new.updated_at := now();
  return new;
end;
$$;

drop trigger if exists teacher_offer_campaigns_touch_updated_at
  on app.teacher_offer_campaigns;

create trigger teacher_offer_campaigns_touch_updated_at
before update
on app.teacher_offer_campaigns
for each row
execute function app.touch_teacher_offer_campaign_updated_at();

create table if not exists app.teacher_offer_campaign_recipients (
  id uuid not null default gen_random_uuid(),
  campaign_id uuid not null,
  user_id uuid not null,

  outcome text not null,
  outcome_reason text,
  outcome_at timestamptz not null default now(),

  notification_id uuid,

  created_at timestamptz not null default now(),

  constraint teacher_offer_campaign_recipients_pkey primary key (id),

  constraint teacher_offer_campaign_recipients_campaign_fkey
    foreign key (campaign_id)
    references app.teacher_offer_campaigns (id)
    on delete cascade,

  constraint teacher_offer_campaign_recipients_user_fkey
    foreign key (user_id) references app.auth_subjects (user_id),

  constraint teacher_offer_campaign_recipients_notification_fkey
    foreign key (notification_id) references app.notifications (id),

  constraint teacher_offer_campaign_recipients_unique_member
    unique (campaign_id, user_id),

  constraint teacher_offer_campaign_recipients_outcome_check
    check (
      outcome in (
        'queued',
        'suppressed_ownership',
        'suppressed_consent',
        'no_email'
      )
    ),

  constraint teacher_offer_campaign_recipients_notification_scope_check
    check (outcome = 'queued' or notification_id is null)
);

create index if not exists teacher_offer_campaign_recipients_campaign_idx
  on app.teacher_offer_campaign_recipients (campaign_id, outcome);

create index if not exists teacher_offer_campaign_recipients_member_recent_idx
  on app.teacher_offer_campaign_recipients (user_id, outcome_at desc);

create or replace function app.teacher_offer_campaign_families(
  p_special_offer_id uuid
)
returns table (course_group_id uuid)
language sql
stable
as $$
  select distinct c.course_group_id
    from app.special_offer_courses as soc
    join app.courses as c
      on c.id = soc.course_id
   where soc.special_offer_id = p_special_offer_id
     and c.course_group_id is not null
$$;

create or replace function app.teacher_offer_campaign_suppression(
  p_user_id uuid,
  p_special_offer_id uuid
)
returns table (
  suppressed boolean,
  reason text
)
language sql
stable
as $$
  select
    case
      when p_user_id is null or p_special_offer_id is null then true
      when not exists (
        select 1
          from app.teacher_offer_campaign_families(p_special_offer_id)
      ) then true
      when exists (
        select 1
          from app.teacher_offer_campaign_families(p_special_offer_id) as f
          cross join lateral app.intro_offer_ownership_suppression(
            p_user_id,
            f.course_group_id
          ) as s
         where s.suppressed
      ) then true
      else false
    end as suppressed,
    case
      when p_user_id is null or p_special_offer_id is null
        then 'undeterminable_missing_input'
      when not exists (
        select 1
          from app.teacher_offer_campaign_families(p_special_offer_id)
      ) then 'undeterminable_package_without_family'
      when exists (
        select 1
          from app.teacher_offer_campaign_families(p_special_offer_id) as f
          cross join lateral app.intro_offer_ownership_suppression(
            p_user_id,
            f.course_group_id
          ) as s
         where s.suppressed
      ) then 'owns_in_package_family'
      else 'no_owned_paid_course'
    end as reason
$$;

create or replace function app.member_campaign_reach(
  p_user_id uuid,
  p_since timestamptz
)
returns table (
  campaign_id uuid,
  teacher_id uuid,
  special_offer_id uuid,
  reached_at timestamptz
)
language sql
stable
as $$
  select r.campaign_id,
         c.teacher_id,
         c.special_offer_id,
         r.outcome_at
    from app.teacher_offer_campaign_recipients as r
    join app.teacher_offer_campaigns as c
      on c.id = r.campaign_id
   where r.user_id = p_user_id
     and r.outcome = 'queued'
     and (p_since is null or r.outcome_at >= p_since)
   order by r.outcome_at desc
$$;

alter table app.notification_preferences
  drop constraint if exists notification_preferences_type_check;

alter table app.notification_preferences
  add constraint notification_preferences_type_check
  check (
    type in (
      'lesson_drip',
      'purchase',
      'message',
      'course_withdrawn',
      'classroom_teacher_intent',
      'live_lesson_email',
      'teacher_offer_campaign'
    )
  );
