alter table app.notification_preferences
  drop constraint if exists notification_preferences_type_check;

alter table app.notification_preferences
  add constraint notification_preferences_type_check
  check (type in ('lesson_drip', 'purchase', 'message', 'course_withdrawn'));

comment on constraint notification_preferences_type_check on app.notification_preferences is
  'Backend-supported notification preference types, including intro course withdrawal.';
