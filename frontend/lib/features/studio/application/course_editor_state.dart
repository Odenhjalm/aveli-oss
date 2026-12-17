import 'package:equatable/equatable.dart';

import 'package:aveli/features/studio/domain/course_editor_tree.dart';

enum CourseEditorSelectionTargetType { none, lesson, exercise }

final class CourseEditorSelection extends Equatable {
  const CourseEditorSelection.none()
    : type = CourseEditorSelectionTargetType.none,
      lessonId = null,
      parentLessonId = null,
      exerciseId = null;

  const CourseEditorSelection.lesson(this.lessonId)
    : type = CourseEditorSelectionTargetType.lesson,
      parentLessonId = null,
      exerciseId = null;

  const CourseEditorSelection.exercise({
    required this.parentLessonId,
    required this.exerciseId,
  }) : type = CourseEditorSelectionTargetType.exercise,
       lessonId = parentLessonId;

  final CourseEditorSelectionTargetType type;
  final String? lessonId;
  final String? parentLessonId;
  final String? exerciseId;

  bool get isNone => type == CourseEditorSelectionTargetType.none;

  bool get isLesson => type == CourseEditorSelectionTargetType.lesson;

  bool get isExercise => type == CourseEditorSelectionTargetType.exercise;

  String? get targetId => switch (type) {
    CourseEditorSelectionTargetType.none => null,
    CourseEditorSelectionTargetType.lesson => lessonId,
    CourseEditorSelectionTargetType.exercise => exerciseId,
  };

  String? get stableTargetKey => switch (type) {
    CourseEditorSelectionTargetType.none => null,
    CourseEditorSelectionTargetType.lesson => _lessonStableKey(lessonId),
    CourseEditorSelectionTargetType.exercise => _exerciseStableKey(
      parentLessonId: parentLessonId,
      exerciseId: exerciseId,
    ),
  };

  EditingSessionTarget? get editingSessionTarget => switch (type) {
    CourseEditorSelectionTargetType.none => null,
    CourseEditorSelectionTargetType.lesson =>
      lessonId == null ? null : EditingSessionTarget.lesson(lessonId!),
    CourseEditorSelectionTargetType.exercise =>
      parentLessonId == null || exerciseId == null
          ? null
          : EditingSessionTarget.exercise(
              parentLessonId: parentLessonId!,
              exerciseId: exerciseId!,
            ),
  };

  static CourseEditorSelection defaultForTree(CourseEditorTree tree) {
    if (tree.lessons.isEmpty) return const CourseEditorSelection.none();
    return CourseEditorSelection.lesson(tree.lessons.first.id);
  }

  CourseEditorSelection reconcileWithTree(CourseEditorTree tree) {
    if (tree.lessons.isEmpty) return const CourseEditorSelection.none();
    switch (type) {
      case CourseEditorSelectionTargetType.none:
        return defaultForTree(tree);
      case CourseEditorSelectionTargetType.lesson:
        final selectedLessonId = lessonId;
        if (selectedLessonId != null && tree.containsLesson(selectedLessonId)) {
          return this;
        }
        return defaultForTree(tree);
      case CourseEditorSelectionTargetType.exercise:
        final selectedParentLessonId = parentLessonId;
        final selectedExerciseId = exerciseId;
        if (selectedParentLessonId == null || selectedExerciseId == null) {
          return defaultForTree(tree);
        }
        final parentLesson = tree.lessonById(selectedParentLessonId);
        if (parentLesson == null) {
          return defaultForTree(tree);
        }
        final exerciseStillExists = parentLesson.exercises.any(
          (exercise) => exercise.id == selectedExerciseId,
        );
        if (exerciseStillExists) return this;
        return CourseEditorSelection.lesson(selectedParentLessonId);
    }
  }

  @override
  List<Object?> get props => [type, lessonId, parentLessonId, exerciseId];
}

final class CourseEditorExpansionState extends Equatable {
  factory CourseEditorExpansionState({
    Iterable<String> expandedLessonKeys = const <String>[],
  }) {
    return CourseEditorExpansionState._(
      _canonicalLessonKeys(expandedLessonKeys),
    );
  }

  const CourseEditorExpansionState.collapsed()
    : _expandedLessonKeys = const <String>[];

  const CourseEditorExpansionState._(this._expandedLessonKeys);

  final List<String> _expandedLessonKeys;

  List<String> get expandedLessonKeys => _expandedLessonKeys;

  bool isLessonExpanded(String lessonId) {
    return _expandedLessonKeys.contains(_lessonStableKey(lessonId));
  }

  bool isLessonKeyExpanded(String stableLessonKey) {
    return _expandedLessonKeys.contains(stableLessonKey);
  }

