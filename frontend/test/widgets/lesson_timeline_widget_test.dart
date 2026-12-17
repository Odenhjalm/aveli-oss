import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/courses/presentation/lesson_timeline_widget.dart';

void main() {
  testWidgets('compact timeline renders one display-only dot per lesson', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SizedBox(
            width: 520,
            child: LessonTimelineWidget(
              lessons: _lessons,
              currentLessonId: 'lesson-2',
              variant: LessonTimelineVariant.compact,
            ),
          ),
        ),
      ),
    );

    expect(
      find.byKey(const ValueKey<String>('lesson_timeline_compact')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('lesson_timeline_expanded')),
      findsNothing,
    );
    for (final id in ['lesson-1', 'lesson-2', 'lesson-3']) {
      expect(
        find.byKey(ValueKey<String>('lesson_timeline_dot_$id')),
        findsOneWidget,
      );
    }
    expect(find.text('Opening Practice'), findsNothing);
    expect(find.byType(InkWell), findsNothing);
  });

  testWidgets('expanded timeline renders lesson names below the dots', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SizedBox(
            width: 390,
            child: LessonTimelineWidget(
              lessons: _lessons,
              currentLessonId: 'lesson-2',
              variant: LessonTimelineVariant.expanded,
            ),
          ),
        ),
      ),
    );

    final expanded = find.byKey(
      const ValueKey<String>('lesson_timeline_expanded'),
    );
    expect(expanded, findsOneWidget);
    for (final lesson in _lessons) {
      expect(
        find.byKey(ValueKey<String>('lesson_timeline_dot_${lesson.id}')),
        findsOneWidget,
      );
      expect(
        find.byKey(ValueKey<String>('lesson_timeline_title_${lesson.id}')),
        findsOneWidget,
      );
      expect(find.text(lesson.lessonTitle), findsOneWidget);
    }
    expect(tester.getSize(expanded).height, greaterThanOrEqualTo(100));
  });

  testWidgets(
    'expanded timeline calls tap handler for accessible lesson labels',
    (tester) async {
      final tappedLessons = <String>[];
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SizedBox(
              width: 390,
              child: LessonTimelineWidget(
                lessons: _lessons,
                currentLessonId: 'lesson-2',
                variant: LessonTimelineVariant.expanded,
                onLessonTap: tappedLessons.add,
              ),
            ),
          ),
        ),
      );

      await tester.tap(
        find.byKey(const ValueKey<String>('lesson_timeline_title_lesson-1')),
      );

      expect(tappedLessons, ['lesson-1']);
    },
  );

  testWidgets(
    'expanded timeline does not call tap handler for current lesson',
    (tester) async {
      final tappedLessons = <String>[];
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SizedBox(
              width: 390,
              child: LessonTimelineWidget(
                lessons: _lessons,
                currentLessonId: 'lesson-2',
                variant: LessonTimelineVariant.expanded,
                onLessonTap: tappedLessons.add,
              ),
            ),
          ),
        ),
      );

      await tester.tap(
        find.byKey(const ValueKey<String>('lesson_timeline_title_lesson-2')),
      );

      expect(tappedLessons, isEmpty);
    },
  );

  testWidgets('expanded timeline does not call tap handler for locked lesson', (
    tester,
  ) async {
    final tappedLessons = <String>[];
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SizedBox(
            width: 390,
            child: LessonTimelineWidget(
              lessons: _lessons,
              currentLessonId: 'lesson-2',
              variant: LessonTimelineVariant.expanded,
              onLessonTap: tappedLessons.add,
            ),
          ),
        ),
      ),
    );

    await tester.tap(
      find.byKey(const ValueKey<String>('lesson_timeline_title_lesson-3')),
    );

    expect(tappedLessons, isEmpty);
  });

  testWidgets('expanded timeline numbers labels when lessons exceed threshold', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SizedBox(
            width: 390,
            child: LessonTimelineWidget(
              lessons: _numericLessons,
              currentLessonId: 'lesson-4',
              variant: LessonTimelineVariant.expanded,
            ),
          ),
        ),
      ),
    );

    for (final lesson in _numericLessons) {
      final label = find.byKey(
        ValueKey<String>('lesson_timeline_title_${lesson.id}'),
      );
      expect(label, findsOneWidget);
      expect(
        find.descendant(of: label, matching: find.text('${lesson.position}')),
        findsOneWidget,
      );
      expect(find.text(lesson.lessonTitle), findsNothing);
    }
  });

  testWidgets('expanded timeline keeps titles at or below the threshold', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SizedBox(
            width: 390,
            child: LessonTimelineWidget(
              lessons: _lessons,
              currentLessonId: 'lesson-2',
              variant: LessonTimelineVariant.expanded,
            ),
          ),
        ),
      ),
    );

    for (final lesson in _lessons) {
      final label = find.byKey(
        ValueKey<String>('lesson_timeline_title_${lesson.id}'),
      );
      expect(label, findsOneWidget);
      expect(
        find.descendant(of: label, matching: find.text(lesson.lessonTitle)),
        findsOneWidget,
      );
      expect(find.text('${lesson.position}'), findsNothing);
    }
  });

  testWidgets('numeric labels keep the tap contract of angled titles', (
    tester,
  ) async {
    final tappedLessons = <String>[];
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SizedBox(
            width: 390,
            child: LessonTimelineWidget(
              lessons: _numericLessons,
              currentLessonId: 'lesson-4',
              variant: LessonTimelineVariant.expanded,
              onLessonTap: tappedLessons.add,
            ),
          ),
        ),
      ),
    );

    await tester.tap(
      find.byKey(const ValueKey<String>('lesson_timeline_title_lesson-2')),
    );
    expect(tappedLessons, ['lesson-2']);

    await tester.tap(
      find.byKey(const ValueKey<String>('lesson_timeline_title_lesson-8')),
    );
    expect(tappedLessons, ['lesson-2']);
  });

  testWidgets('expanded timeline labels stay bounded across viewports', (
    tester,
  ) async {
    addTearDown(() {
      tester.view.resetPhysicalSize();
      tester.view.resetDevicePixelRatio();
    });

    for (final size in const [
      Size(390, 844),
      Size(768, 1024),
      Size(1200, 900),
    ]) {
      tester.view.physicalSize = size;
      tester.view.devicePixelRatio = 1;
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: Padding(
              padding: const EdgeInsets.all(16),
              child: LessonTimelineWidget(
                lessons: _responsiveLessons,
                currentLessonId: 'lesson-4',
                variant: LessonTimelineVariant.expanded,
              ),
            ),
          ),
        ),
      );
      await tester.pump();

      final expanded = tester.getRect(
        find.byKey(const ValueKey<String>('lesson_timeline_expanded')),
      );
      expect(expanded.left, greaterThanOrEqualTo(0));
      expect(expanded.right, lessThanOrEqualTo(size.width));

      Rect? previousRect;
      for (final lesson in _responsiveLessons) {
        final labelRect = tester.getRect(
          find.byKey(ValueKey<String>('lesson_timeline_title_${lesson.id}')),
        );
        expect(labelRect.left, greaterThanOrEqualTo(0));
        expect(labelRect.right, lessThanOrEqualTo(size.width));
        if (previousRect != null) {
          expect(previousRect.right, lessThanOrEqualTo(labelRect.left));
        }
        previousRect = labelRect;
      }
    }
  });
}

