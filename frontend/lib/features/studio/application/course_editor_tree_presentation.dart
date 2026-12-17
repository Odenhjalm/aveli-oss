import 'package:equatable/equatable.dart';

import 'package:aveli/features/studio/application/course_editor_state.dart';
import 'package:aveli/features/studio/domain/course_editor_tree.dart';

final class CourseEditorTreePresentation extends Equatable {
  factory CourseEditorTreePresentation.fromTree(
    CourseEditorTree tree, {
    CourseEditorExpansionState? expansionState,
  }) {
    final rows = <CourseEditorVisibleRow>[];
    for (
      var lessonIndex = 0;
      lessonIndex < tree.lessons.length;
      lessonIndex++
    ) {
      final lesson = tree.lessons[lessonIndex];
      final isExpanded = expansionState?.isLessonExpanded(lesson.id) ?? true;
      rows.add(
        CourseEditorLessonRow(
          stableKey: lesson.stableKey,
          lessonId: lesson.id,
          displayNumber: lessonIndex + 1,
          title: lesson.lessonTitle,
          isExpanded: isExpanded,
          exerciseCount: lesson.exercises.length,
        ),
      );
      if (!isExpanded) continue;

      for (
        var exerciseIndex = 0;
        exerciseIndex < lesson.exercises.length;
        exerciseIndex++
      ) {
        final exercise = lesson.exercises[exerciseIndex];
        rows.add(
          CourseEditorExerciseRow(
            stableKey: exercise.stableKey,
            parentLessonId: lesson.id,
            exerciseId: exercise.id,
            displayNumber: exerciseIndex + 1,
            title: exercise.exerciseTitle,
            unlockOffsetDays: exercise.unlockOffsetDays,
          ),
        );
      }
    }

    return CourseEditorTreePresentation._(
      List<CourseEditorVisibleRow>.unmodifiable(rows),
    );
  }

  const CourseEditorTreePresentation._(this._visibleRows);

  const CourseEditorTreePresentation.empty()
    : _visibleRows = const <CourseEditorVisibleRow>[];

  final List<CourseEditorVisibleRow> _visibleRows;

  List<CourseEditorVisibleRow> get visibleRows => _visibleRows;

  List<CourseEditorLessonRow> get lessonRows =>
      List<CourseEditorLessonRow>.unmodifiable(
        _visibleRows.whereType<CourseEditorLessonRow>(),
      );

  List<CourseEditorExerciseRow> exerciseRowsForLesson(String lessonId) =>
      List<CourseEditorExerciseRow>.unmodifiable(
        _visibleRows.whereType<CourseEditorExerciseRow>().where(
          (row) => row.parentLessonId == lessonId,
        ),
      );

  bool get isEmpty => _visibleRows.isEmpty;

  bool get isNotEmpty => _visibleRows.isNotEmpty;

  int get length => _visibleRows.length;

  @override
  List<Object?> get props => [_visibleRows];
}

enum CourseEditorVisibleRowType { lesson, exercise }

sealed class CourseEditorVisibleRow extends Equatable {
  const CourseEditorVisibleRow();

  String get stableKey;

  CourseEditorVisibleRowType get type;

  String get lessonId;

  String? get parentLessonId;

  String? get exerciseId;

  int get depth;

  int get displayNumber;

  String get title;

  int? get unlockOffsetDays;
}

final class CourseEditorLessonRow extends CourseEditorVisibleRow {
  const CourseEditorLessonRow({
    required this.stableKey,
    required this.lessonId,
    required this.displayNumber,
    required this.title,
    this.isExpanded = true,
    this.exerciseCount = 0,
  });

  @override
  final String stableKey;

  @override
  CourseEditorVisibleRowType get type => CourseEditorVisibleRowType.lesson;

  @override
  final String lessonId;

  @override
  String? get parentLessonId => null;

  @override
  String? get exerciseId => null;

  @override
  int get depth => 0;

  @override
  final int displayNumber;

  @override
  final String title;

  final bool isExpanded;

  final int exerciseCount;

  @override
  int? get unlockOffsetDays => null;

  @override
  List<Object?> get props => [
    stableKey,
    lessonId,
    displayNumber,
    title,
    isExpanded,
    exerciseCount,
  ];
}

final class CourseEditorExerciseRow extends CourseEditorVisibleRow {
  const CourseEditorExerciseRow({
    required this.stableKey,
    required this.parentLessonId,
    required this.exerciseId,
    required this.displayNumber,
    required this.title,
    required this.unlockOffsetDays,
  });

  @override
  final String stableKey;

  @override
  CourseEditorVisibleRowType get type => CourseEditorVisibleRowType.exercise;

  @override
  String get lessonId => parentLessonId;

  @override
  final String parentLessonId;

  @override
  final String exerciseId;

  @override
  int get depth => 1;

  @override
  final int displayNumber;

  @override
  final String title;

  @override
  final int unlockOffsetDays;

  @override
  List<Object?> get props => [
    stableKey,
    parentLessonId,
    exerciseId,
    displayNumber,
    title,
    unlockOffsetDays,
  ];
}
