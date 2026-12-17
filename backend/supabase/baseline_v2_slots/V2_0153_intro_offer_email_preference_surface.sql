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
      'intro_offer_email',
      'teacher_offer_campaign'
    )
  );
