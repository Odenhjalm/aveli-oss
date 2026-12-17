import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/domain/course_editor_tree.dart';

final class LessonEditorTreeBuilder {
  const LessonEditorTreeBuilder._();

  static TreeBuildResult build({
    required String courseId,
    required Iterable<LessonStudio> lessons,
    required Map<String, List<StudioLessonExercise>> exercisesByLessonId,
  }) {
    final observation = _TreeObservation.from(
      lessons: lessons,
      exercisesByLessonId: exercisesByLessonId,
    );
    final validationState = _TreeValidationState(courseId: courseId);

    _validateLessons(observation.lessons, validationState);
    _validateExercises(observation.exercises, validationState);

    final validLessonIds = observation.lessons
        .where(
          (lesson) => !validationState.invalidLessonIds.contains(lesson.id),
        )
        .map((lesson) => lesson.id)
        .toSet();

    _validateExerciseParents(
      observation.exercises,
      validLessonIds,
      validationState,
    );

    validationState.sortIssues();

    final builtLessons = _buildLessons(
      observedLessons: observation.lessons,
      observedExercises: observation.exercises,
      invalidLessonIds: validationState.invalidLessonIds,
      invalidExerciseIds: validationState.invalidExerciseIds,
    );
    final builtExerciseCount = builtLessons.fold<int>(
      0,
      (count, lesson) => count + lesson.exercises.length,
    );

    final statistics = TreeBuildStatistics(
      inputLessonCount: observation.lessons.length,
      inputExerciseCount: observation.exercises.length,
      builtLessonCount: builtLessons.length,
      builtExerciseCount: builtExerciseCount,
      excludedLessonCount: observation.lessons.length - builtLessons.length,
      excludedExerciseCount: observation.exercises.length - builtExerciseCount,
      validationIssueCount: validationState.issues.length,
      errorCount: validationState.errorCount,
      warningCount: validationState.warningCount,
      infoCount: validationState.infoCount,
    );

    return TreeBuildResult(
      tree: CourseEditorTree(courseId: courseId, lessons: builtLessons),
      validation: CourseEditorTreeValidation(issues: validationState.issues),
      statistics: statistics,
    );
  }

  static void _validateLessons(
    List<LessonStudio> lessons,
    _TreeValidationState validationState,
  ) {
    final lessonsById = <String, List<LessonStudio>>{};
    final lessonsByPosition = <int, List<LessonStudio>>{};

    for (final lesson in lessons) {
      lessonsById.putIfAbsent(lesson.id, () => <LessonStudio>[]).add(lesson);

      if (lesson.position < 1) {
        validationState.addIssue(
          CourseEditorTreeValidationIssue(
            type: CourseEditorTreeValidationIssueType.invalidLessonPosition,
            severity: ValidationSeverity.error,
            courseId: validationState.courseId,
            lessonId: lesson.id,
            position: lesson.position,
            stableKey: _lessonStableKey(lesson.id),
          ),
        );
        validationState.invalidLessonIds.add(lesson.id);
      } else {
        lessonsByPosition
            .putIfAbsent(lesson.position, () => <LessonStudio>[])
            .add(lesson);
      }
    }

    for (final entry in lessonsById.entries) {
      if (entry.value.length < 2) continue;
      validationState.invalidLessonIds.add(entry.key);
      for (final lesson in entry.value) {
        validationState.addIssue(
          CourseEditorTreeValidationIssue(
            type: CourseEditorTreeValidationIssueType.duplicateLessonId,
            severity: ValidationSeverity.error,
            courseId: validationState.courseId,
            lessonId: lesson.id,
            position: lesson.position,
            stableKey: _lessonStableKey(lesson.id),
          ),
        );
      }
    }

    for (final entry in lessonsByPosition.entries) {
      if (entry.value.length < 2) continue;
      for (final lesson in entry.value) {
        validationState.invalidLessonIds.add(lesson.id);
        validationState.addIssue(
          CourseEditorTreeValidationIssue(
            type: CourseEditorTreeValidationIssueType.duplicateSiblingPosition,
            severity: ValidationSeverity.error,
            courseId: validationState.courseId,
            lessonId: lesson.id,
            position: lesson.position,
            stableKey: _lessonStableKey(lesson.id),
          ),
        );
      }
    }

    _addNonContiguousPositionWarning(
      positions: lessonsByPosition.keys,
      validationState: validationState,
    );
  }

