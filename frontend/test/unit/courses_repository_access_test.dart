import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/courses/data/lesson_view_surface.dart';

void main() {
  setUp(() {
    AveliObservability.resetForTesting();
  });

  group('CourseSummary.fromResponse', () {
    test('preserves the backend-authored cover object', () {
      final summary = CourseSummary.fromResponse(_coursePayload());

      expect(summary.cover, isNotNull);
      expect(summary.cover!.mediaId, 'media-1');
      expect(
        summary.cover!.resolvedUrl,
        '/api/files/public-media/course-cover.png',
      );
    });

    test('accepts canonical null cover without fallback authority', () {
      final summary = CourseSummary.fromResponse(
        _coursePayload(cover: null, coverMediaId: 'media-1'),
      );

      expect(summary.coverMediaId, 'media-1');
      expect(summary.cover, isNull);
    });

    test('rejects placeholder cover objects', () {
      expect(
        () => CourseSummary.fromResponse(
          _coursePayload(
            cover: const {
              'media_id': 'media-1',
              'state': 'uploaded',
              'resolved_url': null,
            },
          ),
        ),
        throwsStateError,
      );
    });

    test('ignores render-neutral alternate cover sibling fields', () {
      final summary = CourseSummary.fromResponse(
        _coursePayload(
          cover: null,
          extra: const {
            'resolved_cover_url': 'https://cdn.test/legacy-cover.jpg',
          },
        ),
      );

      expect(summary.cover, isNull);
      expect(summary.coverMediaId, 'media-1');
    });

    test(
      'preserves backend intro authority fields without local derivation',
      () {
        final sellablePositionZero = CourseSummary.fromResponse(
          _coursePayload(
            priceCents: 9900,
            groupPosition: 0,
            requiredEnrollmentSource: 'purchase',
            enrollable: false,
            purchasable: true,
          ),
        );
        final freeNonZero = CourseSummary.fromResponse(
          _coursePayload(
            priceCents: 0,
            groupPosition: 2,
            requiredEnrollmentSource: 'intro',
            enrollable: true,
            purchasable: false,
          ),
        );

        expect(sellablePositionZero.requiredEnrollmentSource, 'purchase');
        expect(sellablePositionZero.enrollable, isFalse);
        expect(sellablePositionZero.purchasable, isTrue);
        expect(freeNonZero.requiredEnrollmentSource, 'intro');
        expect(freeNonZero.enrollable, isTrue);
        expect(freeNonZero.purchasable, isFalse);
      },
    );

    test('maps backend description and intro source classifier', () {
      final intro = CourseSummary.fromResponse(
        _coursePayload(
          description: 'Backend list description',
          requiredEnrollmentSource: 'intro',
        ),
      );
      final legacyFree = CourseSummary.fromResponse(
        _coursePayload(
          priceCents: null,
          requiredEnrollmentSource: 'intro_enrollment',
        ),
      );

      expect(intro.description, 'Backend list description');
      expect(intro.isIntroCourse, isTrue);
      expect(legacyFree.isIntroCourse, isFalse);
    });

    test('ignores render-neutral progression sibling fields', () {
      final summary = CourseSummary.fromResponse(
        _coursePayload(extra: const {'step': 'intro'}),
      );

      expect(summary.groupPosition, 0);
      expect(summary.isIntroCourse, isTrue);
    });

    test('preserves backend-authored teacher identity', () {
      final summary = CourseSummary.fromResponse(_coursePayload());

      expect(summary.teacher, isNotNull);
      expect(summary.teacher!.userId, 'teacher-1');
      expect(summary.teacher!.displayName, 'Aveli Teacher');
    });

    test('preserves canonical backend-authored family identity', () {
      final summary = CourseSummary.fromResponse(
        _coursePayload(
          title: 'Intro: fel titel som inte ska visas som familj',
          familyName: 'Familjens riktiga namn',
        ),
      );

      expect(summary.family, isNotNull);
      expect(summary.family!.id, summary.courseGroupId);
      expect(summary.family!.name, 'Familjens riktiga namn');
      expect(summary.title, 'Intro: fel titel som inte ska visas som familj');
    });

    test(
      'rejects alternate teacher fields without canonical teacher object',
      () {
        final payload = _coursePayload(
          extra: const {'teacher_display_name': 'Aveli Teacher'},
        )..remove('teacher');

        expect(() => CourseSummary.fromResponse(payload), throwsStateError);
      },
    );

    test(
      'ignores render-neutral cover metadata when canonical fields exist',
      () {
        final summary = CourseSummary.fromResponse(
          _coursePayload(
            cover: const {
              'media_id': 'media-1',
              'state': 'ready',
              'resolved_url': '/api/files/public-media/course-cover.png',
              'playback_object_path': 'media/derived/cover/course.jpg',
            },
          ),
        );

        expect(summary.cover?.mediaId, 'media-1');
        expect(
          summary.cover?.resolvedUrl,
          '/api/files/public-media/course-cover.png',
        );
      },
    );
  });

  group('CoursesRepository course cover reads', () {
    test('fetchPublishedCourses maps canonical cover from /courses', () async {
      final adapter = _RecordingAdapter((options) {
        if (options.path == '/courses') {
          expect(options.queryParameters, isEmpty);
          return _jsonResponse(
            statusCode: 200,
            body: {
              'items': [_coursePayload()],
            },
          );
        }
        return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
      });
      final repo = _repository(adapter);

      final courses = await repo.fetchPublishedCourses();

      expect(courses, hasLength(1));
      expect(courses.single.cover?.mediaId, 'media-1');
      expect(
        courses.single.cover?.resolvedUrl,
        '/api/files/public-media/course-cover.png',
      );
      expect(adapter.requestsFor('/courses'), hasLength(1));
    });

    test(
      'fetchPublishedCourses maps 200 payloads with render-neutral metadata',
      () async {
        final adapter = _RecordingAdapter((options) {
          if (options.path == '/courses') {
            expect(options.queryParameters, isEmpty);
            return _jsonResponse(
              statusCode: 200,
              body: {
                'items': [
                  _coursePayload(
                    cover: const {
                      'media_id': 'media-1',
                      'state': 'ready',
                      'resolved_url':
                          '/api/files/public-media/course-cover.png',
                      'playback_object_path': 'media/derived/cover/course.jpg',
                    },
                    extra: const {
                      'resolved_cover_url': 'https://cdn.test/legacy-cover.jpg',
                      'step': 'intro',
                    },
                  ),
                ],
              },
            );
          }
          return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
        });
        final repo = _repository(adapter);

        final courses = await repo.fetchPublishedCourses();

        expect(courses, hasLength(1));
        expect(courses.single.cover?.mediaId, 'media-1');
        expect(courses.single.groupPosition, 0);
        expect(adapter.requestsFor('/courses'), hasLength(1));
      },
    );

    test(
      'fetchPublishedCourses keeps payload contract failures out of transport errors',
      () async {
        final adapter = _RecordingAdapter((options) {
          if (options.path == '/courses') {
            expect(options.queryParameters, isEmpty);
            return _jsonResponse(
              statusCode: 200,
              body: {
                'items': [_coursePayload()..remove('course_group_id')],
              },
            );
          }
          return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
        });
        final repo = _repository(adapter);

        await expectLater(repo.fetchPublishedCourses(), throwsStateError);
        expect(adapter.requestsFor('/courses'), hasLength(1));
      },
    );

    test('myEnrolledCourses maps canonical cover from /courses/me', () async {
      final adapter = _RecordingAdapter((options) {
        if (options.path == '/courses/me') {
          return _jsonResponse(
            statusCode: 200,
            body: {
              'items': [_coursePayload()],
            },
          );
        }
        return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
      });
      final repo = _repository(adapter);

      final courses = await repo.myEnrolledCourses();

      expect(courses, hasLength(1));
      expect(courses.single.cover?.mediaId, 'media-1');
      expect(
        courses.single.cover?.resolvedUrl,
        '/api/files/public-media/course-cover.png',
      );
      expect(adapter.requestsFor('/courses/me'), hasLength(1));
    });
  });

  group('CoursesRepository.fetchIntroSelectionState', () {
    test('calls canonical intro selection route and preserves order', () async {
      final adapter = _RecordingAdapter((options) {
        if (options.path == '/courses/intro-selection') {
          return _jsonResponse(
            statusCode: 200,
            body: _introSelectionPayload(
              eligibleCourses: [
                _coursePayload(slug: 'second-intro', title: 'Second Intro'),
                _coursePayload(slug: 'first-intro', title: 'First Intro'),
              ],
            ),
          );
        }
        return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
      });
      final repo = _repository(adapter);

      final state = await repo.fetchIntroSelectionState();

      expect(state.selectionLocked, isFalse);
      expect(state.selectionLockReason, isNull);
      expect(
        state.eligibleCourses.map((course) => course.slug),
        orderedEquals(['second-intro', 'first-intro']),
      );
      expect(state.recoveryAction, isNull);
      expect(adapter.requestsFor('/courses/intro-selection'), hasLength(1));
    });

    test('parses backend-authored recovery action', () async {
      final adapter = _RecordingAdapter((options) {
        if (options.path == '/courses/intro-selection') {
          return _jsonResponse(
            statusCode: 200,
            body: _introSelectionPayload(
              selectionLocked: true,
              selectionLockReason: 'incomplete_lesson_completion',
              eligibleCourses: const [],
              recoveryAction: const {
                'type': 'open_lesson',
                'enabled': true,
                'label': 'Fortsätt till öppen lektion',
                'course_id': 'course-1',
                'course_slug': 'intro-1',
                'lesson_id': 'lesson-1',
              },
            ),
          );
        }
        return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
      });
      final repo = _repository(adapter);

      final state = await repo.fetchIntroSelectionState();

      expect(state.selectionLocked, isTrue);
      expect(state.selectionLockReason, 'incomplete_lesson_completion');
      expect(state.eligibleCourses, isEmpty);
      expect(state.recoveryAction?.type, 'open_lesson');
      expect(state.recoveryAction?.enabled, isTrue);
      expect(state.recoveryAction?.label, 'Fortsätt till öppen lektion');
      expect(state.recoveryAction?.courseId, 'course-1');
      expect(state.recoveryAction?.courseSlug, 'intro-1');
      expect(state.recoveryAction?.lessonId, 'lesson-1');
      expect(state.recoveryAction?.isEnabledLessonAction, isTrue);
    });
  });

  group('CoursesRepository.fetchCourseState', () {
    test('maps canonical enrollment-backed access state', () async {
      const nextUnlockAt = '2024-01-17T12:00:00Z';
      final adapter = _RecordingAdapter((options) {
        if (options.path == '/courses/course-1/access') {
          return _jsonResponse(
            statusCode: 200,
            body: _accessPayload(nextUnlockAt: nextUnlockAt),
          );
        }
        return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
      });
      final repo = _repository(adapter);

      final state = await repo.fetchCourseState('course-1');

      expect(state.courseId, 'course-1');
      expect(state.groupPosition, 0);
      expect(state.requiredEnrollmentSource, 'purchase');
      expect(state.enrollable, isFalse);
      expect(state.purchasable, isTrue);
      expect(state.isIntroCourse, isFalse);
      expect(state.selectionLocked, isFalse);
      expect(state.canAccess, isTrue);
      expect(state.nextUnlockAt, DateTime.parse(nextUnlockAt));
      expect(state.enrollment!.source, 'purchase');
      expect(state.enrollment!.unlockPosition, 1);
      expect(adapter.requestsFor('/courses/course-1/access'), hasLength(1));
    });

    test('maps absent enrollment without fallback access authority', () async {
      final adapter = _RecordingAdapter((options) {
        if (options.path == '/courses/course-2/access') {
          return _jsonResponse(
            statusCode: 200,
            body: _accessPayload(
              courseId: 'course-2',
              enrollment: null,
              requiredEnrollmentSource: 'purchase',
              canAccess: false,
            ),
          );
        }
        return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
      });
      final repo = _repository(adapter);

      final state = await repo.fetchCourseState('course-2');

      expect(state.courseId, 'course-2');
      expect(state.requiredEnrollmentSource, 'purchase');
      expect(state.enrollable, isFalse);
      expect(state.purchasable, isTrue);
      expect(state.isIntroCourse, isFalse);
      expect(state.selectionLocked, isFalse);
      expect(state.canAccess, isFalse);
      expect(state.enrollment, isNull);
      expect(adapter.requestsFor('/courses/course-2/access'), hasLength(1));
    });

    test('uses backend can_access even when enrollment exists', () async {
      final adapter = _RecordingAdapter((options) {
        if (options.path == '/courses/course-3/access') {
          return _jsonResponse(
            statusCode: 200,
            body: _accessPayload(
              courseId: 'course-3',
              requiredEnrollmentSource: 'intro',
              enrollable: true,
              purchasable: false,
              isIntroCourse: true,
              canAccess: false,
              enrollment: _enrollmentPayload(source: 'intro'),
            ),
          );
        }
        return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
      });
      final repo = _repository(adapter);

      final state = await repo.fetchCourseState('course-3');

      expect(state.enrollment, isNotNull);
      expect(state.enrollment!.source, 'intro');
      expect(state.isIntroCourse, isTrue);
      expect(state.selectionLocked, isFalse);
      expect(state.canAccess, isFalse);
    });

    test('maps intro classification and selection lock fields', () async {
      final adapter = _RecordingAdapter((options) {
        if (options.path == '/courses/course-4/access') {
          return _jsonResponse(
            statusCode: 200,
            body: _accessPayload(
              courseId: 'course-4',
              requiredEnrollmentSource: 'intro',
              enrollable: true,
              purchasable: false,
              isIntroCourse: true,
              selectionLocked: true,
              canAccess: false,
              enrollment: null,
            ),
          );
        }
        return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
      });
      final repo = _repository(adapter);

      final state = await repo.fetchCourseState('course-4');

      expect(state.isIntroCourse, isTrue);
      expect(state.selectionLocked, isTrue);
      expect(state.canAccess, isFalse);
    });

    test('rejects legacy step progression field', () {
      expect(
        () => CourseAccessData.fromResponse(
          _accessPayload(extra: const {'step': 'intro'}),
        ),
        throwsStateError,
      );
    });
  });

  group('CoursesRepository.fetchCourseDetailBySlug', () {
    test('maps canonical detail preserving backend lesson order', () async {
      const slug = 'aveli-course';
      final adapter = _RecordingAdapter((options) {
        if (options.path == '/courses/by-slug/$slug') {
          return _jsonResponse(
            statusCode: 200,
            body: {
              'course': _coursePayload(slug: slug),
              'lessons': [
                {'id': 'lesson-2', 'lesson_title': 'Second', 'position': 2},
                {'id': 'lesson-1', 'lesson_title': 'First', 'position': 1},
              ],
              'description': 'Backend-authored course description',
            },
          );
        }
        return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
      });
      final repo = _repository(adapter);

      final detail = await repo.fetchCourseDetailBySlug(slug);

      expect(detail.course.slug, slug);
      expect(detail.course.teacher?.displayName, 'Aveli Teacher');
      expect(detail.description, 'Backend-authored course description');
      expect(
        detail.lessons.map((lesson) => lesson.lessonTitle),
        orderedEquals(['Second', 'First']),
      );
      expect(adapter.requestsFor('/courses/by-slug/$slug'), hasLength(1));
      expect(adapter.requestsFor('/courses/course-1/access'), isEmpty);
    });

    test(
      'maps legacy English course-not-found detail to Swedish failure',
      () async {
        const slug = 'missing-course';
        final adapter = _RecordingAdapter((options) {
          if (options.path == '/courses/by-slug/$slug') {
            return _jsonResponse(
              statusCode: 404,
              body: {'detail': 'Course not found'},
            );
          }
          return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
        });
        final repo = _repository(adapter);

        await expectLater(
          repo.fetchCourseDetailBySlug(slug),
          throwsA(
            isA<AppFailure>().having(
              (failure) => failure.message,
              'message',
              'Kursen kunde inte hittas.',
            ),
          ),
        );
        expect(adapter.requestsFor('/courses/by-slug/$slug'), hasLength(1));
      },
    );

    test(
      'detail ignores render-neutral alternate cover sibling fields',
      () async {
        const slug = 'legacy-course';
        final adapter = _RecordingAdapter((options) {
          if (options.path == '/courses/by-slug/$slug') {
            return _jsonResponse(
              statusCode: 200,
              body: {
                'course': _coursePayload(
                  slug: slug,
                  cover: null,
                  extra: const {
                    'resolved_cover_url': 'https://cdn.test/legacy-cover.jpg',
                  },
                ),
                'lessons': const [],
                'description': null,
              },
            );
          }
          return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
        });
        final repo = _repository(adapter);

        final detail = await repo.fetchCourseDetailBySlug(slug);

        expect(detail.course.slug, slug);
        expect(detail.course.cover, isNull);
        expect(adapter.requestsFor('/courses/by-slug/$slug'), hasLength(1));
      },
    );
  });

  group('CoursesRepository.fetchCourseEntryView', () {
    test(
      'maps separate lesson continuation and intro selection actions',
      () async {
        final adapter = _RecordingAdapter((options) {
          return _jsonResponse(
            statusCode: 200,
            body: _entryViewPayload(
              cta: {
                ..._defaultEntryCta,
                'secondary': {
                  'text_id': 'course.cta.ended',
                  'enabled': true,
                  'action': {'type': 'open_intro_selection'},
                },
              },
            ),
          );
        });
        final view = await _repository(
          adapter,
        ).fetchCourseEntryView('aveli-course');

        expect(view.cta.actionType, 'lesson');
        expect(view.cta.action?['lesson_id'], 'lesson-1');
        expect(view.cta.secondary?.textId, 'course.cta.ended');
        expect(view.cta.secondary?.enabled, isTrue);
        expect(view.cta.secondary?.actionType, 'open_intro_selection');
      },
    );

    for (final includeSecondary in [false, true]) {
      test('accepts ${includeSecondary ? 'null' : 'absent'} secondary CTA', () {
        final cta = CourseEntryCtaData.fromResponse({
          ..._defaultEntryCta,
          if (includeSecondary) 'secondary': null,
        });
        expect(cta.secondary, isNull);
        expect(cta.actionType, 'lesson');
      });
    }

    for (final invalidSecondary in [
      false,
      {'text_id': 'course.cta.ended', 'enabled': true},
      {
        'text_id': 'course.cta.ended',
        'enabled': 'true',
        'action': {'type': 'open_intro_selection'},
      },
      {'text_id': 'course.cta.ended', 'enabled': true, 'action': null},
    ]) {
      test('rejects malformed secondary CTA $invalidSecondary', () {
        expect(
          () => CourseEntryCtaData.fromResponse({
            ..._defaultEntryCta,
            'secondary': invalidSecondary,
          }),
          throwsStateError,
        );
      });
    }

    test(
      'calls canonical entry-view route and maps backend projections',
      () async {
        const slug = 'aveli-course';
        final adapter = _RecordingAdapter((options) {
          if (options.path == '/courses/$slug/entry-view') {
            return _jsonResponse(statusCode: 200, body: _entryViewPayload());
          }
          return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
        });
        final repo = _repository(adapter);

        final view = await repo.fetchCourseEntryView(slug);

        expect(view.course.slug, slug);
        expect(view.course.description, 'Backend-authored course description');
        expect(
          view.course.cover?.url,
          '/api/files/public-media/course-cover.png',
        );
        expect(view.access.isInAnyIntroDrip, isFalse);
        expect(view.cta.type, 'continue');
        expect(view.cta.textId, 'course.cta.continue');
        expect(view.cta.actionType, 'lesson');
        expect(
          view.textBundles
              .singleWhere((bundle) => bundle.bundleId == 'course_cta.v1')
              .texts['course.cta.continue']
              ?.value,
          _catalogText('course.cta.continue'),
        );
        expect(
          view.textBundles.map((bundle) => bundle.bundleId),
          containsAll(['course_cta.v1', 'course_lesson.chrome.v1']),
        );
        expect(view.pricing?.formattedPrice, '990 kr');
        expect(view.lessons.single.availability.state, 'unlocked');
        expect(view.lessons.single.progression.isNextRecommended, isTrue);
        expect(view.lessons.single.progression.isOptional, isFalse);
        expect(adapter.requestsFor('/courses/$slug/entry-view'), hasLength(1));
        expect(adapter.requestsFor('/courses/by-slug/$slug'), isEmpty);
        expect(adapter.requestsFor('/courses/course-1/access'), isEmpty);
      },
    );

    test('maps lesson release projection on entry availability', () async {
      const slug = 'aveli-course';
      final availability =
          Map<String, Object?>.from(_defaultEntryLesson['availability'] as Map)
            ..addAll({
              'state': 'locked',
              'can_open': false,
              'reason_code': 'drip_locked',
              'reason_text': null,
              'lesson_release': _lessonReleasePayload(
                message: 'Backend release message',
                displayUnlockAt: '2026-01-04T06:45:00Z',
              ),
            });
      final lesson = Map<String, Object?>.from(_defaultEntryLesson)
        ..['availability'] = availability;
      final adapter = _RecordingAdapter((options) {
        if (options.path == '/courses/$slug/entry-view') {
          return _jsonResponse(
            statusCode: 200,
            body: _entryViewPayload(lessons: [lesson]),
          );
        }
        return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
      });
      final repo = _repository(adapter);

      final view = await repo.fetchCourseEntryView(slug);

      final release = view.lessons.single.availability.lessonRelease;
      expect(release, isNotNull);
      expect(release!.sourceAuthority, 'course_access');
      expect(
        release.sourceId,
        'course_access:lesson_release:enrollment-1:lesson-1',
      );
      expect(release.state, 'locked_by_drip');
      expect(release.reasonCode, 'drip_locked');
      expect(release.unlockAt, DateTime.parse('2026-01-04T03:00:00Z'));
      expect(release.displayUnlockAt, DateTime.parse('2026-01-04T06:45:00Z'));
      expect(release.message, 'Backend release message');
      expect(release.action.type, 'none');
      expect(release.action.enabled, isFalse);
    });

    test('maps optional additive lesson progression flag', () async {
      const slug = 'aveli-course';
      final adapter = _RecordingAdapter((options) {
        if (options.path == '/courses/$slug/entry-view') {
          return _jsonResponse(
            statusCode: 200,
            body: _entryViewPayload(
              lessons: [
                {
                  ..._defaultEntryLesson,
                  'progression': const {
                    'state': 'available',
                    'completed_at': null,
                    'is_next_recommended': false,
                    'is_optional': true,
                  },
                },
              ],
            ),
          );
        }
        return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
      });
      final repo = _repository(adapter);

      final view = await repo.fetchCourseEntryView(slug);

      expect(view.lessons.single.progression.isOptional, isTrue);
      expect(view.lessons.single.progression.isNextRecommended, isFalse);
      expect(view.lessons.single.progression.state, 'available');
    });

    test(
      'requires backend optional progression flag without fallback',
      () async {
        const slug = 'aveli-course';
        final adapter = _RecordingAdapter((options) {
          if (options.path == '/courses/$slug/entry-view') {
            return _jsonResponse(
              statusCode: 200,
              body: _entryViewPayload(
                lessons: [
                  {
                    ..._defaultEntryLesson,
                    'progression': const {
                      'state': 'available',
                      'completed_at': null,
                      'is_next_recommended': false,
                    },
                  },
                ],
              ),
            );
          }
          return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
        });
        final repo = _repository(adapter);

        await expectLater(
          repo.fetchCourseEntryView(slug),
          throwsA(isA<AppFailure>()),
        );
      },
    );

    test('rejects lesson runtime content from entry-view responses', () async {
      const slug = 'aveli-course';
      final adapter = _RecordingAdapter((options) {
        if (options.path == '/courses/$slug/entry-view') {
          return _jsonResponse(
            statusCode: 200,
            body: _entryViewPayload(
              lessons: [
                {
                  ..._defaultEntryLesson,
                  'content_document': const {'blocks': []},
                },
              ],
            ),
          );
        }
        return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
      });
      final repo = _repository(adapter);

      await expectLater(
        repo.fetchCourseEntryView(slug),
        throwsA(isA<AppFailure>()),
      );
    });

    test('rejects entry-view CTA payload without text bundles', () async {
      const slug = 'aveli-course';
      final adapter = _RecordingAdapter((options) {
        if (options.path == '/courses/$slug/entry-view') {
          final body = _entryViewPayload()..remove('text_bundles');
          return _jsonResponse(statusCode: 200, body: body);
        }
        return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
      });
      final repo = _repository(adapter);

      await expectLater(
        repo.fetchCourseEntryView(slug),
        throwsA(isA<AppFailure>()),
      );
    });

    test(
      'rejects media and resolved URL fields from entry-view responses',
      () async {
        const slug = 'aveli-course';
        final adapter = _RecordingAdapter((options) {
          if (options.path == '/courses/$slug/entry-view') {
            return _jsonResponse(
              statusCode: 200,
              body: _entryViewPayload(
                course: {
                  ..._defaultEntryCourse,
                  'cover': const {
                    'url': '/api/files/public-media/course-cover.png',
                    'alt': 'Course cover',
                    'resolved_url': '/api/files/public-media/course-cover.png',
                  },
                },
                lessons: [
                  {..._defaultEntryLesson, 'lesson_media_id': 'lesson-media-1'},
                ],
              ),
            );
          }
          return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
        });
        final repo = _repository(adapter);

        await expectLater(
          repo.fetchCourseEntryView(slug),
          throwsA(isA<AppFailure>()),
        );
      },
    );
  });

  group('LessonViewSurface completion evidence', () {
    test('preserves canonical completion and its timestamp', () {
      final payload = _lessonPayload()
        ..['completion'] = {
          'completed': true,
          'completed_at': '2026-01-02T00:00:00Z',
        };
      final detail = LessonViewSurface.fromResponse(payload);

      expect(detail.completion?.completed, isTrue);
      expect(detail.completion?.completedAt, DateTime.utc(2026, 1, 2));
    });

    test(
      'distinguishes absent projection from explicit incomplete evidence',
      () {
        final absent = LessonViewSurface.fromResponse(_lessonPayload());
        final incomplete = LessonViewSurface.fromResponse(
          _lessonPayload()
            ..['completion'] = {'completed': false, 'completed_at': null},
        );

        expect(absent.progression.unlocked, isTrue);
        expect(absent.completion, isNull);
        expect(incomplete.completion?.completed, isFalse);
        expect(incomplete.completion?.completedAt, isNull);
      },
    );

    test('rejects contradictory or missing completion evidence', () {
      for (final completion in [
        {'completed': true, 'completed_at': null},
        {'completed': false, 'completed_at': '2026-01-02T00:00:00Z'},
        {'completed': false},
      ]) {
        expect(
          () => LessonViewSurface.fromResponse(
            _lessonPayload()..['completion'] = completion,
          ),
          throwsStateError,
        );
      }
    });
  });

  group('CoursesRepository.fetchLessonDetail', () {
    test('maps null lesson body as safe absence', () async {
      late String requestId;
      final adapter = _RecordingAdapter((options) {
        if (options.path == '/courses/lessons/lesson-1') {
          requestId = options.headers[AveliObservability.requestIdHeader]
              .toString();
          return _jsonResponse(
            statusCode: 200,
            body: _lessonPayload(),
            headers: {
              AveliObservability.requestIdHeader: [requestId],
              AveliObservability.backendDurationHeader: ['14.5'],
            },
          );
        }
        return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
      });
      final repo = _repository(adapter);

      final detail = await repo.fetchLessonDetail('lesson-1');

      expect(detail.lesson.contentDocument?.blocks, isEmpty);
      expect(detail.media, isEmpty);
      expect(detail.lessonRelease, isNull);
      expect(adapter.requestsFor('/courses/lessons/lesson-1'), hasLength(1));
      final request = adapter.requestsFor('/courses/lessons/lesson-1').single;
      expect(request.headers[AveliObservability.requestIdHeader], requestId);
      final apiEvents = AveliObservability.eventsSnapshot(
        category: ObservabilityCategory.api,
      ).where(_isLessonDetailRequestEvent).toList(growable: false);
      expect(apiEvents, hasLength(2));
      expect(apiEvents.first['event_name'], 'api.lesson_detail_request_start');
      expect(apiEvents.first['request_id'], requestId);
      final startData = _eventData(apiEvents.first);
      expect(startData['lesson_id'], 'lesson-1');
      expect(startData['request_id'], requestId);
      expect(startData['route'], '/courses/lessons/{lesson_id}');
      expect(startData['method'], 'GET');
      expect(
        startData['request_url'],
        'http://127.0.0.1:1/courses/lessons/lesson-1',
      );
      expect(startData['status'], 'start');

      expect(
        apiEvents.last['event_name'],
        'api.lesson_detail_request_complete',
      );
      expect(apiEvents.last['request_id'], requestId);
      final completeData = _eventData(apiEvents.last);
      expect(completeData['lesson_id'], 'lesson-1');
      expect(completeData['request_id'], requestId);
      expect(completeData['status'], 'success');
      expect(completeData['http_status_code'], 200);
      expect(completeData['status_class'], '2xx');
      expect(completeData['backend_request_id'], requestId);
      expect(completeData['backend_duration_ms'], 14.5);
      expect(completeData['client_duration_ms'], isA<int>());
    });

    test('emits timeout failure observability with request id', () async {
      late String requestId;
      final adapter = _RecordingAdapter((options) {
        requestId = options.headers[AveliObservability.requestIdHeader]
            .toString();
        throw DioException(
          requestOptions: options,
          type: DioExceptionType.receiveTimeout,
        );
      });
      final repo = _repository(adapter);

      await expectLater(
        repo.fetchLessonDetail('lesson-1'),
        throwsA(
          isA<AppFailure>().having(
            (failure) => failure.kind,
            'kind',
            AppFailureKind.network,
          ),
        ),
      );

      final apiEvents = AveliObservability.eventsSnapshot(
        category: ObservabilityCategory.api,
      ).where(_isLessonDetailRequestEvent).toList(growable: false);
      expect(apiEvents, hasLength(2));
      expect(apiEvents.last['request_id'], requestId);
      final failureData = _eventData(apiEvents.last);
      expect(failureData['lesson_id'], 'lesson-1');
      expect(failureData['request_id'], requestId);
      expect(
        failureData['request_url'],
        'http://127.0.0.1:1/courses/lessons/lesson-1',
      );
      expect(failureData['status'], 'error');
      expect(failureData['has_response'], isFalse);
      expect(failureData['http_status_code'], isNull);
      expect(failureData['status_class'], 'no_status');
      expect(failureData['dio_exception_type'], 'receiveTimeout');
      expect(failureData['failure_classification'], 'timeout');
      expect(failureData['client_duration_ms'], isA<int>());
    });

    test('maps lesson release projection from lesson detail', () async {
      final adapter = _RecordingAdapter((options) {
        if (options.path == '/courses/lessons/lesson-1') {
          return _jsonResponse(
            statusCode: 200,
            body: _lessonPayload(
              lessonRelease: _lessonReleasePayload(
                message: 'Backend lesson release',
                displayUnlockAt: '2026-01-05T06:45:00Z',
              ),
              includeLessonRelease: true,
            ),
          );
        }
        return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
      });
      final repo = _repository(adapter);

      final detail = await repo.fetchLessonDetail('lesson-1');

      final release = detail.lessonRelease;
      expect(release, isNotNull);
      expect(release!.projectionVersion, 'course_access_lesson_release_v1');
      expect(release.courseId, 'course-1');
      expect(release.lessonId, 'lesson-1');
      expect(release.lessonPosition, 2);
      expect(release.isLockedByDrip, isTrue);
      expect(release.message, 'Backend lesson release');
      expect(release.displayUnlockAt, DateTime.parse('2026-01-05T06:45:00Z'));
      expect(release.action.enabled, isFalse);
    });

    test(
      'maps lesson exercises without enabling exercise media playback',
      () async {
        final adapter = _RecordingAdapter((options) {
          if (options.path == '/courses/lessons/lesson-1') {
            return _jsonResponse(
              statusCode: 200,
              body: _lessonPayload(
                exercises: [
                  {
                    'exercise_id': 'exercise-1',
                    'lesson_id': 'lesson-1',
                    'exercise_title': 'Exercise one',
                    'position': 1,
                    'progression': const {
                      'unlocked': true,
                      'reason': 'available',
                      'is_optional': true,
                    },
                    'content_document': _lessonDocument('Exercise body'),
                    'media': const [],
                  },
                  {
                    'exercise_id': 'exercise-2',
                    'lesson_id': 'lesson-1',
                    'exercise_title': 'Exercise two',
                    'position': 2,
                    'progression': const {
                      'unlocked': false,
                      'reason': 'exercise_drip',
                      'is_optional': false,
                    },
                    'media': const [],
                  },
                ],
              ),
            );
          }
          return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
        });
        final repo = _repository(adapter);

        final detail = await repo.fetchLessonDetail('lesson-1');

        expect(detail.exercises, hasLength(2));
        expect(detail.exercises.first.exerciseId, 'exercise-1');
        expect(detail.exercises.first.progression.isOptional, isTrue);
        expect(detail.exercises.first.contentDocument?.blocks, isNotEmpty);
        expect(detail.exercises.first.media, isEmpty);
        expect(detail.exercises.last.progression.isOptional, isFalse);
        expect(detail.exercises.last.progression.reason, 'exercise_drip');
        expect(detail.exercises.last.contentDocument, isNull);
      },
    );

    test('maps learner exercise media using exercise media identity', () async {
      final adapter = _RecordingAdapter((options) {
        if (options.path == '/courses/lessons/lesson-1') {
          return _jsonResponse(
            statusCode: 200,
            body: _lessonPayload(
              exercises: [
                {
                  'exercise_id': 'exercise-1',
                  'lesson_id': 'lesson-1',
                  'exercise_title': 'Exercise one',
                  'position': 1,
                  'progression': const {
                    'unlocked': true,
                    'reason': 'available',
                    'is_optional': false,
                  },
                  'content_document': _lessonDocument('Exercise body'),
                  'media': const [
                    {
                      'exercise_media_id': 'exercise-media-1',
                      'position': 1,
                      'media_type': 'image',
                      'media': {
                        'media_id': 'exercise-media-1',
                        'state': 'ready',
                        'resolved_url': 'https://media.local/exercise.jpg',
                      },
                    },
                  ],
                },
              ],
            ),
          );
        }
        return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
      });
      final repo = _repository(adapter);

      final detail = await repo.fetchLessonDetail('lesson-1');

      final exerciseMedia = detail.exercises.single.media.single;
      expect(exerciseMedia.exerciseMediaId, 'exercise-media-1');
      expect(exerciseMedia.mediaType, 'image');
      expect(exerciseMedia.media.mediaId, 'exercise-media-1');
      expect(
        exerciseMedia.media.resolvedUrl,
        'https://media.local/exercise.jpg',
      );
    });

    test('rejects learner exercise media leaking lesson or asset ids', () {
      expect(
        () => LessonViewExerciseMediaItem.fromResponse(const {
          'exercise_media_id': 'exercise-media-1',
          'lesson_media_id': 'lesson-media-1',
          'position': 1,
          'media_type': 'image',
          'media': {
            'media_id': 'exercise-media-1',
            'state': 'ready',
            'resolved_url': 'https://media.local/exercise.jpg',
          },
        }),
        throwsStateError,
      );
      expect(
        () => LessonViewExerciseMediaItem.fromResponse(const {
          'exercise_media_id': 'exercise-media-1',
          'media_asset_id': 'asset-1',
          'position': 1,
          'media_type': 'image',
          'media': {
            'media_id': 'exercise-media-1',
            'state': 'ready',
            'resolved_url': 'https://media.local/exercise.jpg',
          },
        }),
        throwsStateError,
      );
    });

    test('wraps malformed lesson payload before render', () async {
      final adapter = _RecordingAdapter((options) {
        if (options.path == '/courses/lessons/lesson-1') {
          return _jsonResponse(
            statusCode: 200,
            body: _lessonPayload(
              lesson: {
                'id': 'lesson-1',
                'course_id': 'course-1',
                'lesson_title': '',
                'position': 1,
                'content_document': _lessonDocument('Lesson'),
              },
            ),
          );
        }
        return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
      });
      final repo = _repository(adapter);

      await expectLater(
        repo.fetchLessonDetail('lesson-1'),
        throwsA(isA<AppFailure>()),
      );
      expect(adapter.requestsFor('/courses/lessons/lesson-1'), hasLength(1));
    });

    test('rejects lesson detail payload without text bundles', () async {
      final adapter = _RecordingAdapter((options) {
        if (options.path == '/courses/lessons/lesson-1') {
          final body = _lessonPayload()..remove('text_bundles');
          return _jsonResponse(statusCode: 200, body: body);
        }
        return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
      });
      final repo = _repository(adapter);

      await expectLater(
        repo.fetchLessonDetail('lesson-1'),
        throwsA(isA<AppFailure>()),
      );
      expect(adapter.requestsFor('/courses/lessons/lesson-1'), hasLength(1));
    });
  });
}

