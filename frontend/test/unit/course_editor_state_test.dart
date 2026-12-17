import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/studio/application/course_editor_state.dart';
import 'package:aveli/features/studio/domain/course_editor_tree.dart';

void main() {
  group('CourseEditorSelection', () {
    test('represents none', () {
      const selection = CourseEditorSelection.none();

      expect(selection.type, CourseEditorSelectionTargetType.none);
      expect(selection.isNone, isTrue);
      expect(selection.isLesson, isFalse);
      expect(selection.isExercise, isFalse);
      expect(selection.lessonId, isNull);
      expect(selection.parentLessonId, isNull);
      expect(selection.exerciseId, isNull);
      expect(selection.targetId, isNull);
      expect(selection.stableTargetKey, isNull);
      expect(selection.editingSessionTarget, isNull);
    });

    test('represents lesson selection', () {
      const selection = CourseEditorSelection.lesson('lesson-1');

      expect(selection.type, CourseEditorSelectionTargetType.lesson);
      expect(selection.isLesson, isTrue);
      expect(selection.lessonId, 'lesson-1');
      expect(selection.parentLessonId, isNull);
      expect(selection.exerciseId, isNull);
      expect(selection.targetId, 'lesson-1');
      expect(selection.stableTargetKey, 'lesson:lesson-1');
      expect(
        selection.editingSessionTarget,
        const EditingSessionTarget.lesson('lesson-1'),
      );
    });

    test('represents exercise selection with parent lesson id', () {
      const selection = CourseEditorSelection.exercise(
        parentLessonId: 'lesson-1',
        exerciseId: 'exercise-1',
      );

      expect(selection.type, CourseEditorSelectionTargetType.exercise);
      expect(selection.isExercise, isTrue);
      expect(selection.lessonId, 'lesson-1');
      expect(selection.parentLessonId, 'lesson-1');
      expect(selection.exerciseId, 'exercise-1');
      expect(selection.targetId, 'exercise-1');
      expect(selection.stableTargetKey, 'exercise:lesson-1:exercise-1');
      expect(
        selection.editingSessionTarget,
        const EditingSessionTarget.exercise(
          parentLessonId: 'lesson-1',
          exerciseId: 'exercise-1',
        ),
      );
    });

    test('supports stable keys and equality', () {
      const lessonA = CourseEditorSelection.lesson('lesson-1');
      const lessonB = CourseEditorSelection.lesson('lesson-1');
      const lessonC = CourseEditorSelection.lesson('lesson-2');
      const exerciseA = CourseEditorSelection.exercise(
        parentLessonId: 'lesson-1',
        exerciseId: 'exercise-1',
      );
      const exerciseB = CourseEditorSelection.exercise(
        parentLessonId: 'lesson-1',
        exerciseId: 'exercise-1',
      );
      const exerciseMovedParent = CourseEditorSelection.exercise(
        parentLessonId: 'lesson-2',
        exerciseId: 'exercise-1',
      );

      expect(lessonA, lessonB);
      expect(lessonA, isNot(lessonC));
      expect(exerciseA, exerciseB);
      expect(exerciseA, isNot(exerciseMovedParent));
      expect(lessonA.stableTargetKey, 'lesson:lesson-1');
      expect(exerciseA.stableTargetKey, 'exercise:lesson-1:exercise-1');
      expect(
        exerciseMovedParent.stableTargetKey,
        'exercise:lesson-2:exercise-1',
      );
    });

    test('reconciliation keeps a valid lesson', () {
      final tree = _tree();
      const selection = CourseEditorSelection.lesson('lesson-1');

      expect(selection.reconcileWithTree(tree), selection);
    });

    test('reconciliation keeps a valid exercise under its parent', () {
      final tree = _tree();
      const selection = CourseEditorSelection.exercise(
        parentLessonId: 'lesson-1',
        exerciseId: 'exercise-1',
      );

      expect(selection.reconcileWithTree(tree), selection);
    });

    test(
      'selected missing exercise falls back to parent lesson if present',
      () {
        final tree = _tree();
        const selection = CourseEditorSelection.exercise(
          parentLessonId: 'lesson-1',
          exerciseId: 'missing-exercise',
        );

        expect(
          selection.reconcileWithTree(tree),
          const CourseEditorSelection.lesson('lesson-1'),
        );
      },
    );

    test('selected missing lesson falls back to first lesson', () {
      final tree = _tree();
      const selection = CourseEditorSelection.lesson('missing-lesson');

      expect(
        selection.reconcileWithTree(tree),
        const CourseEditorSelection.lesson('lesson-1'),
      );
    });

    test('empty tree falls back to none', () {
      final tree = CourseEditorTree(courseId: 'course-1');

      expect(
        const CourseEditorSelection.lesson(
          'missing-lesson',
        ).reconcileWithTree(tree),
        const CourseEditorSelection.none(),
      );
      expect(
        CourseEditorSelection.defaultForTree(tree),
        const CourseEditorSelection.none(),
      );
    });
  });

  group('CourseEditorExpansionState', () {
    test('expands, collapses, and toggles lesson keys immutably', () {
      const collapsed = CourseEditorExpansionState.collapsed();
      final expanded = collapsed.expandLesson('lesson-1');
      final expandedAgain = expanded.expandLesson('lesson-1');
      final collapsedAgain = expandedAgain.collapseLesson('lesson-1');
      final toggledOpen = collapsedAgain.toggleLesson('lesson-2');
      final toggledClosed = toggledOpen.toggleLesson('lesson-2');

      expect(collapsed.expandedLessonKeys, isEmpty);
      expect(expanded.isLessonExpanded('lesson-1'), isTrue);
      expect(expanded.expandedLessonKeys, ['lesson:lesson-1']);
      expect(expandedAgain, expanded);
      expect(collapsedAgain, collapsed);
      expect(toggledOpen.expandedLessonKeys, ['lesson:lesson-2']);
      expect(toggledClosed, collapsed);
    });

    test('prunes expansion by valid lessons in the tree', () {
      final expansion = CourseEditorExpansionState(
        expandedLessonKeys: const [
          'lesson:lesson-1',
          'lesson:missing-lesson',
          'lesson:lesson-2',
        ],
      );

      expect(expansion.prune(_tree()).expandedLessonKeys, [
        'lesson:lesson-1',
        'lesson:lesson-2',
      ]);
    });

    test('never depends on position', () {
      final firstTree = _tree(
        lessons: [
          _lesson(id: 'lesson-1', position: 1),
          _lesson(id: 'lesson-2', position: 2),
        ],
      );
      final reorderedTree = _tree(
        lessons: [
          _lesson(id: 'lesson-2', position: 1),
          _lesson(id: 'lesson-1', position: 2),
        ],
      );
      final expansion = CourseEditorExpansionState().expandLesson('lesson-1');

      expect(firstTree.lessonById('lesson-1')!.stableKey, 'lesson:lesson-1');
      expect(
        reorderedTree.lessonById('lesson-1')!.stableKey,
        'lesson:lesson-1',
      );
      expect(expansion.prune(firstTree), expansion.prune(reorderedTree));
    });
  });

  group('CourseEditorStructureState', () {
    test('keeps raw DTO cache before builder boundary separate from tree', () {
      const state = CourseEditorStructureState.rawDtoCache();

      expect(state.phase, CourseEditorStructurePhase.rawDtoCache);
      expect(state.isBeforeBuilderBoundary, isTrue);
      expect(state.hasCanonicalTree, isFalse);
      expect(state.tree, isNull);
      expect(state.validation, isNull);
      expect(state.statistics, isNull);
    });

    test(
      'holds TreeBuildResult after builder boundary without loading state',
      () {
        final result = TreeBuildResult(
          tree: _tree(),
          validation: const CourseEditorTreeValidation.valid(),
        );
        final state = CourseEditorStructureState.built(buildResult: result);

        expect(state.phase, CourseEditorStructurePhase.canonicalTree);
        expect(state.isBeforeBuilderBoundary, isFalse);
        expect(state.hasCanonicalTree, isTrue);
        expect(state.tree, same(result.tree));
        expect(state.validation, same(result.validation));
        expect(state.statistics, same(result.statistics));
      },
    );
  });

  group('EditingSessionTarget', () {
    test('represents lesson target ownership', () {
      const target = EditingSessionTarget.lesson('lesson-1');

      expect(target.type, EditingSessionTargetType.lesson);
      expect(target.isLesson, isTrue);
      expect(target.isExercise, isFalse);
      expect(target.lessonId, 'lesson-1');
      expect(target.parentLessonId, isNull);
      expect(target.exerciseId, isNull);
      expect(target.targetId, 'lesson-1');
      expect(target.stableTargetKey, 'lesson:lesson-1');
      expect(
        target.toSelection(),
        const CourseEditorSelection.lesson('lesson-1'),
      );
    });

    test('represents exercise target ownership', () {
      const target = EditingSessionTarget.exercise(
        parentLessonId: 'lesson-1',
        exerciseId: 'exercise-1',
      );

      expect(target.type, EditingSessionTargetType.exercise);
      expect(target.isExercise, isTrue);
      expect(target.lessonId, 'lesson-1');
      expect(target.parentLessonId, 'lesson-1');
      expect(target.exerciseId, 'exercise-1');
      expect(target.targetId, 'exercise-1');
      expect(target.stableTargetKey, 'exercise:lesson-1:exercise-1');
      expect(
        target.toSelection(),
        const CourseEditorSelection.exercise(
          parentLessonId: 'lesson-1',
          exerciseId: 'exercise-1',
        ),
      );
    });
  });

  test('state scaffolding contains no presentation concepts', () {
    final source = File(
      'lib/features/studio/application/course_editor_state.dart',
    ).readAsStringSync();

    expect(source, isNot(contains("package:flutter/")));
    expect(source, isNot(contains("presentation/")));
    expect(source, isNot(contains("data/studio_models.dart")));
    for (final forbidden in const [
      'visibleRows',
      'indentation',
      'icons',
      'styling',
      'expandedRows',
      'selectedRow',
      'dirty',
      'saving',
      'loading',
      'errorText',
      'widget',
      'controller',
      'etag',
      'media',
      'drag',
      'preview',
      'displayNumber',
    ]) {
      expect(source, isNot(contains(forbidden)));
    }
  });
}

CourseEditorTree _tree({Iterable<LessonNode>? lessons}) {
  return CourseEditorTree(
    courseId: 'course-1',
    lessons:
        lessons ??
        [
          _lesson(
            id: 'lesson-1',
            position: 1,
            exercises: [
              _exercise(id: 'exercise-1', parentLessonId: 'lesson-1'),
            ],
          ),
          _lesson(id: 'lesson-2', position: 2),
        ],
  );
}

LessonNode _lesson({
  required String id,
  required int position,
  Iterable<ExerciseNode> exercises = const <ExerciseNode>[],
}) {
  return LessonNode(
    id: id,
    courseId: 'course-1',
    lessonTitle: 'Lesson $id',
    position: position,
    exercises: exercises,
  );
}

ExerciseNode _exercise({required String id, required String parentLessonId}) {
  return ExerciseNode(
    id: id,
    parentLessonId: parentLessonId,
    exerciseTitle: 'Exercise $id',
    position: 1,
    unlockOffsetDays: 0,
  );
}
