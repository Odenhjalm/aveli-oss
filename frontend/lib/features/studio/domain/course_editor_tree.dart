import 'package:equatable/equatable.dart';

final class CourseEditorTree extends Equatable {
  factory CourseEditorTree({
    required String courseId,
    Iterable<LessonNode> lessons = const <LessonNode>[],
  }) {
    final orderedLessons = List<LessonNode>.unmodifiable(lessons);
    return CourseEditorTree._(
      courseId: courseId,
      lessons: orderedLessons,
      lessonsById: _uniqueLessonLookup(orderedLessons),
      exercisesById: _uniqueExerciseLookup(orderedLessons),
      exercisesByStableKey: _uniqueExerciseStableKeyLookup(orderedLessons),
      exercisesByLessonId: _exerciseLookupByLessonId(orderedLessons),
    );
  }

  const CourseEditorTree._({
    required this.courseId,
    required List<LessonNode> lessons,
    required Map<String, LessonNode> lessonsById,
    required Map<String, ExerciseNode> exercisesById,
    required Map<String, ExerciseNode> exercisesByStableKey,
    required Map<String, List<ExerciseNode>> exercisesByLessonId,
  }) : _lessons = lessons,
       _lessonsById = lessonsById,
       _exercisesById = exercisesById,
       _exercisesByStableKey = exercisesByStableKey,
       _exercisesByLessonId = exercisesByLessonId;

  final String courseId;
  final List<LessonNode> _lessons;
  final Map<String, LessonNode> _lessonsById;
  final Map<String, ExerciseNode> _exercisesById;
  final Map<String, ExerciseNode> _exercisesByStableKey;
  final Map<String, List<ExerciseNode>> _exercisesByLessonId;

  List<LessonNode> get lessons => _lessons;

  LessonNode? lessonById(String lessonId) => _lessonsById[lessonId];

  ExerciseNode? exerciseById(String exerciseId) => _exercisesById[exerciseId];

  ExerciseNode? exerciseByStableKey(String stableKey) =>
      _exercisesByStableKey[stableKey];

  List<ExerciseNode> exercisesForLesson(String lessonId) =>
      _exercisesByLessonId[lessonId] ?? const <ExerciseNode>[];

  bool containsLesson(String lessonId) => lessonById(lessonId) != null;

  bool containsExercise(String exerciseId) => exerciseById(exerciseId) != null;

  Map<String, Object?> toJson() => {
    'course_id': courseId,
    'lessons': _lessons.map((lesson) => lesson.toJson()).toList(),
  };

  factory CourseEditorTree.fromJson(Object? payload) {
    final map = _requiredObject(payload, 'CourseEditorTree');
    _requireOnlyKeys(map, const {'course_id', 'lessons'}, 'CourseEditorTree');
    return CourseEditorTree(
      courseId: _requiredString(map, 'course_id', 'CourseEditorTree'),
      lessons: _requiredList(
        map['lessons'],
        'CourseEditorTree.lessons',
      ).map(LessonNode.fromJson),
    );
  }

  @override
  List<Object?> get props => [courseId, _lessons];

  static Map<String, LessonNode> _uniqueLessonLookup(List<LessonNode> lessons) {
    final grouped = <String, List<LessonNode>>{};
    for (final lesson in lessons) {
      grouped.putIfAbsent(lesson.id, () => <LessonNode>[]).add(lesson);
    }
    return Map<String, LessonNode>.unmodifiable({
      for (final entry in grouped.entries)
        if (entry.value.length == 1) entry.key: entry.value.single,
    });
  }

  static Map<String, ExerciseNode> _uniqueExerciseLookup(
    List<LessonNode> lessons,
  ) {
    final grouped = <String, List<ExerciseNode>>{};
    for (final lesson in lessons) {
      for (final exercise in lesson.exercises) {
        grouped.putIfAbsent(exercise.id, () => <ExerciseNode>[]).add(exercise);
      }
    }
    return Map<String, ExerciseNode>.unmodifiable({
      for (final entry in grouped.entries)
        if (entry.value.length == 1) entry.key: entry.value.single,
    });
  }

  static Map<String, ExerciseNode> _uniqueExerciseStableKeyLookup(
    List<LessonNode> lessons,
  ) {
    final grouped = <String, List<ExerciseNode>>{};
    for (final lesson in lessons) {
      for (final exercise in lesson.exercises) {
        grouped
            .putIfAbsent(exercise.stableKey, () => <ExerciseNode>[])
            .add(exercise);
      }
    }
    return Map<String, ExerciseNode>.unmodifiable({
      for (final entry in grouped.entries)
        if (entry.value.length == 1) entry.key: entry.value.single,
    });
  }

