import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/studio/application/course_editor_exercise_reorder.dart';
import 'package:aveli/features/studio/data/studio_models.dart';

void main() {
  group('buildSameParentExerciseReorderIntent', () {
    test('reorders same-parent exercises', () {
      final current = [
        _exercise(id: 'exercise-1', position: 1),
        _exercise(id: 'exercise-2', position: 2),
        _exercise(id: 'exercise-3', position: 3),
      ];

      final intent = buildSameParentExerciseReorderIntent(
        parentLessonId: 'lesson-1',
        currentExercises: current,
        oldIndex: 0,
        newIndex: 3,
      );

      expect(intent, isNotNull);
      expect(intent!.parentLessonId, 'lesson-1');
      expect(intent.orderedExercises.map((exercise) => exercise.id), [
        'exercise-2',
        'exercise-3',
        'exercise-1',
      ]);
    });

    test('reindexes positions with contiguous one-based values', () {
      final current = [
        _exercise(id: 'exercise-1', position: 10),
        _exercise(id: 'exercise-2', position: 20),
        _exercise(id: 'exercise-3', position: 30),
      ];

      final intent = buildSameParentExerciseReorderIntent(
        parentLessonId: 'lesson-1',
        currentExercises: current,
        oldIndex: 2,
        newIndex: 0,
      );

      expect(intent!.orderedExercises.map((exercise) => exercise.position), [
        1,
        2,
        3,
      ]);
    });

    test('preserves exercise identity, parent, title, and timing', () {
      final current = [
        _exercise(
          id: 'exercise-1',
          title: 'Warmup',
          position: 1,
          unlockOffsetDays: 2,
        ),
        _exercise(
          id: 'exercise-2',
          title: 'Practice',
          position: 2,
          unlockOffsetDays: 5,
        ),
      ];

      final intent = buildSameParentExerciseReorderIntent(
        parentLessonId: 'lesson-1',
        currentExercises: current,
        oldIndex: 1,
        newIndex: 0,
      );

      expect(intent!.orderedExercises.first.id, 'exercise-2');
      expect(intent.orderedExercises.first.lessonId, 'lesson-1');
      expect(intent.orderedExercises.first.exerciseTitle, 'Practice');
      expect(intent.orderedExercises.first.unlockOffsetDays, 5);
    });

    test('does not mutate the input list or DTOs', () {
      final current = [
        _exercise(id: 'exercise-1', position: 1),
        _exercise(id: 'exercise-2', position: 2),
        _exercise(id: 'exercise-3', position: 3),
      ];
      final originalIds = current.map((exercise) => exercise.id).toList();
      final originalPositions = current
          .map((exercise) => exercise.position)
          .toList();

      final intent = buildSameParentExerciseReorderIntent(
        parentLessonId: 'lesson-1',
        currentExercises: current,
        oldIndex: 0,
        newIndex: 3,
      );

      expect(current.map((exercise) => exercise.id), originalIds);
      expect(current.map((exercise) => exercise.position), originalPositions);
      expect(intent!.orderedExercises, isNot(same(current)));
      expect(intent.orderedExercises.last, isNot(same(current.first)));
      expect(
        () => intent.orderedExercises.add(
          _exercise(id: 'exercise-4', position: 4),
        ),
        throwsUnsupportedError,
      );
    });

    test('rejects invalid indices', () {
      final current = [
        _exercise(id: 'exercise-1', position: 1),
        _exercise(id: 'exercise-2', position: 2),
      ];

      expect(
        () => buildSameParentExerciseReorderIntent(
          parentLessonId: 'lesson-1',
          currentExercises: current,
          oldIndex: -1,
          newIndex: 0,
        ),
        throwsRangeError,
      );
      expect(
        () => buildSameParentExerciseReorderIntent(
          parentLessonId: 'lesson-1',
          currentExercises: current,
          oldIndex: 0,
          newIndex: 3,
        ),
        throwsRangeError,
      );
    });

    test('rejects cross-parent exercises', () {
      final current = [
        _exercise(id: 'exercise-1', position: 1),
        _exercise(id: 'exercise-2', lessonId: 'lesson-2', position: 2),
      ];

      expect(
        () => buildSameParentExerciseReorderIntent(
          parentLessonId: 'lesson-1',
          currentExercises: current,
          oldIndex: 0,
          newIndex: 1,
        ),
        throwsArgumentError,
      );
    });

    test('empty and no-op reorder return no intent safely', () {
      expect(
        buildSameParentExerciseReorderIntent(
          parentLessonId: 'lesson-1',
          currentExercises: const <StudioLessonExercise>[],
          oldIndex: 0,
          newIndex: 0,
        ),
        isNull,
      );

      final current = [
        _exercise(id: 'exercise-1', position: 1),
        _exercise(id: 'exercise-2', position: 2),
      ];

      expect(
        buildSameParentExerciseReorderIntent(
          parentLessonId: 'lesson-1',
          currentExercises: current,
          oldIndex: 0,
          newIndex: 0,
        ),
        isNull,
      );
      expect(
        buildSameParentExerciseReorderIntent(
          parentLessonId: 'lesson-1',
          currentExercises: current,
          oldIndex: 0,
          newIndex: 1,
        ),
        isNull,
      );
    });

    test(
      'produces backend-compatible complete ordered exercises exactly once',
      () {
        final current = [
          _exercise(id: 'exercise-1', position: 1),
          _exercise(id: 'exercise-2', position: 2),
          _exercise(id: 'exercise-3', position: 3),
        ];

        final intent = buildSameParentExerciseReorderIntent(
          parentLessonId: 'lesson-1',
          currentExercises: current,
          oldIndex: 1,
          newIndex: 3,
        );

        final ids = intent!.orderedExercises.map((exercise) => exercise.id);
        expect(ids.toSet(), {'exercise-1', 'exercise-2', 'exercise-3'});
        expect(ids.length, 3);
        expect(intent.orderedExercises.map((exercise) => exercise.position), [
          1,
          2,
          3,
        ]);
      },
    );
  });
}

StudioLessonExercise _exercise({
  required String id,
  String lessonId = 'lesson-1',
  String? title,
  required int position,
  int unlockOffsetDays = 0,
}) {
  return StudioLessonExercise(
    id: id,
    lessonId: lessonId,
    exerciseTitle: title ?? 'Exercise $id',
    position: position,
    unlockOffsetDays: unlockOffsetDays,
  );
}
