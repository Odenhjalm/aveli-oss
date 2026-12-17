import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/home/data/home_entry_view_repository.dart';

void main() {
  test('parses one backend-owned blue Home Join Presence identity', () {
    final classroom = HomeEntryClassroom.fromJson({
      'classroom_id': 'classroom-1',
      'course_group_id': 'family-1',
      'title': 'Meditation',
      'visibility': 'visible',
      'order_index': 0,
      'authorized_course_count': 1,
      'notification_indicator': {
        'state': 'none',
        'count': 0,
        'reason_code': 'notification_indicator_none',
      },
      'join_presence': {
        'join_presence_id': 'join_presence:gathering-1',
        'gathering_id': 'gathering-1',
        'style': {'token': 'constellation.blue', 'semantic_color': 'blue'},
      },
      'action': {
        'type': 'open_classroom',
        'classroom_id': 'classroom-1',
        'route': '/classrooms/classroom-1',
      },
    });

    expect(classroom.joinPresence?.joinPresenceId, 'join_presence:gathering-1');
    expect(classroom.joinPresence?.gatheringId, 'gathering-1');
    expect(classroom.joinPresence?.semanticColor, 'blue');
  });

  test('rejects frontend-synthesized Home Join Presence identity', () {
    expect(
      () => HomeEntryJoinPresence.fromJson({
        'join_presence_id': 'join_presence:gathering-other',
        'gathering_id': 'gathering-1',
        'style': {'token': 'constellation.blue', 'semantic_color': 'blue'},
      }),
      throwsStateError,
    );
  });

  test('rejects green as a Join Presence semantic', () {
    expect(
      () => HomeEntryJoinPresence.fromJson({
        'join_presence_id': 'join_presence:gathering-1',
        'gathering_id': 'gathering-1',
        'style': {'token': 'constellation.green', 'semantic_color': 'green'},
      }),
      throwsStateError,
    );
  });

  test('parses available backend continue learning projection', () {
    final payload = HomeEntryViewPayload.fromJson(
      _entryViewJson(
        continueLearning: _availableContinueLearningJson(
          lessonId: 'canonical-last-lesson',
        ),
        ongoingLessonId: 'ongoing-next-lesson',
      ),
    );

    expect(payload.continueLearning.status, 'available');
    expect(payload.continueLearning.target?.courseId, 'canonical-course');
    expect(payload.continueLearning.target?.lessonId, 'canonical-last-lesson');
    expect(payload.continueLearning.resumeState?.kind, 'lesson_open');
    expect(payload.continueLearning.actionLessonId, 'canonical-last-lesson');
    expect(payload.ongoingCourses.single.nextLesson.id, 'ongoing-next-lesson');
  });

  test('parses none without deriving from ongoing next lesson', () {
    final payload = HomeEntryViewPayload.fromJson(
      _entryViewJson(
        continueLearning: _noneContinueLearningJson(),
        ongoingLessonId: 'ongoing-next-lesson',
      ),
    );

    expect(payload.continueLearning.status, 'none');
    expect(payload.continueLearning.target, isNull);
    expect(payload.continueLearning.actionLessonId, isNull);
    expect(payload.ongoingCourses.single.nextLesson.id, 'ongoing-next-lesson');
  });

  test('parses actionable none from backend CTA action', () {
    final payload = HomeEntryViewPayload.fromJson(
      _entryViewJson(
        continueLearning: _noneContinueLearningJson(
          label: 'Börja',
          enabled: true,
          action: const {'type': 'lesson', 'lesson_id': 'backend-start-lesson'},
        ),
        ongoingLessonId: 'ongoing-next-lesson',
      ),
    );

    expect(payload.continueLearning.status, 'none');
    expect(payload.continueLearning.target, isNull);
    expect(payload.continueLearning.cta.label, 'Börja');
    expect(payload.continueLearning.actionLessonId, 'backend-start-lesson');
    expect(payload.ongoingCourses.single.nextLesson.id, 'ongoing-next-lesson');
  });

  test('parses unavailable without deriving from ongoing next lesson', () {
    final payload = HomeEntryViewPayload.fromJson(
      _entryViewJson(
        continueLearning: _unavailableContinueLearningJson(),
        ongoingLessonId: 'ongoing-next-lesson',
      ),
    );

    expect(payload.continueLearning.status, 'unavailable');
    expect(payload.continueLearning.target, isNull);
    expect(payload.continueLearning.actionLessonId, isNull);
    expect(payload.ongoingCourses.single.nextLesson.id, 'ongoing-next-lesson');
  });

  test(
    'parses recovery-visible continue learning without opening blocked target',
    () {
      final payload = HomeEntryViewPayload.fromJson(
        _entryViewJson(
          continueLearning: _recoveryContinueLearningJson(),
          ongoingLessonId: 'ongoing-next-lesson',
        ),
      );

      expect(payload.continueLearning.status, 'recovery_available');
      expect(payload.continueLearning.target?.lessonId, 'blocked-last-lesson');
      expect(
        payload.continueLearning.recoveryTarget?.lessonId,
        'recovery-lesson',
      );
      expect(
        payload.continueLearning.resumeState?.kind,
        'progression_recovery',
      );
      expect(payload.continueLearning.cta.action, isNull);
      expect(
        payload.continueLearning.recoveryActionLessonId,
        'recovery-lesson',
      );
      expect(payload.continueLearning.actionLessonId, 'recovery-lesson');
      expect(
        payload.continueLearning.actionLessonId,
        isNot('blocked-last-lesson'),
      );
      expect(payload.continueLearning.shouldRenderCard, isTrue);
      expect(
        payload.ongoingCourses.single.nextLesson.id,
        'ongoing-next-lesson',
      );
    },
  );

  test('null backend action is non-actionable', () {
    final payload = HomeEntryViewPayload.fromJson(
      _entryViewJson(
        continueLearning: _availableContinueLearningJson(
          lessonId: 'canonical-last-lesson',
          action: null,
        ),
        ongoingLessonId: 'ongoing-next-lesson',
      ),
    );

    expect(payload.continueLearning.status, 'available');
    expect(payload.continueLearning.actionLessonId, isNull);
  });

  test('parses backend-authored celestial timeline', () {
    final payload = HomeEntryViewPayload.fromJson(
      _entryViewJson(
        continueLearning: _noneContinueLearningJson(),
        ongoingLessonId: 'ongoing-next-lesson',
        celestialTimeline: {
          'window_start_at': '2026-06-02T08:00:00Z',
          'window_end_at': '2026-07-02T08:00:00Z',
          'events': [
            {
              'event_id': 'next_lesson_release:course-1:lesson-2',
              'kind': 'next_lesson_release',
              'title': 'N\u00e4sta lektion',
              'subtitle': 'Lesson two · Moon Course',
              'occurs_at': '2026-06-04T08:00:00Z',
              'state': 'upcoming',
              'is_next': true,
              'course_id': 'course-1',
              'lesson_id': 'lesson-2',
              'course_title': 'Moon Course',
              'lesson_title': 'Lesson two',
              'unlock_at': '2026-06-04T08:00:00Z',
              'display_unlock_at': '2026-06-04T05:30:00Z',
              'event_type': 'next_lesson_release',
              'event_title': 'N\u00e4sta lektion',
              'event_description':
                  'Din n\u00e4sta lektion, Lesson two, \u00f6ppnas i Moon Course.',
            },
          ],
        },
      ),
    );

    expect(payload.celestialTimeline.events, hasLength(1));
    expect(payload.celestialTimeline.windowStartAt?.toUtc().year, 2026);
    final event = payload.celestialTimeline.events.single;
    expect(event.category, 'lesson_release');
    expect(event.kind, 'next_lesson_release');
    expect(event.isNext, isTrue);
    expect(event.style.token, 'constellation.purple');
    expect(event.countdown.mode, 'none');
    expect(event.action.type, 'open_lesson');
    expect(event.action.enabled, isFalse);
    expect(event.legacyLessonRelease, isTrue);
    expect(event.courseId, 'course-1');
    expect(event.lessonId, 'lesson-2');
    expect(event.courseTitle, 'Moon Course');
    expect(event.lessonTitle, 'Lesson two');
    expect(event.unlockAt?.toUtc().day, 4);
    expect(event.displayUnlockAt?.toUtc().hour, 5);
    expect(event.displayUnlockAt?.toUtc().minute, 30);
    expect(event.eventType, 'next_lesson_release');
    expect(event.eventTitle, 'N\u00e4sta lektion');
    expect(
      event.eventDescription,
      'Din n\u00e4sta lektion, Lesson two, \u00f6ppnas i Moon Course.',
    );
  });

  test('parses aligned celestial special offer without lesson fields', () {
    final payload = HomeEntryViewPayload.fromJson(
      _entryViewJson(
        continueLearning: _noneContinueLearningJson(),
        ongoingLessonId: 'ongoing-next-lesson',
        celestialTimeline: {
          'projection_version': 'home_constellation_v2',
          'generated_at': '2026-06-05T12:00:00Z',
          'window_start_at': '2026-06-02T08:00:00Z',
          'window_end_at': '2026-07-02T08:00:00Z',
          'density_policy_version': 'density_v1',
          'events': [
            {
              'event_id': 'special_offer:eligibility-1',
              'category': 'special_offer',
              'kind': 'intro_completion_special_offer',
              'source_authority': 'intro_transition_milestone',
              'source_id': 'eligibility-1',
              'title': 'Backend offer title',
              'subtitle': 'Backend offer subtitle',
              'description': 'Backend offer description',
              'occurs_at': '2026-06-05T12:00:00Z',
              'ends_at': '2026-06-12T12:00:00Z',
              'state': 'current',
              'is_next': true,
              'style': {
                'token': 'constellation.green',
                'semantic_color': 'green',
              },
              'countdown': {
                'mode': 'until_ends',
                'target_at': '2026-06-12T12:00:00Z',
                'text_id': 'countdown.special_offer.ends',
              },
              'action': {
                'type': 'open_special_offer',
                'enabled': true,
                'label_text_id': 'cta.special_offer.open',
                'label': 'Visa erbjudande',
                'target': {
                  'eligibility_id': 'eligibility-1',
                  'source_authority': 'intro_transition_milestone',
                  'course_group_id': 'family-1',
                  'premium_offer_family_binding_id': 'binding-1',
                  'special_offer_id': 'offer-1',
                },
              },
              'payload': {'display_priority': 10},
            },
          ],
        },
      ),
    );

    expect(
      payload.celestialTimeline.projectionVersion,
      'home_constellation_v2',
    );
    expect(payload.celestialTimeline.generatedAt?.toUtc().day, 5);
    expect(payload.celestialTimeline.densityPolicyVersion, 'density_v1');
    final event = payload.celestialTimeline.events.single;
    expect(event.category, 'special_offer');
    expect(event.kind, 'intro_completion_special_offer');
    expect(event.sourceAuthority, 'intro_transition_milestone');
    expect(event.sourceId, 'eligibility-1');
    expect(event.title, 'Backend offer title');
    expect(event.description, 'Backend offer description');
    expect(event.endsAt?.toUtc().day, 12);
    expect(event.style.token, 'constellation.green');
    expect(event.style.semanticColor, 'green');
    expect(event.countdown.mode, 'until_ends');
    expect(event.countdown.targetAt?.toUtc().day, 12);
    expect(event.countdown.textId, 'countdown.special_offer.ends');
    expect(event.action.type, 'open_special_offer');
    expect(event.action.enabled, isTrue);
    expect(event.action.labelTextId, 'cta.special_offer.open');
    expect(event.action.label, 'Visa erbjudande');
    expect(event.action.specialOfferId, 'offer-1');
    expect(
      event.action.specialOfferAuthorityContext?.eligibilityId,
      'eligibility-1',
    );
    expect(
      event.action.specialOfferAuthorityContext?.sourceAuthority,
      'intro_transition_milestone',
    );
    expect(
      event.action.specialOfferAuthorityContext?.courseGroupId,
      'family-1',
    );
    expect(
      event.action.specialOfferAuthorityContext?.premiumOfferFamilyBindingId,
      'binding-1',
    );
    expect(
      event.action.specialOfferAuthorityContext?.specialOfferId,
      'offer-1',
    );
    expect(event.payload['display_priority'], 10);
    expect(event.courseId, isNull);
    expect(event.lessonId, isNull);
    expect(event.legacyLessonRelease, isFalse);
  });

  test('parses backend-authored intro selection constellation event', () {
    final payload = HomeEntryViewPayload.fromJson(
      _entryViewJson(
        continueLearning: _noneContinueLearningJson(),
        ongoingLessonId: 'ongoing-next-lesson',
        celestialTimeline: {
          'projection_version': 'home_constellation_v2',
          'generated_at': '2026-06-05T12:00:00Z',
          'window_start_at': '2026-06-02T08:00:00Z',
          'window_end_at': '2026-07-02T08:00:00Z',
          'density_policy_version': 'density_v1',
          'events': [
            {
              'event_id': 'intro_selection_available',
              'category': 'lesson_release',
              'kind': 'intro_selection_available',
              'source_authority': 'intro_selection_state',
              'source_id': 'current_user',
              'title': 'V\u00e4lj en introduktionskurs',
              'description':
                  'I katalogen ser du alla som \u00e4r \u00f6ppna f\u00f6r dig.',
              'occurs_at': '2026-06-05T12:00:00Z',
              'state': 'current',
              'is_next': true,
              'style': {
                'token': 'constellation.purple',
                'semantic_color': 'purple',
              },
              'countdown': {'mode': 'none'},
              'action': {
                'type': 'open_intro_selection',
                'enabled': true,
                'label': 'V\u00e4lj en introduktionskurs',
                'target': {'route': '/course-intro-redirect'},
              },
              'payload': {
                'intro_selection': {
                  'selection_locked': false,
                  'eligible_course_count': 1,
                },
              },
            },
          ],
        },
      ),
    );

    final event = payload.celestialTimeline.events.single;
    expect(event.category, 'lesson_release');
    expect(event.kind, 'intro_selection_available');
    expect(event.sourceAuthority, 'intro_selection_state');
    expect(event.style.token, 'constellation.purple');
    expect(event.style.semanticColor, 'purple');
    expect(event.countdown.mode, 'none');
    expect(event.action.type, 'open_intro_selection');
    expect(event.action.enabled, isTrue);
    expect(event.action.labelTextId, isNull);
    expect(event.action.label, 'V\u00e4lj en introduktionskurs');
    expect(event.action.route, '/course-intro-redirect');
    expect(event.action.specialOfferId, isNull);
    expect(event.legacyLessonRelease, isFalse);
    expect(event.payload['intro_selection'], {
      'selection_locked': false,
      'eligible_course_count': 1,
    });
  });

  test('parses backend-authored intro explore intro-selection action', () {
    final payload = HomeEntryViewPayload.fromJson(
      _entryViewJson(
        continueLearning: _noneContinueLearningJson(),
        ongoingLessonId: 'ongoing-next-lesson',
        celestialTimeline: {
          'projection_version': 'home_constellation_v2',
          'generated_at': '2026-06-05T12:00:00Z',
          'window_start_at': '2026-06-02T08:00:00Z',
          'window_end_at': '2026-07-02T08:00:00Z',
          'density_policy_version': 'density_v2',
          'events': [
            {
              'event_id': 'intro_explore_recommendation',
              'category': 'lesson_release',
              'kind': 'intro_explore_recommendation',
              'source_authority': 'intro_selection_state',
              'source_id': 'intro_selection_state:explore',
              'title': 'Utforska vidare',
              'description': 'Det finns fler introduktionskurser att utforska.',
              'occurs_at': '2026-06-05T12:00:00Z',
              'state': 'current',
              'is_next': true,
              'style': {
                'token': 'constellation.purple',
                'semantic_color': 'purple',
              },
              'countdown': {'mode': 'none'},
              'action': {
                'type': 'open_intro_selection',
                'enabled': true,
                'label_text_id':
                    'home.intro_explore_recommendation.cta.open_intro_selection',
                'label': 'Välj nästa introduktionskurs',
                'target': {'route': '/course-intro-redirect'},
              },
              'payload': {
                'path': 'explore',
                'policy_version': 'intro_exploration_recommendation.v2',
                'eligible_course_count': 2,
                'selectable_course_count': 2,
              },
            },
          ],
        },
      ),
    );

    final event = payload.celestialTimeline.events.single;
    expect(event.kind, 'intro_explore_recommendation');
    expect(event.sourceAuthority, 'intro_selection_state');
    expect(event.courseId, isNull);
    expect(event.courseTitle, isNull);
    expect(event.subtitle, isNull);
    expect(event.action.type, 'open_intro_selection');
    expect(event.action.enabled, isTrue);
    expect(event.action.courseSlug, isNull);
    expect(event.action.route, '/course-intro-redirect');
    expect(event.action.specialOfferId, isNull);
    expect(event.payload['path'], 'explore');
  });

  test('does not infer aligned style or action from kind or title', () {
    final payload = HomeEntryViewPayload.fromJson(
      _entryViewJson(
        continueLearning: _noneContinueLearningJson(),
        ongoingLessonId: 'ongoing-next-lesson',
        celestialTimeline: {
          'window_start_at': '2026-06-02T08:00:00Z',
          'window_end_at': '2026-07-02T08:00:00Z',
          'events': [
            {
              'event_id': 'special_offer:eligibility-1',
              'category': 'special_offer',
              'kind': 'next_lesson_release',
              'title': 'Special Offer',
              'subtitle': null,
              'occurs_at': '2026-06-05T12:00:00Z',
              'state': 'current',
              'is_next': true,
              'lesson_id': 'lesson-2',
            },
          ],
        },
      ),
    );

    final event = payload.celestialTimeline.events.single;
    expect(event.category, 'special_offer');
    expect(event.kind, 'next_lesson_release');
    expect(event.style.token, 'constellation.unsupported');
    expect(event.action.type, 'none');
    expect(event.action.enabled, isFalse);
    expect(event.legacyLessonRelease, isFalse);
  });

  test('parses a canonical Live Classroom action target', () {
    final payload = HomeEntryViewPayload.fromJson(
      _entryViewJson(
        continueLearning: _noneContinueLearningJson(),
        ongoingLessonId: 'ongoing-next-lesson',
        celestialTimeline: {
          'window_start_at': '2026-07-14T00:00:00Z',
          'window_end_at': '2026-07-15T00:00:00Z',
          'events': [
            {
              'event_id': 'celestial_gathering:gathering-1',
              'category': 'live_event',
              'kind': 'live_session',
              'title': 'Live-samling',
              'subtitle': null,
              'occurs_at': '2026-07-14T17:00:00Z',
              'ends_at': '2026-07-14T18:00:00Z',
              'state': 'upcoming',
              'is_next': false,
              'action': {
                'type': 'open_live_event',
                'enabled': true,
                'label_text_id': null,
                'label': 'Gå till klassrummet',
                'target': {
                  'classroom_id': 'classroom-1',
                  'route': '/classrooms/classroom-1',
                },
              },
            },
          ],
        },
      ),
    );

    final action = payload.celestialTimeline.events.single.action;
    expect(action.type, 'open_live_event');
    expect(action.enabled, isTrue);
    expect(action.labelTextId, isNull);
    expect(action.label, 'Gå till klassrummet');
    expect(action.classroomId, 'classroom-1');
    expect(action.route, '/classrooms/classroom-1');
    expect(action.canonicalClassroomId, 'classroom-1');
  });

  test('rejects incomplete or mismatched Live Classroom action targets', () {
    HomeEntryCelestialAction action(Map<String, dynamic> target) {
      return HomeEntryCelestialAction(
        type: 'open_live_event',
        enabled: true,
        labelTextId: null,
        label: 'Gå till klassrummet',
        target: target,
      );
    }

    expect(action(const <String, dynamic>{}).canonicalClassroomId, isNull);
    expect(
      action(const <String, dynamic>{
        'classroom_id': 'classroom-1',
      }).canonicalClassroomId,
      isNull,
    );
    expect(
      action(const <String, dynamic>{
        'classroom_id': 'classroom-1',
        'route': '/classrooms/classroom-2',
      }).canonicalClassroomId,
      isNull,
    );
    expect(
      const HomeEntryCelestialAction(
        type: 'open_course_entry',
        enabled: true,
        labelTextId: null,
        label: 'Öppna',
        target: <String, dynamic>{
          'classroom_id': 'classroom-1',
          'route': '/classrooms/classroom-1',
        },
      ).canonicalClassroomId,
      isNull,
    );
  });

  test('parses backend-owned Home Classroom entries', () {
    final payload = HomeEntryViewPayload.fromJson(
      _entryViewJson(
        continueLearning: _noneContinueLearningJson(),
        ongoingLessonId: 'ongoing-next-lesson',
        classrooms: const [
          {
            'classroom_id': 'classroom-1',
            'course_group_id': 'family-1',
            'title': 'Course Family',
            'visibility': 'visible',
            'order_index': 0,
            'authorized_course_count': 2,
            'notification_indicator': {
              'state': 'none',
              'count': 0,
              'reason_code': 'notification_indicator_none',
            },
            'action': {
              'type': 'open_classroom',
              'classroom_id': 'classroom-1',
              'route': '/classrooms/classroom-1',
            },
          },
        ],
      ),
    );

    final classroom = payload.classrooms.single;
    expect(classroom.title, 'Course Family');
    expect(classroom.canOpen, isTrue);
    expect(classroom.notificationIndicator.hasIndicator, isFalse);
  });

  test('rejects Classroom internals inside Home Classroom entries', () {
    expect(
      () => HomeEntryViewPayload.fromJson(
        _entryViewJson(
          continueLearning: _noneContinueLearningJson(),
          ongoingLessonId: 'ongoing-next-lesson',
          classrooms: const [
            {
              'classroom_id': 'classroom-1',
              'course_group_id': 'family-1',
              'title': 'Course Family',
              'visibility': 'visible',
              'order_index': 0,
              'authorized_course_count': 2,
              'notification_indicator': {'state': 'none', 'count': 0},
              'action': {
                'type': 'open_classroom',
                'classroom_id': 'classroom-1',
                'route': '/classrooms/classroom-1',
              },
              'conversation': {'state': 'active'},
            },
          ],
        ),
      ),
      throwsStateError,
    );
  });
}

