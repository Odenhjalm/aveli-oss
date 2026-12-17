import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  group('learner runtime label authority guard', () {
    test('course page status text is backend reason_text only', () {
      final source = File(
        'lib/features/courses/presentation/course_page.dart',
      ).readAsStringSync();
      final statusFunction = RegExp(
        r'String\?\s+_lessonStatusLabel[\s\S]*?\n}',
        multiLine: true,
      ).firstMatch(source)?.group(0);

      expect(statusFunction, isNotNull);
      expect(statusFunction, contains('availability.reasonText'));
      expect(
        statusFunction,
        isNot(contains('availability.state')),
        reason: 'Lesson status text must not map runtime state to copy.',
      );
      expect(statusFunction, isNot(contains('Låst')));
      expect(statusFunction, isNot(contains(r'L\u00e5st')));
      expect(statusFunction, isNot(contains('Kommer snart')));
      expect(statusFunction, isNot(contains('Available later')));
    });

    test(
      'lesson page exercise tiles do not map progression reason to copy',
      () {
        final source = File(
          'lib/features/courses/presentation/lesson_page.dart',
        ).readAsStringSync();

        expect(
          source,
          isNot(contains('progression.reason')),
          reason: 'Exercise progression reason must not become visible copy.',
        );
        expect(source, isNot(contains('exercise_drip')));
        expect(source, isNot(contains('parent_locked')));
        expect(source, isNot(contains('no_access')));
        expect(source, isNot(contains('Kommer snart')));
        expect(source, isNot(contains('Låst')));
        expect(source, isNot(contains(r'L\u00e5st')));
        expect(source, isNot(contains(r"replaceAll('_', ' ')")));
        expect(source, isNot(contains(r"split('_')")));
      },
    );

    test('backend projection has no English availability reason fallback', () {
      final source = File(
        '../backend/app/services/courses_service.py',
      ).readAsStringSync();
      final projection = RegExp(
        r'def _course_entry_lesson_projections[\s\S]*?def _course_entry_access_projection',
        multiLine: true,
      ).firstMatch(source)?.group(0);

      expect(projection, isNotNull);
      expect(projection, isNot(contains('Enrollment is required.')));
      expect(projection, isNot(contains('This lesson is not unlocked yet.')));
      expect(projection, isNot(contains('Available later')));
    });

    test('course page fixtures do not preserve English availability text', () {
      final source = File(
        'test/widgets/course_page_access_test.dart',
      ).readAsStringSync();

      expect(source, isNot(contains('Available later')));
      expect(source, isNot(contains('Enrollment is required.')));
      expect(source, isNot(contains('This lesson is not unlocked yet.')));
    });
  });
}