CoursesRepository _repository(_RecordingAdapter adapter) {
  final client = ApiClient(
    baseUrl: 'http://127.0.0.1:1',
    tokenStorage: TokenStorage(storage: _MemoryFlutterSecureStorage()),
  );
  client.raw.httpClientAdapter = adapter;
  return CoursesRepository(client: client);
}

Map<String, Object?> _entryViewPayload({
  Object? course = _defaultEntryCourse,
  List<Object?> lessons = const [_defaultEntryLesson],
  Object? pricing = _defaultEntryPricing,
  Map<String, Object?> cta = _defaultEntryCta,
}) {
  return {
    'course': course,
    'lessons': lessons,
    'access': const {
      'is_enrolled': true,
      'is_in_drip': true,
      'is_in_any_intro_drip': false,
      'can_enroll': false,
      'can_purchase': false,
    },
    'cta': cta,
    'text_bundles': _courseTextBundles,
    'pricing': pricing,
  };
}

const Map<String, Object?> _defaultEntryCourse = {
  'id': 'course-1',
  'slug': 'aveli-course',
  'title': 'Aveli 101',
  'description': 'Backend-authored course description',
  'cover': {
    'url': '/api/files/public-media/course-cover.png',
    'alt': 'Course cover',
  },
  'required_enrollment_source': 'purchase',
  'is_premium': true,
  'price_amount_cents': 99000,
  'price_currency': 'sek',
  'formatted_price': '990 kr',
  'sellable': true,
};