Map<String, dynamic> _entryViewJson({
  required Map<String, dynamic> continueLearning,
  required String ongoingLessonId,
  Map<String, dynamic>? celestialTimeline,
  List<Map<String, dynamic>> classrooms = const <Map<String, dynamic>>[],
}) {
  return {
    'continue_learning': continueLearning,
    if (celestialTimeline != null) 'celestial_timeline': celestialTimeline,
    'classrooms': classrooms,
    'ongoing_courses': [
      {
        'course_id': 'ongoing-course',
        'slug': 'ongoing-course',
        'title': 'Ongoing Course',
        'cover_media': {
          'media_id': null,
          'state': 'missing',
          'resolved_url': null,
        },
        'progress': {
          'state': 'in_progress',
          'completed_lesson_count': 1,
          'total_lesson_count': 3,
          'available_lesson_count': 3,
          'percent': 1 / 3,
          'last_activity_at': null,
        },
        'next_lesson': {
          'id': ongoingLessonId,
          'lesson_title': 'Ongoing Next Lesson',
          'position': 2,
        },
        'cta': {
          'type': 'continue',
          'label': 'Fortsätt',
          'enabled': true,
          'action': {'type': 'lesson', 'lesson_id': ongoingLessonId},
          'reason_code': null,
          'reason_text': null,
        },
        'status': {'eligibility': 'ongoing', 'reason_code': null},
      },
    ],
  };
}