  static Map<String, List<ExerciseNode>> _exerciseLookupByLessonId(
    List<LessonNode> lessons,
  ) {
    final grouped = <String, List<ExerciseNode>>{};
    for (final lesson in lessons) {
      grouped
          .putIfAbsent(lesson.id, () => <ExerciseNode>[])
          .addAll(lesson.exercises);
    }
    return Map<String, List<ExerciseNode>>.unmodifiable({
      for (final entry in grouped.entries)
        entry.key: List<ExerciseNode>.unmodifiable(entry.value),
    });
  }
}

final class LessonNode extends Equatable {
  factory LessonNode({
    required String id,
    required String courseId,
    required String lessonTitle,
    required int position,
    Iterable<ExerciseNode> exercises = const <ExerciseNode>[],
  }) {
    return LessonNode._(
      id: id,
      courseId: courseId,
      lessonTitle: lessonTitle,
      position: position,
      exercises: List<ExerciseNode>.unmodifiable(exercises),
    );
  }

  const LessonNode._({
    required this.id,
    required this.courseId,
    required this.lessonTitle,
    required this.position,
    required List<ExerciseNode> exercises,
  }) : _exercises = exercises;

  final String id;
  final String courseId;
  final String lessonTitle;
  final int position;
  final List<ExerciseNode> _exercises;

  String get stableKey => 'lesson:$id';

  List<ExerciseNode> get exercises => _exercises;

  Map<String, Object?> toJson() => {
    'id': id,
    'course_id': courseId,
    'lesson_title': lessonTitle,
    'position': position,
    'stable_key': stableKey,
    'exercises': _exercises.map((exercise) => exercise.toJson()).toList(),
  };

  factory LessonNode.fromJson(Object? payload) {
    final map = _requiredObject(payload, 'LessonNode');
    _requireOnlyKeys(map, const {
      'id',
      'course_id',
      'lesson_title',
      'position',
      'stable_key',
      'exercises',
    }, 'LessonNode');
    final id = _requiredString(map, 'id', 'LessonNode');
    _requireStableKey(
      actual: _optionalString(map, 'stable_key', 'LessonNode'),
      expected: _lessonStableKey(id),
      label: 'LessonNode.stable_key',
    );
    return LessonNode(
      id: id,
      courseId: _requiredString(map, 'course_id', 'LessonNode'),
      lessonTitle: _requiredString(map, 'lesson_title', 'LessonNode'),
      position: _requiredInt(map, 'position', 'LessonNode'),
      exercises: _requiredList(
        map['exercises'],
        'LessonNode.exercises',
      ).map(ExerciseNode.fromJson),
    );
  }

  @override
  List<Object?> get props => [id, courseId, lessonTitle, position, _exercises];
}

final class ExerciseNode extends Equatable {
  const ExerciseNode({
    required this.id,
    required this.parentLessonId,
    required this.exerciseTitle,
    required this.position,
    required this.unlockOffsetDays,
  });

  final String id;
  final String parentLessonId;
  final String exerciseTitle;
  final int position;
  final int unlockOffsetDays;

  String get stableKey => 'exercise:$parentLessonId:$id';

  Map<String, Object?> toJson() => {
    'id': id,
    'parent_lesson_id': parentLessonId,
    'exercise_title': exerciseTitle,
    'position': position,
    'unlock_offset_days': unlockOffsetDays,
    'stable_key': stableKey,
  };

  factory ExerciseNode.fromJson(Object? payload) {
    final map = _requiredObject(payload, 'ExerciseNode');
    _requireOnlyKeys(map, const {
      'id',
      'parent_lesson_id',
      'exercise_title',
      'position',
      'unlock_offset_days',
      'stable_key',
    }, 'ExerciseNode');
    final id = _requiredString(map, 'id', 'ExerciseNode');
    final parentLessonId = _requiredString(
      map,
      'parent_lesson_id',
      'ExerciseNode',
    );
    _requireStableKey(
      actual: _optionalString(map, 'stable_key', 'ExerciseNode'),
      expected: _exerciseStableKey(parentLessonId: parentLessonId, id: id),
      label: 'ExerciseNode.stable_key',
    );
    return ExerciseNode(
      id: id,
      parentLessonId: parentLessonId,
      exerciseTitle: _requiredString(map, 'exercise_title', 'ExerciseNode'),
      position: _requiredInt(map, 'position', 'ExerciseNode'),
      unlockOffsetDays: _requiredInt(map, 'unlock_offset_days', 'ExerciseNode'),
    );
  }