const Map<String, Object?> _defaultEntryLesson = {
  'id': 'lesson-1',
  'lesson_title': 'Start here',
  'position': 1,
  'availability': {
    'state': 'unlocked',
    'can_open': true,
    'reason_code': null,
    'reason_text': null,
    'next_unlock_at': null,
  },
  'progression': {
    'state': 'current',
    'completed_at': null,
    'is_next_recommended': true,
    'is_optional': false,
  },
};

const Map<String, Object?> _defaultEntryPricing = {
  'price_amount_cents': 99000,
  'price_currency': 'sek',
  'formatted_price': '990 kr',
  'sellable': true,
};

const Map<String, Object?> _defaultEntryCta = {
  'type': 'continue',
  'text_id': 'course.cta.continue',
  'enabled': true,
  'reason_code': null,
  'reason_text': null,
  'price': _defaultEntryPricing,
  'action': {'type': 'lesson', 'lesson_id': 'lesson-1'},
};

Map<String, Object?> _coursePayload({
  String slug = 'aveli-course',
  String title = 'Aveli 101',
  String? coverMediaId = 'media-1',
  Object? cover = _defaultCover,
  int groupPosition = 0,
  int? priceCents = 0,
  String? requiredEnrollmentSource = 'intro',
  bool enrollable = true,
  bool purchasable = false,
  String? description = 'Backend-authored summary description',
  String familyName = 'Familjens riktiga namn',
  Map<String, Object?> extra = const {},
}) {
  return {
    'id': 'course-1',
    'slug': slug,
    'title': title,
    'description': description,
    'teacher': const {'user_id': 'teacher-1', 'display_name': 'Aveli Teacher'},
    'family': {'id': 'group-1', 'name': familyName},
    'group_position': groupPosition,
    'course_group_id': 'group-1',
    'cover_media_id': coverMediaId,
    'cover': cover,
    'price_amount_cents': priceCents,
    'drip_enabled': false,
    'drip_interval_days': null,
    'required_enrollment_source': requiredEnrollmentSource,
    'enrollable': enrollable,
    'purchasable': purchasable,
    ...extra,
  };
}

