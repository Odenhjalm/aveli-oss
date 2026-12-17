import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/studio/application/course_editor_tree_builder.dart';
import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/domain/course_editor_tree.dart';

void main() {
  group('LessonEditorTreeBuilder', () {
    test('builds an empty course', () {
      final result = _build();

      expect(result.tree.courseId, 'course-1');
      expect(result.tree.lessons, isEmpty);
      expect(result.validation.isValid, isTrue);
      expect(result.statistics, const TreeBuildStatistics.empty());
    });

    test('builds a lesson with empty exercises', () {
      final result = _build(
        lessons: [_lesson()],
        exercisesByLessonId: {'lesson-1': <StudioLessonExercise>[]},
      );

      expect(result.tree.lessons.single.id, 'lesson-1');
      expect(result.tree.lessons.single.exercises, isEmpty);
      expect(result.validation.issues, isEmpty);
      expect(result.statistics.inputLessonCount, 1);
      expect(result.statistics.inputExerciseCount, 0);
      expect(result.statistics.builtLessonCount, 1);
      expect(result.statistics.builtExerciseCount, 0);
    });

    test('builds multiple lessons and exercises in deterministic order', () {
      final exercise1 = _exercise(
        id: 'exercise-1',
        lessonId: 'lesson-1',
        title: 'Breathe',
        position: 2,
      );
      final exercise2 = _exercise(
        id: 'exercise-2',
        lessonId: 'lesson-1',
        title: 'Arrive',
        position: 1,
      );
      final result = _build(
        lessons: [
          _lesson(id: 'lesson-2', title: 'Second', position: 2),
          _lesson(id: 'lesson-1', title: 'First', position: 1),
        ],
        exercisesByLessonId: {
          'lesson-1': [exercise1, exercise2],
          'lesson-2': [
            _exercise(
              id: 'exercise-3',
              lessonId: 'lesson-2',
              title: 'Reflect',
              position: 1,
            ),
          ],
        },
      );

      expect(result.tree.lessons.map((lesson) => lesson.id), [
        'lesson-1',
        'lesson-2',
      ]);
      expect(
        result.tree.lessons.first.exercises.map((exercise) => exercise.id),
        ['exercise-2', 'exercise-1'],
      );
      expect(result.validation.isValid, isTrue);
    });

    test('produces identical output for shuffled input', () {
      final lessonsA = [
        _lesson(id: 'lesson-2', title: 'Second', position: 2),
        _lesson(id: 'lesson-1', title: 'First', position: 1),
      ];
      final exercisesA = {
        'lesson-2': [
          _exercise(id: 'exercise-3', lessonId: 'lesson-2', position: 1),
        ],
        'lesson-1': [
          _exercise(id: 'exercise-2', lessonId: 'lesson-1', position: 2),
          _exercise(id: 'exercise-1', lessonId: 'lesson-1', position: 1),
        ],
      };
      final lessonsB = lessonsA.reversed.toList();
      final exercisesB = {
        'lesson-1': exercisesA['lesson-1']!.reversed.toList(),
        'lesson-2': exercisesA['lesson-2']!.toList(),
      };

      final resultA = _build(
        lessons: lessonsA,
        exercisesByLessonId: exercisesA,
      );
      final resultB = _build(
        lessons: lessonsB,
        exercisesByLessonId: exercisesB,
      );

      expect(resultB.tree, resultA.tree);
      expect(resultB.validation, resultA.validation);
      expect(resultB.statistics, resultA.statistics);
      expect(resultB, resultA);
    });

    test('excludes every duplicate lesson id without choosing a winner', () {
      final result = _build(
        lessons: [
          _lesson(id: 'lesson-1', title: 'Original', position: 1),
          _lesson(id: 'lesson-1', title: 'Duplicate', position: 2),
        ],
      );

      expect(result.tree.lessons, isEmpty);
      expect(
        _issuesOf(
          result,
          CourseEditorTreeValidationIssueType.duplicateLessonId,
        ),
        hasLength(2),
      );
      expect(result.statistics.excludedLessonCount, 2);
      expect(result.statistics.builtLessonCount, 0);
    });

    test('excludes every duplicate exercise id without choosing a winner', () {
      final result = _build(
        lessons: [
          _lesson(id: 'lesson-1', position: 1),
          _lesson(id: 'lesson-2', position: 2),
        ],
        exercisesByLessonId: {
          'lesson-1': [
            _exercise(id: 'exercise-1', lessonId: 'lesson-1', position: 1),
          ],
          'lesson-2': [
            _exercise(id: 'exercise-1', lessonId: 'lesson-2', position: 1),
          ],
        },
      );

      expect(result.tree.lessons.expand((lesson) => lesson.exercises), isEmpty);
      expect(
        _issuesOf(
          result,
          CourseEditorTreeValidationIssueType.duplicateExerciseId,
        ),
        hasLength(2),
      );
      expect(result.statistics.excludedExerciseCount, 2);
    });

    test('reports orphan exercises and keeps them out of the tree', () {
      final result = _build(
        exercisesByLessonId: {
          'missing-lesson': [
            _exercise(id: 'exercise-1', lessonId: 'missing-lesson'),
          ],
        },
      );

      expect(result.tree.lessons, isEmpty);
      final issues = _issuesOf(
        result,
        CourseEditorTreeValidationIssueType.orphanExercise,
      );
      expect(issues, hasLength(1));
      expect(issues.single.exerciseId, 'exercise-1');
      expect(issues.single.parentLessonId, 'missing-lesson');
      expect(result.statistics.excludedExerciseCount, 1);
    });

    test('reports parent key mismatch and attaches to neither parent', () {
      final result = _build(
        lessons: [
          _lesson(id: 'lesson-1', position: 1),
          _lesson(id: 'lesson-2', position: 2),
        ],
        exercisesByLessonId: {
          'lesson-1': [_exercise(id: 'exercise-1', lessonId: 'lesson-2')],
        },
      );

      expect(result.tree.exercisesForLesson('lesson-1'), isEmpty);
      expect(result.tree.exercisesForLesson('lesson-2'), isEmpty);
      final issues = _issuesOf(
        result,
        CourseEditorTreeValidationIssueType.parentKeyMismatch,
      );
      expect(issues, hasLength(1));
      expect(issues.single.expectedParentLessonId, 'lesson-1');
      expect(issues.single.actualParentLessonId, 'lesson-2');
    });

    test('excludes invalid lesson positions', () {
      final result = _build(lessons: [_lesson(position: 0)]);

      expect(result.tree.lessons, isEmpty);
      final issues = _issuesOf(
        result,
        CourseEditorTreeValidationIssueType.invalidLessonPosition,
      );
      expect(issues, hasLength(1));
      expect(issues.single.severity, ValidationSeverity.error);
      expect(issues.single.position, 0);
    });

    test('excludes invalid exercise positions', () {
      final result = _build(
        lessons: [_lesson()],
        exercisesByLessonId: {
          'lesson-1': [_exercise(id: 'exercise-1', position: 0)],
        },
      );

      expect(result.tree.lessons.single.exercises, isEmpty);
      final issues = _issuesOf(
        result,
        CourseEditorTreeValidationIssueType.invalidExercisePosition,
      );
      expect(issues, hasLength(1));
      expect(issues.single.severity, ValidationSeverity.error);
      expect(issues.single.position, 0);
    });

    test('excludes duplicate sibling lesson positions', () {
      final result = _build(
        lessons: [
          _lesson(id: 'lesson-1', position: 1),
          _lesson(id: 'lesson-2', position: 1),
        ],
      );

      expect(result.tree.lessons, isEmpty);
      final issues = _issuesOf(
        result,
        CourseEditorTreeValidationIssueType.duplicateSiblingPosition,
      );
      expect(issues, hasLength(2));
      expect(issues.map((issue) => issue.lessonId), ['lesson-1', 'lesson-2']);
    });

    test('excludes duplicate sibling exercise positions', () {
      final result = _build(
        lessons: [_lesson()],
        exercisesByLessonId: {
          'lesson-1': [
            _exercise(id: 'exercise-1', position: 1),
            _exercise(id: 'exercise-2', position: 1),
          ],
        },
      );

      expect(result.tree.lessons.single.exercises, isEmpty);
      final issues = _issuesOf(
        result,
        CourseEditorTreeValidationIssueType.duplicateSiblingPosition,
      ).where((issue) => issue.exerciseId != null);
      expect(issues, hasLength(2));
      expect(issues.map((issue) => issue.exerciseId), [
        'exercise-1',
        'exercise-2',
      ]);
    });

    test('warns about non-contiguous lesson positions without normalizing', () {
      final result = _build(
        lessons: [
          _lesson(id: 'lesson-1', position: 2),
          _lesson(id: 'lesson-2', position: 3),
        ],
      );

      expect(result.tree.lessons.map((lesson) => lesson.position), [2, 3]);
      final issues = _issuesOf(
        result,
        CourseEditorTreeValidationIssueType.nonContiguousSiblingPositions,
      );
      expect(issues, hasLength(1));
      expect(issues.single.severity, ValidationSeverity.warning);
      expect(issues.single.parentLessonId, isNull);
      expect(result.validation.hasErrors, isFalse);
      expect(result.validation.hasWarnings, isTrue);
    });

    test(
      'warns about non-contiguous exercise positions without normalizing',
      () {
        final result = _build(
          lessons: [_lesson()],
          exercisesByLessonId: {
            'lesson-1': [
              _exercise(id: 'exercise-1', position: 1),
              _exercise(id: 'exercise-2', position: 3),
            ],
          },
        );

        expect(
          result.tree.lessons.single.exercises.map(
            (exercise) => exercise.position,
          ),
          [1, 3],
        );
        final issues = _issuesOf(
          result,
          CourseEditorTreeValidationIssueType.nonContiguousSiblingPositions,
        );
        expect(issues, hasLength(1));
        expect(issues.single.severity, ValidationSeverity.warning);
        expect(issues.single.parentLessonId, 'lesson-1');
      },
    );

    test('reports exercises excluded because their parent is excluded', () {
      final result = _build(
        lessons: [_lesson(id: 'lesson-1', position: 0)],
        exercisesByLessonId: {
          'lesson-1': [_exercise(id: 'exercise-1', lessonId: 'lesson-1')],
        },
      );

      expect(result.tree.lessons, isEmpty);
      expect(
        _issuesOf(
          result,
          CourseEditorTreeValidationIssueType.invalidLessonPosition,
        ),
        hasLength(1),
      );
      expect(
        _issuesOf(result, CourseEditorTreeValidationIssueType.orphanExercise),
        hasLength(1),
      );
      expect(result.statistics.excludedLessonCount, 1);
      expect(result.statistics.excludedExerciseCount, 1);
    });

    test('produces complete immutable build statistics', () {
      final result = _build(
        lessons: [
          _lesson(id: 'lesson-1', position: 1),
          _lesson(id: 'lesson-2', position: 0),
        ],
        exercisesByLessonId: {
          'lesson-1': [_exercise(id: 'exercise-1', lessonId: 'lesson-1')],
          'lesson-2': [_exercise(id: 'exercise-2', lessonId: 'lesson-2')],
        },
      );

      expect(
        result.statistics,
        const TreeBuildStatistics(
          inputLessonCount: 2,
          inputExerciseCount: 2,
          builtLessonCount: 1,
          builtExerciseCount: 1,
          excludedLessonCount: 1,
          excludedExerciseCount: 1,
          validationIssueCount: 2,
          errorCount: 2,
          warningCount: 0,
          infoCount: 0,
        ),
      );
      expect(
        TreeBuildStatistics.fromJson(result.statistics.toJson()),
        result.statistics,
      );
    });

    test(
      'does not mutate DTO collections or let later mutations affect output',
      () {
        final lessons = <LessonStudio>[_lesson(id: 'lesson-1', position: 1)];
        final exercises = <StudioLessonExercise>[
          _exercise(id: 'exercise-1', lessonId: 'lesson-1'),
        ];
        final exercisesByLessonId = {'lesson-1': exercises};

        final result = _build(
          lessons: lessons,
          exercisesByLessonId: exercisesByLessonId,
        );

        expect(lessons.map((lesson) => lesson.id), ['lesson-1']);
        expect(exercises.map((exercise) => exercise.id), ['exercise-1']);
        expect(exercisesByLessonId.keys, ['lesson-1']);

        lessons.add(_lesson(id: 'lesson-2', position: 2));
        exercises.add(
          _exercise(id: 'exercise-2', lessonId: 'lesson-1', position: 2),
        );
        exercisesByLessonId['lesson-2'] = [
          _exercise(id: 'exercise-3', lessonId: 'lesson-2'),
        ];

        expect(result.tree.lessons.map((lesson) => lesson.id), ['lesson-1']);
        expect(
          result.tree.lessons.single.exercises.map((exercise) => exercise.id),
          ['exercise-1'],
        );
      },
    );

    test('returns immutable model and validation collections', () {
      final result = _build(lessons: [_lesson()]);

      expect(
        () => result.tree.lessons.add(_lessonNode(id: 'lesson-2')),
        throwsA(isA<UnsupportedError>()),
      );
      expect(
        () => result.validation.issues.add(
          const CourseEditorTreeValidationIssue(
            type: CourseEditorTreeValidationIssueType.orphanExercise,
            severity: ValidationSeverity.error,
          ),
        ),
        throwsA(isA<UnsupportedError>()),
      );
    });

    test('preserves stable keys across reorder input', () {
      final resultA = _build(
        lessons: [_lesson(id: 'lesson-1', position: 1)],
        exercisesByLessonId: {
          'lesson-1': [
            _exercise(id: 'exercise-1', lessonId: 'lesson-1', position: 1),
          ],
        },
      );
      final resultB = _build(
        lessons: [_lesson(id: 'lesson-1', position: 2)],
        exercisesByLessonId: {
          'lesson-1': [
            _exercise(id: 'exercise-1', lessonId: 'lesson-1', position: 4),
          ],
        },
      );

      expect(resultA.tree.lessons.single.stableKey, 'lesson:lesson-1');
      expect(resultB.tree.lessons.single.stableKey, 'lesson:lesson-1');
      expect(
        resultA.tree.lessons.single.exercises.single.stableKey,
        'exercise:lesson-1:exercise-1',
      );
      expect(
        resultB.tree.lessons.single.exercises.single.stableKey,
        'exercise:lesson-1:exercise-1',
      );
    });
  });
}

