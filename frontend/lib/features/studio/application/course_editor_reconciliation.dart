enum CourseEditorReconciliationTargetKind { lesson, exercise }

class CourseEditorReconciliationTarget {
  const CourseEditorReconciliationTarget.lesson(this.id)
    : kind = CourseEditorReconciliationTargetKind.lesson,
      parentLessonId = null;

  const CourseEditorReconciliationTarget.exercise({
    required this.id,
    required this.parentLessonId,
  }) : kind = CourseEditorReconciliationTargetKind.exercise;

  final CourseEditorReconciliationTargetKind kind;
  final String id;
  final String? parentLessonId;

  bool hasSameIdentityAs(CourseEditorReconciliationTarget? other) {
    return other != null &&
        kind == other.kind &&
        id == other.id &&
        parentLessonId == other.parentLessonId;
  }
}

class CourseEditorStructureRequestToken {
  const CourseEditorStructureRequestToken({
    required this.requestGeneration,
    required this.courseId,
    required this.target,
    required this.editorSessionKey,
    required this.contentRequestGeneration,
    required this.titleEditRevision,
    required this.bodyEditRevision,
    required this.targetWasReady,
  });

  final int requestGeneration;
  final String courseId;
  final CourseEditorReconciliationTarget? target;
  final int editorSessionKey;
  final int contentRequestGeneration;
  final int titleEditRevision;
  final int? bodyEditRevision;
  final bool targetWasReady;
}

class CourseEditorCurrentReconciliationState {
  const CourseEditorCurrentReconciliationState({
    required this.requestGeneration,
    required this.courseId,
    required this.target,
    required this.editorSessionKey,
    required this.contentRequestGeneration,
    required this.titleEditRevision,
    required this.bodyEditRevision,
    required this.targetIsReady,
    required this.targetIsPresent,
    required this.localEditorDirty,
    required this.titleInteractionActive,
  });

  final int requestGeneration;
  final String? courseId;
  final CourseEditorReconciliationTarget? target;
  final int editorSessionKey;
  final int contentRequestGeneration;
  final int titleEditRevision;
  final int? bodyEditRevision;
  final bool targetIsReady;
  final bool targetIsPresent;
  final bool localEditorDirty;
  final bool titleInteractionActive;
}

enum CourseEditorStructureReconciliationDecision {
  apply,
  merge,
  defer,
  ignoredStale,
  conflict,
}

CourseEditorStructureReconciliationDecision
decideCourseEditorStructureReconciliation({
  required CourseEditorStructureRequestToken request,
  required CourseEditorCurrentReconciliationState current,
}) {
  final requestTarget = request.target;
  final targetMatches = requestTarget == null
      ? current.target == null
      : requestTarget.hasSameIdentityAs(current.target);
  if (request.requestGeneration != current.requestGeneration ||
      request.courseId != current.courseId ||
      !targetMatches ||
      request.editorSessionKey != current.editorSessionKey ||
      request.contentRequestGeneration != current.contentRequestGeneration ||
      request.targetWasReady != current.targetIsReady) {
    return CourseEditorStructureReconciliationDecision.ignoredStale;
  }

  if (requestTarget == null || !request.targetWasReady) {
    return CourseEditorStructureReconciliationDecision.apply;
  }

  if (!current.targetIsPresent) {
    if (current.localEditorDirty || current.titleInteractionActive) {
      return CourseEditorStructureReconciliationDecision.conflict;
    }
    return CourseEditorStructureReconciliationDecision.apply;
  }

  final localInteractionAdvanced =
      request.titleEditRevision != current.titleEditRevision ||
      request.bodyEditRevision != current.bodyEditRevision ||
      current.localEditorDirty ||
      current.titleInteractionActive;
  return localInteractionAdvanced
      ? CourseEditorStructureReconciliationDecision.defer
      : CourseEditorStructureReconciliationDecision.merge;
}

enum CourseEditorTitleReconciliationDecision { apply, noOp, defer }

CourseEditorTitleReconciliationDecision decideCourseEditorTitleReconciliation({
  required String incomingTitle,
  required String currentTitle,
  required int requestTitleEditRevision,
  required int currentTitleEditRevision,
  required bool locallyDirty,
  required bool interactionActive,
}) {
  if (incomingTitle == currentTitle) {
    return CourseEditorTitleReconciliationDecision.noOp;
  }
  if (locallyDirty ||
      interactionActive ||
      requestTitleEditRevision != currentTitleEditRevision) {
    return CourseEditorTitleReconciliationDecision.defer;
  }
  return CourseEditorTitleReconciliationDecision.apply;
}