const Map<String, Object?> _defaultCover = {
  'media_id': 'media-1',
  'state': 'ready',
  'resolved_url': '/api/files/public-media/course-cover.png',
};

Map<String, Object?> _accessPayload({
  String courseId = 'course-1',
  Object? enrollment = _defaultEnrollment,
  String? requiredEnrollmentSource = 'purchase',
  bool enrollable = false,
  bool purchasable = true,
  bool isIntroCourse = false,
  bool selectionLocked = false,
  bool canAccess = true,
  String? nextUnlockAt,
  Map<String, Object?> extra = const {},
}) {
  return {
    'course_id': courseId,
    'group_position': 0,
    'required_enrollment_source': requiredEnrollmentSource,
    'enrollable': enrollable,
    'purchasable': purchasable,
    'is_intro_course': isIntroCourse,
    'selection_locked': selectionLocked,
    'can_access': canAccess,
    'next_unlock_at': nextUnlockAt,
    'enrollment': enrollment,
    ...extra,
  };
}

Map<String, Object?> _introSelectionPayload({
  bool selectionLocked = false,
  String? selectionLockReason,
  List<Map<String, Object?>> eligibleCourses = const [_defaultCoursePayload],
  Map<String, Object?>? recoveryAction,
}) {
  return {
    'selection_locked': selectionLocked,
    'selection_lock_reason': selectionLockReason,
    'eligible_courses': eligibleCourses,
    'recovery_action': recoveryAction,
  };
}