  @override
  List<Object?> get props => [
    id,
    parentLessonId,
    exerciseTitle,
    position,
    unlockOffsetDays,
  ];
}

enum CourseEditorTreeValidationIssueType {
  orphanExercise,
  duplicateLessonId,
  duplicateExerciseId,
  parentKeyMismatch,
  invalidLessonPosition,
  invalidExercisePosition,
  duplicateSiblingPosition,
  nonContiguousSiblingPositions;

  String toJson() => name;

  static CourseEditorTreeValidationIssueType fromJson(Object? payload) {
    if (payload is! String) {
      throw const FormatException('Validation issue type must be a string');
    }
    for (final value in values) {
      if (value.name == payload) return value;
    }
    throw FormatException('Unsupported validation issue type: $payload');
  }
}

enum ValidationSeverity {
  error,
  warning,
  info;

  String toJson() => name;

  static ValidationSeverity fromJson(Object? payload) {
    if (payload is! String) {
      throw const FormatException('Validation severity must be a string');
    }
    for (final value in values) {
      if (value.name == payload) return value;
    }
    throw FormatException('Unsupported validation severity: $payload');
  }
}

final class CourseEditorTreeValidationIssue extends Equatable {
  const CourseEditorTreeValidationIssue({
    required this.type,
    required this.severity,
    this.courseId,
    this.lessonId,
    this.exerciseId,
    this.parentLessonId,
    this.expectedParentLessonId,
    this.actualParentLessonId,
    this.position,
    this.stableKey,
  });

  final CourseEditorTreeValidationIssueType type;
  final ValidationSeverity severity;
  final String? courseId;
  final String? lessonId;
  final String? exerciseId;
  final String? parentLessonId;
  final String? expectedParentLessonId;
  final String? actualParentLessonId;
  final int? position;
  final String? stableKey;

  Map<String, Object?> toJson() => {
    'type': type.toJson(),
    'severity': severity.toJson(),
    if (courseId != null) 'course_id': courseId,
    if (lessonId != null) 'lesson_id': lessonId,
    if (exerciseId != null) 'exercise_id': exerciseId,
    if (parentLessonId != null) 'parent_lesson_id': parentLessonId,
    if (expectedParentLessonId != null)
      'expected_parent_lesson_id': expectedParentLessonId,
    if (actualParentLessonId != null)
      'actual_parent_lesson_id': actualParentLessonId,
    if (position != null) 'position': position,
    if (stableKey != null) 'stable_key': stableKey,
  };

  factory CourseEditorTreeValidationIssue.fromJson(Object? payload) {
    final map = _requiredObject(payload, 'CourseEditorTreeValidationIssue');
    _requireOnlyKeys(map, const {
      'type',
      'severity',
      'course_id',
      'lesson_id',
      'exercise_id',
      'parent_lesson_id',
      'expected_parent_lesson_id',
      'actual_parent_lesson_id',
      'position',
      'stable_key',
    }, 'CourseEditorTreeValidationIssue');
    return CourseEditorTreeValidationIssue(
      type: CourseEditorTreeValidationIssueType.fromJson(map['type']),
      severity: ValidationSeverity.fromJson(map['severity']),
      courseId: _optionalString(
        map,
        'course_id',
        'CourseEditorTreeValidationIssue',
      ),
      lessonId: _optionalString(
        map,
        'lesson_id',
        'CourseEditorTreeValidationIssue',
      ),
      exerciseId: _optionalString(
        map,
        'exercise_id',
        'CourseEditorTreeValidationIssue',
      ),
      parentLessonId: _optionalString(
        map,
        'parent_lesson_id',
        'CourseEditorTreeValidationIssue',
      ),
      expectedParentLessonId: _optionalString(
        map,
        'expected_parent_lesson_id',
        'CourseEditorTreeValidationIssue',
      ),
      actualParentLessonId: _optionalString(
        map,
        'actual_parent_lesson_id',
        'CourseEditorTreeValidationIssue',
      ),
      position: _optionalInt(
        map,
        'position',
        'CourseEditorTreeValidationIssue',
      ),
      stableKey: _optionalString(
        map,
        'stable_key',
        'CourseEditorTreeValidationIssue',
      ),
    );
  }

