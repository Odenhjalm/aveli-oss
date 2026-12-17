import 'package:equatable/equatable.dart';

import 'package:aveli/features/studio/data/studio_models.dart';

final class CourseEditorExerciseReorderIntent extends Equatable {
  CourseEditorExerciseReorderIntent({
    required this.parentLessonId,
    required Iterable<StudioLessonExercise> orderedExercises,
  }) : _orderedExercises = List<StudioLessonExercise>.unmodifiable(
         orderedExercises,
       );

  final String parentLessonId;
  final List<StudioLessonExercise> _orderedExercises;

  List<StudioLessonExercise> get orderedExercises => _orderedExercises;

  @override
  List<Object?> get props => [parentLessonId, _orderedExercises];
}

CourseEditorExerciseReorderIntent? buildSameParentExerciseReorderIntent({
  required String parentLessonId,
  required Iterable<StudioLessonExercise> currentExercises,
  required int oldIndex,
  required int newIndex,
}) {
  if (parentLessonId.trim().isEmpty) {
    throw ArgumentError.value(parentLessonId, 'parentLessonId');
  }

  final current = currentExercises.toList(growable: false);
  if (current.isEmpty) return null;

  for (final exercise in current) {
    if (exercise.lessonId != parentLessonId) {
      throw ArgumentError.value(
        exercise.lessonId,
        'currentExercises',
        'Exercise ${exercise.id} does not belong to lesson $parentLessonId.',
      );
    }
  }

  if (oldIndex < 0 || oldIndex >= current.length) {
    throw RangeError.range(oldIndex, 0, current.length - 1, 'oldIndex');
  }
  if (newIndex < 0 || newIndex > current.length) {
    throw RangeError.range(newIndex, 0, current.length, 'newIndex');
  }

  final adjustedNewIndex = newIndex > oldIndex ? newIndex - 1 : newIndex;
  if (adjustedNewIndex == oldIndex) return null;

  final reordered = current.toList();
  final moved = reordered.removeAt(oldIndex);
  reordered.insert(adjustedNewIndex, moved);

  return CourseEditorExerciseReorderIntent(
    parentLessonId: parentLessonId,
    orderedExercises: [
      for (var index = 0; index < reordered.length; index += 1)
        reordered[index].copyWith(position: index + 1),
    ],
  );
}