  static void _validateExercises(
    List<_ObservedExercise> exercises,
    _TreeValidationState validationState,
  ) {
    final exercisesById = <String, List<_ObservedExercise>>{};
    final exercisesBySiblingPosition = <String, List<_ObservedExercise>>{};
    final positionsByParent = <String, Set<int>>{};

    for (final observed in exercises) {
      final exercise = observed.exercise;
      exercisesById
          .putIfAbsent(exercise.id, () => <_ObservedExercise>[])
          .add(observed);

      if (exercise.position < 1) {
        validationState.addIssue(
          CourseEditorTreeValidationIssue(
            type: CourseEditorTreeValidationIssueType.invalidExercisePosition,
            severity: ValidationSeverity.error,
            courseId: validationState.courseId,
            exerciseId: exercise.id,
            parentLessonId: exercise.lessonId,
            position: exercise.position,
            stableKey: _exerciseStableKey(exercise),
          ),
        );
        validationState.invalidExerciseIds.add(exercise.id);
      }

      if (observed.parentKey != exercise.lessonId) {
        validationState.addIssue(
          CourseEditorTreeValidationIssue(
            type: CourseEditorTreeValidationIssueType.parentKeyMismatch,
            severity: ValidationSeverity.error,
            courseId: validationState.courseId,
            exerciseId: exercise.id,
            parentLessonId: observed.parentKey,
            expectedParentLessonId: observed.parentKey,
            actualParentLessonId: exercise.lessonId,
            position: exercise.position,
            stableKey: _exerciseStableKey(exercise),
          ),
        );
        validationState.invalidExerciseIds.add(exercise.id);
      }

      if (exercise.position > 0 && observed.parentKey == exercise.lessonId) {
        exercisesBySiblingPosition
            .putIfAbsent(
              _positionKey(
                parentLessonId: exercise.lessonId,
                position: exercise.position,
              ),
              () => <_ObservedExercise>[],
            )
            .add(observed);
        positionsByParent
            .putIfAbsent(exercise.lessonId, () => <int>{})
            .add(exercise.position);
      }
    }

    for (final entry in exercisesById.entries) {
      if (entry.value.length < 2) continue;
      validationState.invalidExerciseIds.add(entry.key);
      for (final observed in entry.value) {
        final exercise = observed.exercise;
        validationState.addIssue(
          CourseEditorTreeValidationIssue(
            type: CourseEditorTreeValidationIssueType.duplicateExerciseId,
            severity: ValidationSeverity.error,
            courseId: validationState.courseId,
            exerciseId: exercise.id,
            parentLessonId: exercise.lessonId,
            expectedParentLessonId: observed.parentKey,
            actualParentLessonId: exercise.lessonId,
            position: exercise.position,
            stableKey: _exerciseStableKey(exercise),
          ),
        );
      }
    }

    for (final entry in exercisesBySiblingPosition.entries) {
      if (entry.value.length < 2) continue;
      for (final observed in entry.value) {
        final exercise = observed.exercise;
        validationState.invalidExerciseIds.add(exercise.id);
        validationState.addIssue(
          CourseEditorTreeValidationIssue(
            type: CourseEditorTreeValidationIssueType.duplicateSiblingPosition,
            severity: ValidationSeverity.error,
            courseId: validationState.courseId,
            exerciseId: exercise.id,
            parentLessonId: exercise.lessonId,
            position: exercise.position,
            stableKey: _exerciseStableKey(exercise),
          ),
        );
      }
    }

    for (final entry in positionsByParent.entries) {
      _addNonContiguousPositionWarning(
        positions: entry.value,
        validationState: validationState,
        parentLessonId: entry.key,
      );
    }
  }

  static void _validateExerciseParents(
    List<_ObservedExercise> exercises,
    Set<String> validLessonIds,
    _TreeValidationState validationState,
  ) {
    for (final observed in exercises) {
      final exercise = observed.exercise;
      if (validLessonIds.contains(exercise.lessonId)) continue;
      validationState.invalidExerciseIds.add(exercise.id);
      validationState.addIssue(
        CourseEditorTreeValidationIssue(
          type: CourseEditorTreeValidationIssueType.orphanExercise,
          severity: ValidationSeverity.error,
          courseId: validationState.courseId,
          exerciseId: exercise.id,
          parentLessonId: exercise.lessonId,
          expectedParentLessonId: observed.parentKey,
          actualParentLessonId: exercise.lessonId,
          position: exercise.position,
          stableKey: _exerciseStableKey(exercise),
        ),
      );
    }
  }

  static List<LessonNode> _buildLessons({
    required List<LessonStudio> observedLessons,
    required List<_ObservedExercise> observedExercises,
    required Set<String> invalidLessonIds,
    required Set<String> invalidExerciseIds,
  }) {
    final validLessons =
        observedLessons
            .where((lesson) => !invalidLessonIds.contains(lesson.id))
            .toList()
          ..sort(_compareLessons);
    final validLessonIds = validLessons.map((lesson) => lesson.id).toSet();

    final exercisesByLessonId = <String, List<StudioLessonExercise>>{};
    for (final observed in observedExercises) {
      final exercise = observed.exercise;
      if (invalidExerciseIds.contains(exercise.id)) continue;
      if (!validLessonIds.contains(exercise.lessonId)) continue;
      if (observed.parentKey != exercise.lessonId) continue;

      exercisesByLessonId
          .putIfAbsent(exercise.lessonId, () => <StudioLessonExercise>[])
          .add(exercise);
    }

    return List<LessonNode>.unmodifiable(
      validLessons.map((lesson) {
        final exercises =
            (exercisesByLessonId[lesson.id] ?? const <StudioLessonExercise>[])
                .toList()
              ..sort(_compareExercises);
        return LessonNode(
          id: lesson.id,
          courseId: lesson.courseId,
          lessonTitle: lesson.lessonTitle,
          position: lesson.position,
          exercises: exercises.map(
            (exercise) => ExerciseNode(
              id: exercise.id,
              parentLessonId: exercise.lessonId,
              exerciseTitle: exercise.exerciseTitle,
              position: exercise.position,
              unlockOffsetDays: exercise.unlockOffsetDays,
            ),
          ),
        );
      }),
    );
  }

