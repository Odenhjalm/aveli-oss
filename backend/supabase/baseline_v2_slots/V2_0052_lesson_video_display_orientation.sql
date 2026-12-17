create type app.lesson_video_display_orientation as enum (
  'landscape',
  'portrait'
);

alter table app.lesson_media
  add column display_orientation app.lesson_video_display_orientation
    not null default 'landscape';

comment on type app.lesson_video_display_orientation is
  'Closed enum for backend-owned lesson video placement render orientation.';

comment on column app.lesson_media.display_orientation is
  'Canonical backend-owned lesson video placement render orientation. Serialized only for video placement surfaces as sibling metadata outside the governed media object.';