  CourseEditorExpansionState expandLesson(String lessonId) {
    return expandLessonKey(_lessonStableKey(lessonId)!);
  }

  CourseEditorExpansionState expandLessonKey(String stableLessonKey) {
    return CourseEditorExpansionState(
      expandedLessonKeys: [..._expandedLessonKeys, stableLessonKey],
    );
  }

  CourseEditorExpansionState collapseLesson(String lessonId) {
    return collapseLessonKey(_lessonStableKey(lessonId)!);
  }

  CourseEditorExpansionState collapseLessonKey(String stableLessonKey) {
    return CourseEditorExpansionState(
      expandedLessonKeys: [
        for (final key in _expandedLessonKeys)
          if (key != stableLessonKey) key,
      ],
    );
  }

  CourseEditorExpansionState toggleLesson(String lessonId) {
    return toggleLessonKey(_lessonStableKey(lessonId)!);
  }

  CourseEditorExpansionState toggleLessonKey(String stableLessonKey) {
    if (isLessonKeyExpanded(stableLessonKey)) {
      return collapseLessonKey(stableLessonKey);
    }
    return expandLessonKey(stableLessonKey);
  }

  CourseEditorExpansionState prune(CourseEditorTree tree) {
    final validLessonKeys = {
      for (final lesson in tree.lessons) lesson.stableKey,
    };
    return CourseEditorExpansionState(
      expandedLessonKeys: [
        for (final key in _expandedLessonKeys)
          if (validLessonKeys.contains(key)) key,
      ],
    );
  }

  @override
  List<Object?> get props => [_expandedLessonKeys];
}

enum CourseEditorStructurePhase { rawDtoCache, canonicalTree }

final class CourseEditorStructureState extends Equatable {
  const CourseEditorStructureState.rawDtoCache()
    : phase = CourseEditorStructurePhase.rawDtoCache,
      buildResult = null;

  const CourseEditorStructureState.built({required this.buildResult})
    : phase = CourseEditorStructurePhase.canonicalTree,
      assert(buildResult != null);

  final CourseEditorStructurePhase phase;
  final TreeBuildResult? buildResult;

  bool get isBeforeBuilderBoundary =>
      phase == CourseEditorStructurePhase.rawDtoCache;

  bool get hasCanonicalTree => buildResult != null;

  CourseEditorTree? get tree => buildResult?.tree;

  CourseEditorTreeValidation? get validation => buildResult?.validation;

  TreeBuildStatistics? get statistics => buildResult?.statistics;

  @override
  List<Object?> get props => [phase, buildResult];
}

enum EditingSessionTargetType { lesson, exercise }

final class EditingSessionTarget extends Equatable {
  const EditingSessionTarget.lesson(this.lessonId)
    : type = EditingSessionTargetType.lesson,
      parentLessonId = null,
      exerciseId = null;

  const EditingSessionTarget.exercise({
    required this.parentLessonId,
    required this.exerciseId,
  }) : type = EditingSessionTargetType.exercise,
       lessonId = parentLessonId;

  final EditingSessionTargetType type;
  final String? lessonId;
  final String? parentLessonId;
  final String? exerciseId;

  bool get isLesson => type == EditingSessionTargetType.lesson;

  bool get isExercise => type == EditingSessionTargetType.exercise;

  String get targetId => switch (type) {
    EditingSessionTargetType.lesson => lessonId!,
    EditingSessionTargetType.exercise => exerciseId!,
  };

  String get stableTargetKey => switch (type) {
    EditingSessionTargetType.lesson => _lessonStableKey(lessonId)!,
    EditingSessionTargetType.exercise => _exerciseStableKey(
      parentLessonId: parentLessonId,
      exerciseId: exerciseId,
    )!,
  };

  CourseEditorSelection toSelection() => switch (type) {
    EditingSessionTargetType.lesson => CourseEditorSelection.lesson(lessonId!),
    EditingSessionTargetType.exercise => CourseEditorSelection.exercise(
      parentLessonId: parentLessonId!,
      exerciseId: exerciseId!,
    ),
  };

  @override
  List<Object?> get props => [type, lessonId, parentLessonId, exerciseId];
}

List<String> _canonicalLessonKeys(Iterable<String> keys) {
  final uniqueKeys = <String>{};
  for (final key in keys) {
    if (key.isEmpty) continue;
    uniqueKeys.add(key);
  }
  final sortedKeys = uniqueKeys.toList()..sort();
  return List<String>.unmodifiable(sortedKeys);
}

String? _lessonStableKey(String? lessonId) {
  if (lessonId == null) return null;
  return 'lesson:$lessonId';
}

String? _exerciseStableKey({String? parentLessonId, String? exerciseId}) {
  if (parentLessonId == null || exerciseId == null) return null;
  return 'exercise:$parentLessonId:$exerciseId';
}
