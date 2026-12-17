import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/studio/domain/course_editor_tree.dart';

void main() {
  group('CourseEditorTree', () {
    test('accepts an empty course', () {
      final tree = CourseEditorTree(courseId: 'course-1');

      expect(tree.courseId, 'course-1');
      expect(tree.lessons, isEmpty);
      expect(tree.lessonById('missing'), isNull);
      expect(tree.exerciseById('missing'), isNull);
      expect(tree.exerciseByStableKey('exercise:lesson-1:exercise-1'), isNull);
      expect(tree.exercisesForLesson('missing'), isEmpty);
      expect(tree.toJson(), {'course_id': 'course-1', 'lessons': <Object?>[]});
    });

    test('accepts a lesson with zero exercises', () {
      final lesson = LessonNode(
        id: 'lesson-1',
        courseId: 'course-1',
        lessonTitle: 'Lesson one',
        position: 1,
      );
      final tree = CourseEditorTree(courseId: 'course-1', lessons: [lesson]);

      expect(tree.lessons, [lesson]);
      expect(tree.lessonById('lesson-1'), same(lesson));
      expect(tree.exercisesForLesson('lesson-1'), isEmpty);
      expect(lesson.stableKey, 'lesson:lesson-1');
    });

    test('accepts a lesson with many exercises and preserves order', () {
      final exercise1 = _exercise(id: 'exercise-1', position: 1);
      final exercise2 = _exercise(id: 'exercise-2', position: 2);
      final exercise3 = _exercise(id: 'exercise-3', position: 3);
      final lesson = LessonNode(
        id: 'lesson-1',
        courseId: 'course-1',
        lessonTitle: 'Lesson one',
        position: 1,
        exercises: [exercise1, exercise2, exercise3],
      );
      final tree = CourseEditorTree(courseId: 'course-1', lessons: [lesson]);

      expect(lesson.exercises, [exercise1, exercise2, exercise3]);
      expect(tree.exercisesForLesson('lesson-1'), [
        exercise1,
        exercise2,
        exercise3,
      ]);
      expect(tree.exerciseById('exercise-2'), same(exercise2));
      expect(
        tree.exerciseByStableKey('exercise:lesson-1:exercise-3'),
        same(exercise3),
      );
    });

    test('accepts multiple lessons and preserves lesson order', () {
      final lesson1 = _lesson(id: 'lesson-1', position: 1);
      final lesson2 = _lesson(
        id: 'lesson-2',
        title: 'Lesson two',
        position: 2,
        exercises: [_exercise(id: 'exercise-2', parentLessonId: 'lesson-2')],
      );
      final lesson3 = _lesson(
        id: 'lesson-3',
        title: 'Lesson three',
        position: 3,
      );
      final tree = CourseEditorTree(
        courseId: 'course-1',
        lessons: [lesson1, lesson2, lesson3],
      );

      expect(tree.lessons.map((lesson) => lesson.id), [
        'lesson-1',
        'lesson-2',
        'lesson-3',
      ]);
      expect(tree.lessonById('lesson-2'), same(lesson2));
      expect(tree.containsLesson('lesson-3'), isTrue);
      expect(tree.containsExercise('exercise-2'), isTrue);
      expect(
        tree.exercisesForLesson('lesson-2').single.parentLessonId,
        'lesson-2',
      );
    });

    test('exposes immutable model lists', () {
      final sourceExercises = <ExerciseNode>[_exercise(id: 'exercise-1')];
      final lesson = _lesson(exercises: sourceExercises);
      sourceExercises.add(_exercise(id: 'exercise-2', position: 2));

      final sourceLessons = <LessonNode>[lesson];
      final tree = CourseEditorTree(
        courseId: 'course-1',
        lessons: sourceLessons,
      );
      sourceLessons.add(_lesson(id: 'lesson-2', position: 2));

      expect(lesson.exercises.map((exercise) => exercise.id), ['exercise-1']);
      expect(tree.lessons.map((item) => item.id), ['lesson-1']);
      expect(
        () => lesson.exercises.add(_exercise(id: 'exercise-3', position: 3)),
        throwsA(isA<UnsupportedError>()),
      );
      expect(
        () => tree.lessons.add(_lesson(id: 'lesson-3', position: 3)),
        throwsA(isA<UnsupportedError>()),
      );
      expect(
        () => tree
            .exercisesForLesson('lesson-1')
            .add(_exercise(id: 'exercise-4', position: 4)),
        throwsA(isA<UnsupportedError>()),
      );
    });

    test('supports equality for trees, lessons, and exercises', () {
      final treeA = CourseEditorTree(
        courseId: 'course-1',
        lessons: [
          _lesson(exercises: [_exercise(id: 'exercise-1')]),
        ],
      );
      final treeB = CourseEditorTree(
        courseId: 'course-1',
        lessons: [
          _lesson(exercises: [_exercise(id: 'exercise-1')]),
        ],
      );
      final treeC = CourseEditorTree(
        courseId: 'course-1',
        lessons: [
          _lesson(exercises: [_exercise(id: 'exercise-2')]),
        ],
      );

      expect(_exercise(id: 'exercise-1'), _exercise(id: 'exercise-1'));
      expect(_lesson(), _lesson());
      expect(treeA, treeB);
      expect(treeA, isNot(treeC));
    });

    test('stable keys never depend on display order', () {
      final lessonAtFirstPosition = _lesson(id: 'lesson-1', position: 1);
      final lessonAtLaterPosition = _lesson(id: 'lesson-1', position: 9);
      final exerciseAtFirstPosition = _exercise(
        id: 'exercise-1',
        parentLessonId: 'lesson-1',
        position: 1,
      );
      final exerciseAtLaterPosition = _exercise(
        id: 'exercise-1',
        parentLessonId: 'lesson-1',
        position: 9,
        unlockOffsetDays: 4,
      );

      expect(lessonAtFirstPosition.stableKey, 'lesson:lesson-1');
      expect(lessonAtLaterPosition.stableKey, lessonAtFirstPosition.stableKey);
      expect(exerciseAtFirstPosition.stableKey, 'exercise:lesson-1:exercise-1');
      expect(
        exerciseAtLaterPosition.stableKey,
        exerciseAtFirstPosition.stableKey,
      );
    });

    test('lookup helpers do not hide duplicate ids as unique matches', () {
      final lessonA = _lesson(id: 'lesson-1', position: 1);
      final lessonB = _lesson(id: 'lesson-1', title: 'Duplicate', position: 2);
      final exerciseA = _exercise(id: 'exercise-1', parentLessonId: 'lesson-1');
      final exerciseB = _exercise(id: 'exercise-1', parentLessonId: 'lesson-2');
      final tree = CourseEditorTree(
        courseId: 'course-1',
        lessons: [
          lessonA,
          lessonB,
          _lesson(id: 'lesson-2', position: 3, exercises: [exerciseB]),
          _lesson(id: 'lesson-3', position: 4, exercises: [exerciseA]),
        ],
      );

      expect(tree.lessonById('lesson-1'), isNull);
      expect(tree.exerciseById('exercise-1'), isNull);
      expect(
        tree.exerciseByStableKey('exercise:lesson-2:exercise-1'),
        same(exerciseB),
      );
      expect(tree.exercisesForLesson('lesson-1'), isEmpty);
    });

    test('serializes and parses the domain model canonically', () {
      final tree = CourseEditorTree(
        courseId: 'course-1',
        lessons: [
          _lesson(
            exercises: [
              _exercise(id: 'exercise-1'),
              _exercise(id: 'exercise-2', position: 2, unlockOffsetDays: 3),
            ],
          ),
        ],
      );

      expect(tree.toJson(), {
        'course_id': 'course-1',
        'lessons': [
          {
            'id': 'lesson-1',
            'course_id': 'course-1',
            'lesson_title': 'Lesson one',
            'position': 1,
            'stable_key': 'lesson:lesson-1',
            'exercises': [
              {
                'id': 'exercise-1',
                'parent_lesson_id': 'lesson-1',
                'exercise_title': 'Exercise one',
                'position': 1,
                'unlock_offset_days': 0,
                'stable_key': 'exercise:lesson-1:exercise-1',
              },
              {
                'id': 'exercise-2',
                'parent_lesson_id': 'lesson-1',
                'exercise_title': 'Exercise one',
                'position': 2,
                'unlock_offset_days': 3,
                'stable_key': 'exercise:lesson-1:exercise-2',
              },
            ],
          },
        ],
      });
      expect(CourseEditorTree.fromJson(tree.toJson()), tree);
      expect(jsonDecode(jsonEncode(tree.toJson())), tree.toJson());
    });

    test(
      'tree serialization keeps validation and presentation concepts out',
      () {
        final tree = CourseEditorTree(
          courseId: 'course-1',
          lessons: [
            _lesson(exercises: [_exercise(id: 'exercise-1')]),
          ],
        );
        final encoded = jsonEncode(tree.toJson());

        expect(tree.toJson().containsKey('validation'), isFalse);
        for (final forbidden in const [
          'visibleRows',
          'indentation',
          'icons',
          'styling',
          'expansionState',
          'selectionState',
          'editingState',
          'loadingState',
          'dirtyState',
          'dragState',
          'errorUiState',
          'widgetState',
          'lessonDisplayNumber',
          'exerciseDisplayNumber',
        ]) {
          expect(encoded, isNot(contains(forbidden)));
        }
      },
    );
  });

  group('CourseEditorTreeValidation', () {
    test('defines the required issue types', () {
      expect(
        CourseEditorTreeValidationIssueType.values.map((value) => value.name),
        [
          'orphanExercise',
          'duplicateLessonId',
          'duplicateExerciseId',
          'parentKeyMismatch',
          'invalidLessonPosition',
          'invalidExercisePosition',
          'duplicateSiblingPosition',
          'nonContiguousSiblingPositions',
        ],
      );
    });

    test('defines validation severity enum values', () {
      expect(ValidationSeverity.values.map((value) => value.name), [
        'error',
        'warning',
        'info',
      ]);
      expect(ValidationSeverity.error.toJson(), 'error');
      expect(
        ValidationSeverity.fromJson('warning'),
        ValidationSeverity.warning,
      );
    });

    test('stores typed validation issues separately from the tree', () {
      const error = CourseEditorTreeValidationIssue(
        type: CourseEditorTreeValidationIssueType.orphanExercise,
        severity: ValidationSeverity.error,
        courseId: 'course-1',
        exerciseId: 'exercise-orphan',
        parentLessonId: 'missing-lesson',
      );
      const warning = CourseEditorTreeValidationIssue(
        type: CourseEditorTreeValidationIssueType.nonContiguousSiblingPositions,
        severity: ValidationSeverity.warning,
        lessonId: 'lesson-1',
      );
      const info = CourseEditorTreeValidationIssue(
        type: CourseEditorTreeValidationIssueType.parentKeyMismatch,
        severity: ValidationSeverity.info,
        expectedParentLessonId: 'lesson-1',
        actualParentLessonId: 'lesson-2',
        stableKey: 'exercise:lesson-1:exercise-1',
      );
      final validation = CourseEditorTreeValidation(
        issues: const [error, warning, info],
      );
      final tree = CourseEditorTree(courseId: 'course-1');
      final result = TreeBuildResult(tree: tree, validation: validation);

      expect(validation.issues, [error, warning, info]);
      expect(validation.hasErrors, isTrue);
      expect(validation.hasWarnings, isTrue);
      expect(validation.isValid, isFalse);
      expect(validation.issuesWithSeverity(ValidationSeverity.error), [error]);
      expect(
        validation.issuesOfType(
          CourseEditorTreeValidationIssueType.parentKeyMismatch,
        ),
        [info],
      );
      expect(result.tree, same(tree));
      expect(result.validation, same(validation));
    });

    test('supports valid empty validation and immutable issue lists', () {
      const validation = CourseEditorTreeValidation.valid();

      expect(validation.issues, isEmpty);
      expect(validation.hasErrors, isFalse);
      expect(validation.hasWarnings, isFalse);
      expect(validation.isValid, isTrue);
      expect(
        () => validation.issues.add(
          const CourseEditorTreeValidationIssue(
            type: CourseEditorTreeValidationIssueType.duplicateExerciseId,
            severity: ValidationSeverity.error,
          ),
        ),
        throwsA(isA<UnsupportedError>()),
      );
    });

    test('supports equality for validation issues and validation', () {
      const issueA = CourseEditorTreeValidationIssue(
        type: CourseEditorTreeValidationIssueType.invalidLessonPosition,
        severity: ValidationSeverity.error,
        lessonId: 'lesson-1',
        position: 0,
      );
      const issueB = CourseEditorTreeValidationIssue(
        type: CourseEditorTreeValidationIssueType.invalidLessonPosition,
        severity: ValidationSeverity.error,
        lessonId: 'lesson-1',
        position: 0,
      );
      const issueC = CourseEditorTreeValidationIssue(
        type: CourseEditorTreeValidationIssueType.invalidExercisePosition,
        severity: ValidationSeverity.error,
        exerciseId: 'exercise-1',
        position: 0,
      );

      expect(issueA, issueB);
      expect(issueA, isNot(issueC));
      expect(
        CourseEditorTreeValidation(issues: const [issueA]),
        CourseEditorTreeValidation(issues: const [issueB]),
      );
    });

    test('serializes and parses validation issues', () {
      const issue = CourseEditorTreeValidationIssue(
        type: CourseEditorTreeValidationIssueType.duplicateSiblingPosition,
        severity: ValidationSeverity.error,
        courseId: 'course-1',
        lessonId: 'lesson-1',
        exerciseId: 'exercise-1',
        parentLessonId: 'lesson-1',
        position: 2,
      );
      final validation = CourseEditorTreeValidation(issues: const [issue]);
      final json = validation.toJson();

      expect(json, {
        'issues': [
          {
            'type': 'duplicateSiblingPosition',
            'severity': 'error',
            'course_id': 'course-1',
            'lesson_id': 'lesson-1',
            'exercise_id': 'exercise-1',
            'parent_lesson_id': 'lesson-1',
            'position': 2,
          },
        ],
      });
      expect(CourseEditorTreeValidation.fromJson(json), validation);
      expect(jsonDecode(jsonEncode(json)), json);
    });
  });

  group('TreeBuildResult', () {
    test('contains tree and validation without owning builder behavior', () {
      final tree = CourseEditorTree(
        courseId: 'course-1',
        lessons: [
          _lesson(exercises: [_exercise(id: 'exercise-1')]),
        ],
      );
      final validation = CourseEditorTreeValidation(
        issues: const [
          CourseEditorTreeValidationIssue(
            type: CourseEditorTreeValidationIssueType.duplicateLessonId,
            severity: ValidationSeverity.error,
            lessonId: 'lesson-1',
          ),
        ],
      );
      final result = TreeBuildResult(tree: tree, validation: validation);

      expect(result.tree, isA<CourseEditorTree>());
      expect(result.validation, isA<CourseEditorTreeValidation>());
      expect(result.tree, tree);
      expect(result.validation, validation);
      expect(TreeBuildResult.fromJson(result.toJson()), result);
    });
  });
}

LessonNode _lesson({
  String id = 'lesson-1',
  String courseId = 'course-1',
  String title = 'Lesson one',
  int position = 1,
  Iterable<ExerciseNode> exercises = const <ExerciseNode>[],
}) {
  return LessonNode(
    id: id,
    courseId: courseId,
    lessonTitle: title,
    position: position,
    exercises: exercises,
  );
}

ExerciseNode _exercise({
  String id = 'exercise-1',
  String parentLessonId = 'lesson-1',
  String title = 'Exercise one',
  int position = 1,
  int unlockOffsetDays = 0,
}) {
  return ExerciseNode(
    id: id,
    parentLessonId: parentLessonId,
    exerciseTitle: title,
    position: position,
    unlockOffsetDays: unlockOffsetDays,
  );
}