const Map<String, Object?> _defaultCoursePayload = {
  'id': 'course-1',
  'slug': 'aveli-course',
  'title': 'Aveli 101',
  'description': 'Backend-authored summary description',
  'teacher': {'user_id': 'teacher-1', 'display_name': 'Aveli Teacher'},
  'group_position': 0,
  'course_group_id': 'group-1',
  'cover_media_id': 'media-1',
  'cover': _defaultCover,
  'price_amount_cents': 0,
  'drip_enabled': false,
  'drip_interval_days': null,
  'required_enrollment_source': 'intro',
  'enrollable': true,
  'purchasable': false,
};

const Map<String, Object?> _defaultEnrollment = {
  'id': 'enrollment-1',
  'user_id': 'user-1',
  'course_id': 'course-1',
  'source': 'purchase',
  'granted_at': '2024-01-10T12:00:00Z',
  'drip_started_at': '2024-01-10T12:00:00Z',
  'current_unlock_position': 1,
};

Map<String, Object?> _enrollmentPayload({String source = 'purchase'}) {
  return {
    'id': 'enrollment-1',
    'user_id': 'user-1',
    'course_id': 'course-1',
    'source': source,
    'granted_at': '2024-01-10T12:00:00Z',
    'drip_started_at': '2024-01-10T12:00:00Z',
    'current_unlock_position': 1,
  };
}