TreeBuildResult _build({
  Iterable<LessonStudio> lessons = const <LessonStudio>[],
  Map<String, List<StudioLessonExercise>> exercisesByLessonId =
      const <String, List<StudioLessonExercise>>{},
}) {
  return LessonEditorTreeBuilder.build(
    courseId: 'course-1',
    lessons: lessons,
    exercisesByLessonId: exercisesByLessonId,
  );
}

LessonStudio _lesson({
  String id = 'lesson-1',
  String courseId = 'course-1',
  String title = 'Lesson one',
  int position = 1,
}) {
  return LessonStudio(
    id: id,
    courseId: courseId,
    lessonTitle: title,
    position: position,
  );
}

StudioLessonExercise _exercise({
  String id = 'exercise-1',
  String lessonId = 'lesson-1',
  String title = 'Exercise one',
  int position = 1,
  int unlockOffsetDays = 0,
}) {
  return StudioLessonExercise(
    id: id,
    lessonId: lessonId,
    exerciseTitle: title,
    position: position,
    unlockOffsetDays: unlockOffsetDays,
  );
}

LessonNode _lessonNode({required String id}) {
  return LessonNode(
    id: id,
    courseId: 'course-1',
    lessonTitle: 'Lesson node',
    position: 1,
  );
}

List<CourseEditorTreeValidationIssue> _issuesOf(
  TreeBuildResult result,
  CourseEditorTreeValidationIssueType type,
) {
  return result.validation.issuesOfType(type).toList();
}