  @override
  List<Object?> get props => [
    type,
    severity,
    courseId,
    lessonId,
    exerciseId,
    parentLessonId,
    expectedParentLessonId,
    actualParentLessonId,
    position,
    stableKey,
  ];
}

final class CourseEditorTreeValidation extends Equatable {
  factory CourseEditorTreeValidation({
    Iterable<CourseEditorTreeValidationIssue> issues =
        const <CourseEditorTreeValidationIssue>[],
  }) {
    return CourseEditorTreeValidation._(
      List<CourseEditorTreeValidationIssue>.unmodifiable(issues),
    );
  }

  const CourseEditorTreeValidation.valid()
    : _issues = const <CourseEditorTreeValidationIssue>[];

  const CourseEditorTreeValidation._(this._issues);

  final List<CourseEditorTreeValidationIssue> _issues;

  List<CourseEditorTreeValidationIssue> get issues => _issues;

  bool get hasErrors =>
      _issues.any((issue) => issue.severity == ValidationSeverity.error);

  bool get hasWarnings =>
      _issues.any((issue) => issue.severity == ValidationSeverity.warning);

  bool get isValid => !hasErrors;

  Iterable<CourseEditorTreeValidationIssue> issuesWithSeverity(
    ValidationSeverity severity,
  ) sync* {
    for (final issue in _issues) {
      if (issue.severity == severity) yield issue;
    }
  }

  Iterable<CourseEditorTreeValidationIssue> issuesOfType(
    CourseEditorTreeValidationIssueType type,
  ) sync* {
    for (final issue in _issues) {
      if (issue.type == type) yield issue;
    }
  }

  Map<String, Object?> toJson() => {
    'issues': _issues.map((issue) => issue.toJson()).toList(),
  };

  factory CourseEditorTreeValidation.fromJson(Object? payload) {
    final map = _requiredObject(payload, 'CourseEditorTreeValidation');
    _requireOnlyKeys(map, const {'issues'}, 'CourseEditorTreeValidation');
    return CourseEditorTreeValidation(
      issues: _requiredList(
        map['issues'],
        'CourseEditorTreeValidation.issues',
      ).map(CourseEditorTreeValidationIssue.fromJson),
    );
  }

  @override
  List<Object?> get props => [_issues];
}

final class TreeBuildStatistics extends Equatable {
  const TreeBuildStatistics({
    required this.inputLessonCount,
    required this.inputExerciseCount,
    required this.builtLessonCount,
    required this.builtExerciseCount,
    required this.excludedLessonCount,
    required this.excludedExerciseCount,
    required this.validationIssueCount,
    required this.errorCount,
    required this.warningCount,
    required this.infoCount,
  });

  const TreeBuildStatistics.empty()
    : inputLessonCount = 0,
      inputExerciseCount = 0,
      builtLessonCount = 0,
      builtExerciseCount = 0,
      excludedLessonCount = 0,
      excludedExerciseCount = 0,
      validationIssueCount = 0,
      errorCount = 0,
      warningCount = 0,
      infoCount = 0;

  final int inputLessonCount;
  final int inputExerciseCount;
  final int builtLessonCount;
  final int builtExerciseCount;
  final int excludedLessonCount;
  final int excludedExerciseCount;
  final int validationIssueCount;
  final int errorCount;
  final int warningCount;
  final int infoCount;

  Map<String, Object?> toJson() => {
    'input_lesson_count': inputLessonCount,
    'input_exercise_count': inputExerciseCount,
    'built_lesson_count': builtLessonCount,
    'built_exercise_count': builtExerciseCount,
    'excluded_lesson_count': excludedLessonCount,
    'excluded_exercise_count': excludedExerciseCount,
    'validation_issue_count': validationIssueCount,
    'error_count': errorCount,
    'warning_count': warningCount,
    'info_count': infoCount,
  };