Map<String, Object?> _lessonPayload({
  Object? lesson,
  Object? media = const [],
  Object? exercises = const [],
  Object? lessonRelease,
  bool includeLessonRelease = false,
}) {
  final payload = <String, Object?>{
    'lesson':
        lesson ??
        {
          'id': 'lesson-1',
          'course_id': 'course-1',
          'lesson_title': 'Lesson',
          'position': 1,
          'content_document': _lessonDocument(),
        },
    'navigation': const {'previous_lesson_id': null, 'next_lesson_id': null},
    'access': const {
      'has_access': true,
      'is_enrolled': true,
      'is_in_drip': false,
      'is_premium': false,
      'can_enroll': false,
      'can_purchase': false,
    },
    'cta': null,
    'text_bundles': _courseTextBundles,
    'pricing': null,
    'progression': const {'unlocked': true, 'reason': 'available'},
    'media': media,
    'exercises': exercises,
  };
  if (includeLessonRelease) {
    payload['lesson_release'] = lessonRelease;
  }
  return payload;
}

Map<String, Object?> _lessonReleasePayload({
  String? message,
  String displayUnlockAt = '2026-01-04T05:30:00Z',
}) {
  return {
    'projection_version': 'course_access_lesson_release_v1',
    'source_authority': 'course_access',
    'source_id': 'course_access:lesson_release:enrollment-1:lesson-1',
    'course_id': 'course-1',
    'enrollment_id': 'enrollment-1',
    'lesson_id': 'lesson-1',
    'lesson_position': 2,
    'lesson_title': 'Next lesson',
    'state': 'locked_by_drip',
    'reason_code': 'drip_locked',
    'unlock_at': '2026-01-04T03:00:00Z',
    'display_unlock_at': displayUnlockAt,
    'message_text_id': 'course_access.lesson_release.drip_locked',
    'message': message,
    'action': const {'type': 'none', 'enabled': false, 'target': null},
  };
}

