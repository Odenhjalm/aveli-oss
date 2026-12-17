import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/teacher_operations/data/teacher_operations_models.dart';

import '../helpers/teacher_operations_fixtures.dart';

void main() {
  test('parses valid TeacherOperationsProjection payload', () {
    final projection = TeacherOperationsProjection.fromJson(
      sampleTeacherOperationsPayload(),
    );

    expect(projection.sourceAuthority, 'teacher_operations_projection');
    expect(projection.generatedAt, DateTime.parse('2026-06-14T10:30:00Z'));
    expect(projection.teacher.role, 'teacher');
    expect(projection.courses.single.title, 'Grounding');
    expect(projection.courses.single.dripAuthoring.scheduleLocked, isTrue);
    expect(projection.learners.single.learner.displayName, 'Alex');
    expect(projection.learners.single.progress.completedLessonCount, 1);
    expect(projection.learners.single.currentLesson?.title, 'Breath');
    expect(projection.attention, hasLength(3));
    expect(projection.actions, hasLength(2));
    expect(projection.sources.single.source, 'course_and_lesson_structure');
  });

  test('learner identity model does not expose email', () {
    final projection = TeacherOperationsProjection.fromJson(
      sampleTeacherOperationsPayload(),
    );
    final modelSource = File(
      'lib/features/teacher_operations/data/teacher_operations_models.dart',
    ).readAsStringSync();

    expect(projection.learners.single.learner.userId, isNotNull);
    expect(projection.learners.single.learner.displayName, 'Alex');
    expect(modelSource, isNot(contains('email')));
  });

  test('parses valid TeacherLearnerDetailProjection payload', () {
    final detail = TeacherLearnerDetailProjection.fromJson(
      sampleTeacherLearnerDetailPayload(),
    );

    expect(detail.learner.displayName, 'Alex');
    expect(detail.course.title, 'Grounding');
    expect(detail.courseAccess.canAccess, isTrue);
    expect(detail.progressSummary.completedLessonCount, 1);
    expect(detail.lessonTimeline, hasLength(3));
    expect(detail.lessonTimeline[1].progression, 'current');
    expect(detail.continueLearning?.status, 'available');
    expect(detail.continueLearning?.target?.lessonId, isNotNull);
    expect(detail.latestCompletion?.completionSource, 'learner');
    expect(detail.courseFamilyNextStep?.outcome, 'blocked');
    expect(detail.attention, hasLength(3));
    expect(detail.actions, hasLength(3));
    expect(detail.sources.single.source, 'teacher_operations_projection');
  });

  test('parses nullable detail projection fields', () {
    final detail = TeacherLearnerDetailProjection.fromJson(
      nullableTeacherLearnerDetailPayload(),
    );

    expect(detail.continueLearning, isNull);
    expect(detail.latestCompletion, isNull);
    expect(detail.courseFamilyNextStep, isNull);
    expect(detail.lessonTimeline, isNotEmpty);
  });

  test('detail models do not expose forbidden operational surfaces', () {
    final modelSource = File(
      'lib/features/teacher_operations/data/teacher_operations_models.dart',
    ).readAsStringSync();

    expect(modelSource, isNot(contains('email')));
    expect(modelSource, isNot(contains('StoreKit')));
    expect(modelSource, isNot(contains('Apple')));
    expect(modelSource, isNot(contains('settlement')));
    expect(modelSource, isNot(contains('replay')));
    expect(modelSource, isNot(contains('policy')));
  });
}
