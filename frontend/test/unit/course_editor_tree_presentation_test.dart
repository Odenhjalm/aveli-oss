import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/studio/application/course_editor_state.dart';
import 'package:aveli/features/studio/application/course_editor_tree_presentation.dart';
import 'package:aveli/features/studio/domain/course_editor_tree.dart';

void main() {
  group('CourseEditorTreePresentation', () {
    test('empty tree yields empty visible rows', () {
      final presentation = CourseEditorTreePresentation.fromTree(
        CourseEditorTree(courseId: 'course-1'),
      );

      expect(presentation.visibleRows, isEmpty);
      expect(presentation.isEmpty, isTrue);
      expect(presentation.isNotEmpty, isFalse);
      expect(presentation.length, 0);
    });

    test('one lesson with no exercises yields one lesson row', () {
      final presentation = CourseEditorTreePresentation.fromTree(
        _tree(
          lessons: [_lesson(id: 'lesson-1', title: 'Intro')],
        ),
      );

      expect(presentation.visibleRows, [
        const CourseEditorLessonRow(
          stableKey: 'lesson:lesson-1',
          lessonId: 'lesson-1',
          displayNumber: 1,
          title: 'Intro',
          isExpanded: true,
          exerciseCount: 0,
        ),
      ]);
      final row = presentation.visibleRows.single;
      expect(row.type, CourseEditorVisibleRowType.lesson);
      expect(row.lessonId, 'lesson-1');
      expect(row.parentLessonId, isNull);
      expect(row.exerciseId, isNull);
      expect(row.depth, 0);
      expect(row.unlockOffsetDays, isNull);
    });

    test('one lesson with many exercises yields local exercise rows', () {
      final presentation = CourseEditorTreePresentation.fromTree(
        _tree(
          lessons: [
            _lesson(
              id: 'lesson-1',
              exercises: [
                _exercise(
                  id: 'exercise-1',
                  parentLessonId: 'lesson-1',
                  title: 'First exercise',
                  unlockOffsetDays: 0,
                ),
                _exercise(
                  id: 'exercise-2',
                  parentLessonId: 'lesson-1',
                  title: 'Second exercise',
                  unlockOffsetDays: 3,
                ),
              ],
            ),
          ],
        ),
      );

      expect(presentation.visibleRows.map((row) => row.stableKey), [
        'lesson:lesson-1',
        'exercise:lesson-1:exercise-1',
        'exercise:lesson-1:exercise-2',
      ]);
      expect(presentation.visibleRows.map((row) => row.displayNumber), [
        1,
        1,
        2,
      ]);
      final lessonRow = presentation.lessonRows.single;
      expect(lessonRow.isExpanded, isTrue);
      expect(lessonRow.exerciseCount, 2);
      final exerciseRow = presentation.visibleRows.last;
      expect(exerciseRow.type, CourseEditorVisibleRowType.exercise);
      expect(exerciseRow.lessonId, 'lesson-1');
      expect(exerciseRow.parentLessonId, 'lesson-1');
      expect(exerciseRow.exerciseId, 'exercise-2');
      expect(exerciseRow.depth, 1);
      expect(exerciseRow.title, 'Second exercise');
      expect(exerciseRow.unlockOffsetDays, 3);
    });

    test('multiple lessons follow tree order', () {
      final presentation = CourseEditorTreePresentation.fromTree(
        _tree(
          lessons: [
            _lesson(id: 'lesson-1', title: 'First', position: 1),
            _lesson(id: 'lesson-2', title: 'Second', position: 2),
            _lesson(id: 'lesson-3', title: 'Third', position: 3),
          ],
        ),
      );

      expect(presentation.visibleRows.map((row) => row.lessonId), [
        'lesson-1',
        'lesson-2',
        'lesson-3',
      ]);
      expect(presentation.visibleRows.map((row) => row.displayNumber), [
        1,
        2,
        3,
      ]);
    });

    test('multiple exercises under multiple lessons remain nested locally', () {
      final presentation = CourseEditorTreePresentation.fromTree(
        _tree(
          lessons: [
            _lesson(
              id: 'lesson-1',
              title: 'First lesson',
              exercises: [
                _exercise(id: 'exercise-1', parentLessonId: 'lesson-1'),
                _exercise(
                  id: 'exercise-2',
                  parentLessonId: 'lesson-1',
                  title: 'Exercise two',
                ),
              ],
            ),
            _lesson(
              id: 'lesson-2',
              title: 'Second lesson',
              exercises: [
                _exercise(
                  id: 'exercise-3',
                  parentLessonId: 'lesson-2',
                  title: 'Exercise three',
                ),
              ],
            ),
          ],
        ),
      );

      expect(presentation.visibleRows.map((row) => row.stableKey), [
        'lesson:lesson-1',
        'exercise:lesson-1:exercise-1',
        'exercise:lesson-1:exercise-2',
        'lesson:lesson-2',
        'exercise:lesson-2:exercise-3',
      ]);
      expect(presentation.visibleRows.map((row) => row.displayNumber), [
        1,
        1,
        2,
        2,
        1,
      ]);
      expect(presentation.lessonRows.map((row) => row.lessonId), [
        'lesson-1',
        'lesson-2',
      ]);
      expect(
        presentation
            .exerciseRowsForLesson('lesson-1')
            .map((row) => row.exerciseId),
        ['exercise-1', 'exercise-2'],
      );
      expect(
        presentation
            .exerciseRowsForLesson('lesson-2')
            .map((row) => row.exerciseId),
        ['exercise-3'],
      );
      expect(presentation.exerciseRowsForLesson('missing-lesson'), isEmpty);
    });

    test('hides exercise rows when a lesson is collapsed', () {
      final tree = _tree(
        lessons: [
          _lesson(
            id: 'lesson-1',
            exercises: [
              _exercise(id: 'exercise-1', parentLessonId: 'lesson-1'),
              _exercise(id: 'exercise-2', parentLessonId: 'lesson-1'),
            ],
          ),
        ],
      );
      final presentation = CourseEditorTreePresentation.fromTree(
        tree,
        expansionState: const CourseEditorExpansionState.collapsed(),
      );

      expect(presentation.visibleRows, const [
        CourseEditorLessonRow(
          stableKey: 'lesson:lesson-1',
          lessonId: 'lesson-1',
          displayNumber: 1,
          title: 'Lesson one',
          isExpanded: false,
          exerciseCount: 2,
        ),
      ]);
      expect(presentation.exerciseRowsForLesson('lesson-1'), isEmpty);
      expect(tree.lessons.single.exercises, hasLength(2));
    });

    test('shows exercise rows when a lesson is expanded', () {
      final presentation = CourseEditorTreePresentation.fromTree(
        _tree(
          lessons: [
            _lesson(
              id: 'lesson-1',
              exercises: [
                _exercise(id: 'exercise-1', parentLessonId: 'lesson-1'),
              ],
            ),
          ],
        ),
        expansionState: const CourseEditorExpansionState.collapsed()
            .expandLesson('lesson-1'),
      );

      expect(presentation.lessonRows.single.isExpanded, isTrue);
      expect(presentation.lessonRows.single.exerciseCount, 1);
      expect(presentation.exerciseRowsForLesson('lesson-1'), const [
        CourseEditorExerciseRow(
          stableKey: 'exercise:lesson-1:exercise-1',
          parentLessonId: 'lesson-1',
          exerciseId: 'exercise-1',
          displayNumber: 1,
          title: 'Exercise one',
          unlockOffsetDays: 0,
        ),
      ]);
    });

    test('expand all shows all exercises and collapse all hides them', () {
      final tree = _tree(
        lessons: [
          _lesson(
            id: 'lesson-1',
            exercises: [
              _exercise(id: 'exercise-1', parentLessonId: 'lesson-1'),
            ],
          ),
          _lesson(
            id: 'lesson-2',
            exercises: [
              _exercise(id: 'exercise-2', parentLessonId: 'lesson-2'),
            ],
          ),
        ],
      );
      final expandAll = CourseEditorExpansionState(
        expandedLessonKeys: [
          for (final lesson in tree.lessons) lesson.stableKey,
        ],
      );

      final expanded = CourseEditorTreePresentation.fromTree(
        tree,
        expansionState: expandAll,
      );
      final collapsed = CourseEditorTreePresentation.fromTree(
        tree,
        expansionState: const CourseEditorExpansionState.collapsed(),
      );

      expect(expanded.visibleRows.map((row) => row.stableKey), [
        'lesson:lesson-1',
        'exercise:lesson-1:exercise-1',
        'lesson:lesson-2',
        'exercise:lesson-2:exercise-2',
      ]);
      expect(collapsed.visibleRows.map((row) => row.stableKey), [
        'lesson:lesson-1',
        'lesson:lesson-2',
      ]);
      expect(collapsed.lessonRows.every((row) => !row.isExpanded), isTrue);
    });

    test('exercise rows appear immediately under their parent lesson', () {
      final presentation = CourseEditorTreePresentation.fromTree(
        _tree(
          lessons: [
            _lesson(
              id: 'lesson-1',
              exercises: [
                _exercise(id: 'exercise-1', parentLessonId: 'lesson-1'),
              ],
            ),
            _lesson(
              id: 'lesson-2',
              exercises: [
                _exercise(id: 'exercise-2', parentLessonId: 'lesson-2'),
              ],
            ),
          ],
        ),
      );

      expect(presentation.visibleRows[1].parentLessonId, 'lesson-1');
      expect(presentation.visibleRows[1].exerciseId, 'exercise-1');
      expect(presentation.visibleRows[3].parentLessonId, 'lesson-2');
      expect(presentation.visibleRows[3].exerciseId, 'exercise-2');
    });

    test('depth values distinguish lesson and exercise rows', () {
      final presentation = CourseEditorTreePresentation.fromTree(
        _tree(
          lessons: [
            _lesson(
              id: 'lesson-1',
              exercises: [
                _exercise(id: 'exercise-1', parentLessonId: 'lesson-1'),
              ],
            ),
          ],
        ),
      );

      expect(presentation.visibleRows.map((row) => row.depth), [0, 1]);
    });

    test('stable row keys are identity-based', () {
      final first = CourseEditorTreePresentation.fromTree(
        _tree(
          lessons: [
            _lesson(
              id: 'lesson-1',
              position: 1,
              exercises: [
                _exercise(
                  id: 'exercise-1',
                  parentLessonId: 'lesson-1',
                  position: 1,
                ),
              ],
            ),
          ],
        ),
      );
      final moved = CourseEditorTreePresentation.fromTree(
        _tree(
          lessons: [
            _lesson(
              id: 'lesson-1',
              position: 7,
              exercises: [
                _exercise(
                  id: 'exercise-1',
                  parentLessonId: 'lesson-1',
                  position: 9,
                ),
              ],
            ),
          ],
        ),
      );

      expect(
        moved.visibleRows.map((row) => row.stableKey),
        first.visibleRows.map((row) => row.stableKey),
      );
      expect(first.visibleRows.map((row) => row.stableKey), [
        'lesson:lesson-1',
        'exercise:lesson-1:exercise-1',
      ]);
    });

    test('adapter does not mutate tree or expose mutable row lists', () {
      final sourceLessons = <LessonNode>[_lesson(id: 'lesson-1')];
      final tree = _tree(lessons: sourceLessons);
      final presentation = CourseEditorTreePresentation.fromTree(tree);

      sourceLessons.add(_lesson(id: 'lesson-2', position: 2));

      expect(tree.lessons.map((lesson) => lesson.id), ['lesson-1']);
      expect(presentation.visibleRows.map((row) => row.lessonId), ['lesson-1']);
      expect(
        () => presentation.visibleRows.add(
          const CourseEditorLessonRow(
            stableKey: 'lesson:lesson-2',
            lessonId: 'lesson-2',
            displayNumber: 2,
            title: 'Lesson two',
          ),
        ),
        throwsA(isA<UnsupportedError>()),
      );
    });

    test('adapter does not sort or regroup canonical tree order', () {
      final presentation = CourseEditorTreePresentation.fromTree(
        _tree(
          lessons: [
            _lesson(
              id: 'lesson-b',
              title: 'B lesson',
              position: 2,
              exercises: [
                _exercise(
                  id: 'exercise-b2',
                  parentLessonId: 'lesson-b',
                  position: 2,
                ),
                _exercise(
                  id: 'exercise-b1',
                  parentLessonId: 'lesson-b',
                  position: 1,
                ),
              ],
            ),
            _lesson(id: 'lesson-a', title: 'A lesson', position: 1),
          ],
        ),
      );

      expect(presentation.visibleRows.map((row) => row.stableKey), [
        'lesson:lesson-b',
        'exercise:lesson-b:exercise-b2',
        'exercise:lesson-b:exercise-b1',
        'lesson:lesson-a',
      ]);
      expect(presentation.visibleRows.map((row) => row.displayNumber), [
        1,
        1,
        2,
        2,
      ]);
    });

    test('valid-data row sequence matches old renderer expectations', () {
      final presentation = CourseEditorTreePresentation.fromTree(
        _tree(
          lessons: [
            _lesson(
              id: 'lesson-1',
              title: 'Lesson one',
              exercises: [
                _exercise(
                  id: 'exercise-1',
                  parentLessonId: 'lesson-1',
                  title: 'Exercise one',
                ),
              ],
            ),
            _lesson(id: 'lesson-2', title: 'Lesson two'),
          ],
        ),
      );

      expect(presentation.visibleRows, const [
        CourseEditorLessonRow(
          stableKey: 'lesson:lesson-1',
          lessonId: 'lesson-1',
          displayNumber: 1,
          title: 'Lesson one',
          isExpanded: true,
          exerciseCount: 1,
        ),
        CourseEditorExerciseRow(
          stableKey: 'exercise:lesson-1:exercise-1',
          parentLessonId: 'lesson-1',
          exerciseId: 'exercise-1',
          displayNumber: 1,
          title: 'Exercise one',
          unlockOffsetDays: 0,
        ),
        CourseEditorLessonRow(
          stableKey: 'lesson:lesson-2',
          lessonId: 'lesson-2',
          displayNumber: 2,
          title: 'Lesson two',
          isExpanded: true,
          exerciseCount: 0,
        ),
      ]);
    });
  });

  test('presentation adapter has no DTO or widget dependency', () {
    final source = File(
      'lib/features/studio/application/course_editor_tree_presentation.dart',
    ).readAsStringSync();

    expect(source, isNot(contains("package:flutter/")));
    expect(source, isNot(contains("presentation/")));
    expect(source, isNot(contains("data/studio_models.dart")));
    expect(source, isNot(contains("LessonStudio")));
    expect(source, isNot(contains("StudioLessonExercise")));
    expect(source, isNot(contains("_lessons")));
    expect(source, isNot(contains("_lessonExercisesByLessonId")));
    expect(source, isNot(contains(".sort(")));
    expect(source, isNot(contains("putIfAbsent")));
  });
}

CourseEditorTree _tree({Iterable<LessonNode> lessons = const <LessonNode>[]}) {
  return CourseEditorTree(courseId: 'course-1', lessons: lessons);
}

LessonNode _lesson({
  required String id,
  String title = 'Lesson one',
  int position = 1,
  Iterable<ExerciseNode> exercises = const <ExerciseNode>[],
}) {
  return LessonNode(
    id: id,
    courseId: 'course-1',
    lessonTitle: title,
    position: position,
    exercises: exercises,
  );
}

ExerciseNode _exercise({
  required String id,
  required String parentLessonId,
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