Map<String, dynamic> _availableContinueLearningJson({
  required String lessonId,
  Object? action = const {
    'type': 'lesson',
    'lesson_id': 'canonical-last-lesson',
  },
}) {
  return {
    'status': 'available',
    'target': {
      'course_id': 'canonical-course',
      'lesson_id': lessonId,
      'course_title': 'Canonical Course',
      'lesson_title': 'Canonical Lesson',
    },
    'resume_state': {'kind': 'lesson_open', 'version': 'continue_learning_v1'},
    'cta': {
      'type': 'continue',
      'label': 'Fortsätt',
      'enabled': true,
      'action': action,
      'reason_code': null,
      'reason_text': null,
    },
    'recovery_target': null,
    'recovery_action': null,
    'reason_code': null,
    'reason_text': null,
  };
}

Map<String, dynamic> _recoveryContinueLearningJson() {
  return {
    'status': 'recovery_available',
    'target': {
      'course_id': 'canonical-course',
      'lesson_id': 'blocked-last-lesson',
      'course_title': 'Canonical Course',
      'lesson_title': 'Blocked Lesson',
    },
    'resume_state': {
      'kind': 'progression_recovery',
      'version': 'continue_learning_v1',
    },
    'cta': {
      'type': 'unavailable',
      'label': 'Fortsätt',
      'enabled': false,
      'action': null,
      'reason_code': 'completion_order_blocked',
      'reason_text': null,
    },
    'recovery_target': {
      'course_id': 'canonical-course',
      'lesson_id': 'recovery-lesson',
      'course_title': 'Canonical Course',
      'lesson_title': 'Recovery Lesson',
    },
    'recovery_action': {
      'type': 'continue',
      'label': 'Fortsätt',
      'enabled': true,
      'action': {'type': 'lesson', 'lesson_id': 'recovery-lesson'},
      'reason_code': null,
      'reason_text': null,
    },
    'reason_code': 'completion_order_blocked',
    'reason_text': null,
  };
}

Map<String, dynamic> _noneContinueLearningJson({
  String label = 'Fortsätt',
  bool enabled = false,
  Object? action,
}) {
  return {
    'status': 'none',
    'target': null,
    'resume_state': null,
    'cta': {
      'type': 'unavailable',
      'label': label,
      'enabled': enabled,
      'action': action,
      'reason_code': null,
      'reason_text': null,
    },
    'recovery_target': null,
    'recovery_action': null,
    'reason_code': null,
    'reason_text': null,
  };
}

Map<String, dynamic> _unavailableContinueLearningJson() {
  return {
    'status': 'unavailable',
    'target': null,
    'resume_state': null,
    'cta': {
      'type': 'unavailable',
      'label': 'Fortsätt',
      'enabled': false,
      'action': null,
      'reason_code': 'target_unavailable',
      'reason_text': null,
    },
    'recovery_target': null,
    'recovery_action': null,
    'reason_code': 'target_unavailable',
    'reason_text': null,
  };
}