Map<String, Object?> _lessonDocument([String? text]) {
  return {
    'schema_version': 'lesson_document_v1',
    'blocks': text == null
        ? const []
        : [
            {
              'type': 'paragraph',
              'children': [
                {'text': text},
              ],
            },
          ],
  };
}

String _catalogText(String textId) {
  for (final bundle in _courseTextBundles) {
    if (bundle is! Map<String, Object?>) {
      continue;
    }
    final texts = bundle['texts'];
    if (texts is! Map<String, Object?>) {
      continue;
    }
    final value = texts[textId];
    if (value is String && value.isNotEmpty) {
      return value;
    }
  }
  throw StateError('Missing test text value: $textId');
}

const List<Object?> _courseTextBundles = [
  {
    'bundle_id': 'course_cta.v1',
    'locale': 'sv-SE',
    'version': 'catalog_v1',
    'hash': 'sha256:test',
    'texts': {
      'course.cta.continue': 'Fortsätt',
      'course.cta.ended': 'Välj en till introduktionskurs',
      'course.cta.enroll': 'Börja kursen',
      'course.cta.buy': 'Köp kursen',
      'course.cta.unavailable': 'Inte tillgänglig',
      'lesson.cta.continue': 'Fortsätt',
      'lesson.cta.start': 'Börja kursen',
      'lesson.cta.buy': 'Köp kursen',
      'lesson.cta.unavailable': 'Inte tillgänglig',
    },
  },
  {
    'bundle_id': 'course_lesson.chrome.v1',
    'locale': 'sv-SE',
    'version': 'catalog_v1',
    'hash': 'sha256:chrome-test',
    'texts': {
      'course_lesson.course.title_fallback': 'Kurs',
      'course_lesson.course.drip_release_notice': 'Kursen släpps stegvis',
      'course_lesson.lesson.title_fallback': 'Lektion',
      'course_lesson.lesson.content_missing': 'Lektionsinnehållet saknas.',
      'course_lesson.lesson.optional_enrichment': 'Valfri fördjupning',
      'course_lesson.lesson.previous': 'Föregående',
      'course_lesson.lesson.next': 'Nästa',
    },
  },
];

