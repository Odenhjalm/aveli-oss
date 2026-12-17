alter type app.media_purpose add value if not exists 'classroom_course_material';

create table if not exists app.classroom_course_materials (
  id uuid not null default gen_random_uuid(),
  classroom_id uuid not null,
  material_status text not null default 'active',
  created_by_subject_id uuid not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint classroom_course_materials_pkey primary key (id),

  constraint classroom_course_materials_id_classroom_key
    unique (id, classroom_id),

  constraint classroom_course_materials_classroom_id_fkey
    foreign key (classroom_id)
    references app.classrooms (id)
    on delete cascade,

  constraint classroom_course_materials_created_by_subject_id_fkey
    foreign key (created_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint classroom_course_materials_status_check
    check (material_status in ('active', 'archived'))
);

create table if not exists app.classroom_course_material_versions (
  id uuid not null default gen_random_uuid(),
  material_id uuid not null,
  classroom_id uuid not null,
  material_version bigint not null,
  title text not null,
  description text,
  group_label text,
  display_order integer not null default 0,
  visibility text not null default 'visible',
  publication_status text not null default 'published',
  material_source text not null default 'teacher_media_asset',
  media_asset_id uuid not null,
  published_by_subject_id uuid not null,
  published_at timestamptz not null default now(),
  created_at timestamptz not null default now(),

  constraint classroom_course_material_versions_pkey primary key (id),

  constraint classroom_course_material_versions_material_version_key
    unique (material_id, material_version),

  constraint classroom_course_material_versions_material_id_id_key
    unique (material_id, id),

  constraint classroom_course_material_versions_material_classroom_fkey
    foreign key (material_id, classroom_id)
    references app.classroom_course_materials (id, classroom_id)
    on delete cascade,

  constraint classroom_course_material_versions_media_asset_id_fkey
    foreign key (media_asset_id)
    references app.media_assets (id)
    on delete restrict,

  constraint classroom_course_material_versions_published_by_subject_id_fkey
    foreign key (published_by_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint classroom_course_material_versions_version_check
    check (material_version > 0),

  constraint classroom_course_material_versions_display_order_check
    check (display_order >= 0),

  constraint classroom_course_material_versions_visibility_check
    check (visibility in ('visible', 'hidden')),

  constraint classroom_course_material_versions_publication_status_check
    check (publication_status = 'published'),

  constraint classroom_course_material_versions_material_source_check
    check (material_source = 'teacher_media_asset'),

  constraint classroom_course_material_versions_title_check
    check (length(btrim(title)) >= 1 and length(title) <= 200),

  constraint classroom_course_material_versions_description_check
    check (
      description is null
      or (length(btrim(description)) >= 1 and length(description) <= 2000)
    ),

  constraint classroom_course_material_versions_group_label_check
    check (
      group_label is null
      or (length(btrim(group_label)) >= 1 and length(group_label) <= 128)
    )
);

create table if not exists app.classroom_course_material_read_states (
  material_id uuid not null,
  version_id uuid not null,
  subject_id uuid not null,
  opened_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint classroom_course_material_read_states_pkey
    primary key (version_id, subject_id),

  constraint classroom_course_material_read_states_material_version_key
    unique (material_id, version_id, subject_id),

  constraint classroom_course_material_read_states_version_fkey
    foreign key (material_id, version_id)
    references app.classroom_course_material_versions (material_id, id)
    on delete cascade,

  constraint classroom_course_material_read_states_subject_id_fkey
    foreign key (subject_id)
    references app.auth_subjects (user_id)
    on delete restrict
);

create index if not exists classroom_course_materials_classroom_status_idx
  on app.classroom_course_materials (classroom_id, material_status, updated_at desc);

create index if not exists classroom_course_material_versions_current_idx
  on app.classroom_course_material_versions (
    classroom_id,
    material_id,
    material_version desc,
    published_at desc
  );

create index if not exists classroom_course_material_versions_visible_order_idx
  on app.classroom_course_material_versions (
    classroom_id,
    visibility,
    publication_status,
    display_order,
    published_at desc
  );

create index if not exists classroom_course_material_versions_media_asset_idx
  on app.classroom_course_material_versions (media_asset_id);

create index if not exists classroom_course_material_read_states_subject_idx
  on app.classroom_course_material_read_states (subject_id, version_id);

comment on table app.classroom_course_materials is
  'Canonical teacher-published Classroom Course Material identity. Course Family scoped; not Lesson material.';

comment on table app.classroom_course_material_versions is
  'Append-only effective versions for teacher-published Classroom Course Material. Download-only; no inline rendering authority.';

comment on table app.classroom_course_material_read_states is
  'Per-user Classroom Course Material opened state. A backend-authorized download initiation is the canonical opened event.';