final _lessons = <CourseEntryLessonShellData>[
  _lesson(
    id: 'lesson-1',
    title: 'Opening Practice',
    position: 1,
    progression: CourseEntryLessonProgressionData(
      state: 'completed',
      completedAt: DateTime.utc(2026, 1, 1),
      isNextRecommended: false,
      isOptional: false,
    ),
  ),
  _lesson(
    id: 'lesson-2',
    title: 'Present Lesson',
    position: 2,
    progression: const CourseEntryLessonProgressionData(
      state: 'current',
      completedAt: null,
      isNextRecommended: true,
      isOptional: false,
    ),
  ),
  _lesson(
    id: 'lesson-3',
    title: 'Long Future Lesson Title That Truncates',
    position: 3,
    availability: const CourseEntryLessonAvailabilityData(
      state: 'locked',
      canOpen: false,
      reasonCode: 'drip',
      reasonText: null,
      nextUnlockAt: null,
    ),
    progression: const CourseEntryLessonProgressionData(
      state: 'upcoming',
      completedAt: null,
      isNextRecommended: false,
      isOptional: false,
    ),
  ),
];

final _responsiveLessons = <CourseEntryLessonShellData>[
  for (var index = 1; index <= 8; index += 1)
    _lesson(
      id: 'lesson-$index',
      title: 'Lesson $index long title',
      position: index,
      progression: CourseEntryLessonProgressionData(
        state: index < 4
            ? 'completed'
            : index == 4
            ? 'current'
            : 'upcoming',
        completedAt: index < 4 ? DateTime.utc(2026, 1, index) : null,
        isNextRecommended: index == 4,
        isOptional: false,
      ),
    ),
];

final _numericLessons = <CourseEntryLessonShellData>[
  for (var index = 1; index <= 8; index += 1)
    _lesson(
      id: 'lesson-$index',
      title: 'Numeric Lesson $index',
      position: index,
      availability: index == 8
          ? const CourseEntryLessonAvailabilityData(
              state: 'locked',
              canOpen: false,
              reasonCode: 'drip',
              reasonText: null,
              nextUnlockAt: null,
            )
          : const CourseEntryLessonAvailabilityData(
              state: 'unlocked',
              canOpen: true,
              reasonCode: null,
              reasonText: null,
              nextUnlockAt: null,
            ),
      progression: CourseEntryLessonProgressionData(
        state: index < 4
            ? 'completed'
            : index == 4
            ? 'current'
            : 'upcoming',
        completedAt: index < 4 ? DateTime.utc(2026, 1, index) : null,
        isNextRecommended: index == 4,
        isOptional: false,
      ),
    ),
];

CourseEntryLessonShellData _lesson({
  required String id,
  required String title,
  required int position,
  required CourseEntryLessonProgressionData progression,
  CourseEntryLessonAvailabilityData availability =
      const CourseEntryLessonAvailabilityData(
        state: 'unlocked',
        canOpen: true,
        reasonCode: null,
        reasonText: null,
        nextUnlockAt: null,
      ),
}) {
  return CourseEntryLessonShellData(
    id: id,
    lessonTitle: title,
    position: position,
    availability: availability,
    progression: progression,
  );
}