  factory TreeBuildStatistics.fromJson(Object? payload) {
    final map = _requiredObject(payload, 'TreeBuildStatistics');
    _requireOnlyKeys(map, const {
      'input_lesson_count',
      'input_exercise_count',
      'built_lesson_count',
      'built_exercise_count',
      'excluded_lesson_count',
      'excluded_exercise_count',
      'validation_issue_count',
      'error_count',
      'warning_count',
      'info_count',
    }, 'TreeBuildStatistics');
    return TreeBuildStatistics(
      inputLessonCount: _requiredInt(
        map,
        'input_lesson_count',
        'TreeBuildStatistics',
      ),
      inputExerciseCount: _requiredInt(
        map,
        'input_exercise_count',
        'TreeBuildStatistics',
      ),
      builtLessonCount: _requiredInt(
        map,
        'built_lesson_count',
        'TreeBuildStatistics',
      ),
      builtExerciseCount: _requiredInt(
        map,
        'built_exercise_count',
        'TreeBuildStatistics',
      ),
      excludedLessonCount: _requiredInt(
        map,
        'excluded_lesson_count',
        'TreeBuildStatistics',
      ),
      excludedExerciseCount: _requiredInt(
        map,
        'excluded_exercise_count',
        'TreeBuildStatistics',
      ),
      validationIssueCount: _requiredInt(
        map,
        'validation_issue_count',
        'TreeBuildStatistics',
      ),
      errorCount: _requiredInt(map, 'error_count', 'TreeBuildStatistics'),
      warningCount: _requiredInt(map, 'warning_count', 'TreeBuildStatistics'),
      infoCount: _requiredInt(map, 'info_count', 'TreeBuildStatistics'),
    );
  }

  @override
  List<Object?> get props => [
    inputLessonCount,
    inputExerciseCount,
    builtLessonCount,
    builtExerciseCount,
    excludedLessonCount,
    excludedExerciseCount,
    validationIssueCount,
    errorCount,
    warningCount,
    infoCount,
  ];
}

final class TreeBuildResult extends Equatable {
  const TreeBuildResult({
    required this.tree,
    required this.validation,
    this.statistics = const TreeBuildStatistics.empty(),
  });

  final CourseEditorTree tree;
  final CourseEditorTreeValidation validation;
  final TreeBuildStatistics statistics;

  Map<String, Object?> toJson() => {
    'tree': tree.toJson(),
    'validation': validation.toJson(),
    'statistics': statistics.toJson(),
  };

  factory TreeBuildResult.fromJson(Object? payload) {
    final map = _requiredObject(payload, 'TreeBuildResult');
    _requireOnlyKeys(map, const {
      'tree',
      'validation',
      'statistics',
    }, 'TreeBuildResult');
    return TreeBuildResult(
      tree: CourseEditorTree.fromJson(map['tree']),
      validation: CourseEditorTreeValidation.fromJson(map['validation']),
      statistics: map['statistics'] == null
          ? const TreeBuildStatistics.empty()
          : TreeBuildStatistics.fromJson(map['statistics']),
    );
  }

  @override
  List<Object?> get props => [tree, validation, statistics];
}

String _lessonStableKey(String id) => 'lesson:$id';

String _exerciseStableKey({
  required String parentLessonId,
  required String id,
}) => 'exercise:$parentLessonId:$id';

Map<String, Object?> _requiredObject(Object? payload, String label) {
  if (payload is! Map) {
    throw FormatException('$label must be an object');
  }
  final result = <String, Object?>{};
  for (final entry in payload.entries) {
    final key = entry.key;
    if (key is! String) {
      throw FormatException('$label keys must be strings');
    }
    result[key] = entry.value;
  }
  return result;
}

List<Object?> _requiredList(Object? payload, String label) {
  if (payload is! List) {
    throw FormatException('$label must be a list');
  }
  return List<Object?>.from(payload);
}

String _requiredString(Map<String, Object?> map, String key, String label) {
  final value = map[key];
  if (value is String) return value;
  throw FormatException('$label.$key must be a string');
}

String? _optionalString(Map<String, Object?> map, String key, String label) {
  final value = map[key];
  if (value == null) return null;
  if (value is String) return value;
  throw FormatException('$label.$key must be a string');
}

int _requiredInt(Map<String, Object?> map, String key, String label) {
  final value = map[key];
  if (value is int) return value;
  throw FormatException('$label.$key must be an int');
}

int? _optionalInt(Map<String, Object?> map, String key, String label) {
  final value = map[key];
  if (value == null) return null;
  if (value is int) return value;
  throw FormatException('$label.$key must be an int');
}

void _requireOnlyKeys(
  Map<String, Object?> map,
  Set<String> allowedKeys,
  String label,
) {
  final unexpected = map.keys.toSet().difference(allowedKeys);
  if (unexpected.isNotEmpty) {
    throw FormatException(
      '$label contains unsupported keys: ${unexpected.join(', ')}',
    );
  }
}

void _requireStableKey({
  required String? actual,
  required String expected,
  required String label,
}) {
  if (actual == null || actual == expected) return;
  throw FormatException('$label must be $expected');
}