ResponseBody _jsonResponse({
  required int statusCode,
  required Map<String, Object?> body,
  Map<String, List<String>> headers = const <String, List<String>>{},
}) {
  return ResponseBody.fromString(
    json.encode(body),
    statusCode,
    headers: {
      Headers.contentTypeHeader: [Headers.jsonContentType],
      ...headers,
    },
  );
}

bool _isLessonDetailRequestEvent(Map<String, Object?> event) {
  return switch (event['event_name']) {
    'api.lesson_detail_request_start' ||
    'api.lesson_detail_request_complete' => true,
    _ => false,
  };
}

Map<String, Object?> _eventData(Map<String, Object?> event) {
  return Map<String, Object?>.from(event['data'] as Map);
}

class _RecordingAdapter implements HttpClientAdapter {
  _RecordingAdapter(this._handler);

  final ResponseBody Function(RequestOptions options) _handler;
  final List<_RecordedRequest> _requests = <_RecordedRequest>[];

  List<_RecordedRequest> requestsFor(String path) => _requests
      .where((request) => request.path == path)
      .toList(growable: false);

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    _requests.add(
      _RecordedRequest(
        path: options.path,
        method: options.method.toUpperCase(),
        headers: Map<String, Object?>.from(options.headers),
      ),
    );
    return _handler(options);
  }
}

class _RecordedRequest {
  const _RecordedRequest({
    required this.path,
    required this.method,
    required this.headers,
  });

  final String path;
  final String method;
  final Map<String, Object?> headers;
}

class _MemoryFlutterSecureStorage extends FlutterSecureStorage {
  final Map<String, String> _values = <String, String>{};

  @override
  Future<void> delete({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    _values.remove(key);
  }

  @override
  Future<void> deleteAll({
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    _values.clear();
  }

  @override
  Future<Map<String, String>> readAll({
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    return Map<String, String>.from(_values);
  }

  @override
  Future<String?> read({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    return _values[key];
  }

  @override
  Future<void> write({
    required String key,
    required String? value,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    if (value == null) {
      _values.remove(key);
      return;
    }
    _values[key] = value;
  }

  @override
  Future<bool> containsKey({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    return _values.containsKey(key);
  }
}