  static void _addNonContiguousPositionWarning({
    required Iterable<int> positions,
    required _TreeValidationState validationState,
    String? parentLessonId,
  }) {
    final ordered = positions.toSet().toList()..sort();
    for (var index = 0; index < ordered.length; index += 1) {
      final expected = index + 1;
      if (ordered[index] == expected) continue;
      validationState.addIssue(
        CourseEditorTreeValidationIssue(
          type:
              CourseEditorTreeValidationIssueType.nonContiguousSiblingPositions,
          severity: ValidationSeverity.warning,
          courseId: validationState.courseId,
          parentLessonId: parentLessonId,
          position: ordered[index],
        ),
      );
      return;
    }
  }

  static int _compareLessons(LessonStudio a, LessonStudio b) {
    final position = a.position.compareTo(b.position);
    if (position != 0) return position;
    final title = a.lessonTitle.compareTo(b.lessonTitle);
    if (title != 0) return title;
    return a.id.compareTo(b.id);
  }

  static int _compareExercises(StudioLessonExercise a, StudioLessonExercise b) {
    final position = a.position.compareTo(b.position);
    if (position != 0) return position;
    final title = a.exerciseTitle.compareTo(b.exerciseTitle);
    if (title != 0) return title;
    return a.id.compareTo(b.id);
  }

  static String _lessonStableKey(String lessonId) => 'lesson:$lessonId';

  static String _exerciseStableKey(StudioLessonExercise exercise) =>
      'exercise:${exercise.lessonId}:${exercise.id}';

  static String _positionKey({
    required String parentLessonId,
    required int position,
  }) => '$parentLessonId\x00$position';
}

final class _TreeObservation {
  _TreeObservation._({required this.lessons, required this.exercises});

  factory _TreeObservation.from({
    required Iterable<LessonStudio> lessons,
    required Map<String, List<StudioLessonExercise>> exercisesByLessonId,
  }) {
    final observedExercises = <_ObservedExercise>[];
    for (final entry in exercisesByLessonId.entries) {
      for (final exercise in entry.value) {
        observedExercises.add(
          _ObservedExercise(parentKey: entry.key, exercise: exercise),
        );
      }
    }

    return _TreeObservation._(
      lessons: List<LessonStudio>.unmodifiable(lessons),
      exercises: List<_ObservedExercise>.unmodifiable(observedExercises),
    );
  }

  final List<LessonStudio> lessons;
  final List<_ObservedExercise> exercises;
}

final class _ObservedExercise {
  const _ObservedExercise({required this.parentKey, required this.exercise});

  final String parentKey;
  final StudioLessonExercise exercise;
}

final class _TreeValidationState {
  _TreeValidationState({required this.courseId});

  final String courseId;
  final invalidLessonIds = <String>{};
  final invalidExerciseIds = <String>{};
  final issues = <CourseEditorTreeValidationIssue>[];

  int get errorCount => issues
      .where((issue) => issue.severity == ValidationSeverity.error)
      .length;

  int get warningCount => issues
      .where((issue) => issue.severity == ValidationSeverity.warning)
      .length;

  int get infoCount =>
      issues.where((issue) => issue.severity == ValidationSeverity.info).length;

  void addIssue(CourseEditorTreeValidationIssue issue) {
    issues.add(issue);
  }

  void sortIssues() {
    issues.sort(_compareIssues);
  }

  static int _compareIssues(
    CourseEditorTreeValidationIssue a,
    CourseEditorTreeValidationIssue b,
  ) {
    return _compareValues([
      a.type.index.compareTo(b.type.index),
      a.severity.index.compareTo(b.severity.index),
      _compareNullableStrings(a.courseId, b.courseId),
      _compareNullableStrings(a.lessonId, b.lessonId),
      _compareNullableStrings(a.exerciseId, b.exerciseId),
      _compareNullableStrings(a.parentLessonId, b.parentLessonId),
      _compareNullableStrings(
        a.expectedParentLessonId,
        b.expectedParentLessonId,
      ),
      _compareNullableStrings(a.actualParentLessonId, b.actualParentLessonId),
      _compareNullableInts(a.position, b.position),
      _compareNullableStrings(a.stableKey, b.stableKey),
    ]);
  }

  static int _compareValues(Iterable<int> comparisons) {
    for (final comparison in comparisons) {
      if (comparison != 0) return comparison;
    }
    return 0;
  }

  static int _compareNullableStrings(String? a, String? b) {
    if (a == null && b == null) return 0;
    if (a == null) return -1;
    if (b == null) return 1;
    return a.compareTo(b);
  }

  static int _compareNullableInts(int? a, int? b) {
    if (a == null && b == null) return 0;
    if (a == null) return -1;
    if (b == null) return 1;
    return a.compareTo(b);
  }
}
