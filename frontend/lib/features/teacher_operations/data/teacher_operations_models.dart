class TeacherOperationsProjection {
  const TeacherOperationsProjection({
    required this.schemaVersion,
    required this.projectionVersion,
    required this.generatedAt,
    required this.sourceAuthority,
    required this.teacher,
    required this.scope,
    required this.courses,
    required this.learners,
    required this.attention,
    required this.actions,
    required this.sources,
  });

  final String? schemaVersion;
  final String? projectionVersion;
  final DateTime? generatedAt;
  final String? sourceAuthority;
  final TeacherProjectionTeacher teacher;
  final TeacherProjectionScope scope;
  final List<TeacherCourseSummary> courses;
  final List<TeacherLearnerRow> learners;
  final List<TeacherAttentionItem> attention;
  final List<TeacherProjectionAction> actions;
  final List<SourceProvenance> sources;

  factory TeacherOperationsProjection.fromJson(Object? payload) {
    final json = _map(payload);
    return TeacherOperationsProjection(
      schemaVersion: _string(json['schema_version']),
      projectionVersion: _string(json['projection_version']),
      generatedAt: _dateTime(json['generated_at']),
      sourceAuthority: _string(json['source_authority']),
      teacher: TeacherProjectionTeacher.fromJson(json['teacher']),
      scope: TeacherProjectionScope.fromJson(json['scope']),
      courses: _list(json['courses'], TeacherCourseSummary.fromJson),
      learners: _list(json['learners'], TeacherLearnerRow.fromJson),
      attention: _list(json['attention'], TeacherAttentionItem.fromJson),
      actions: _list(json['actions'], TeacherProjectionAction.fromJson),
      sources: _list(json['sources'], SourceProvenance.fromJson),
    );
  }
}

class SourceProvenance {
  const SourceProvenance({
    required this.source,
    required this.authority,
    required this.modulePath,
    required this.symbol,
    required this.note,
  });

  final String? source;
  final String? authority;
  final String? modulePath;
  final String? symbol;
  final String? note;

  factory SourceProvenance.fromJson(Object? payload) {
    final json = _map(payload);
    return SourceProvenance(
      source: _string(json['source']),
      authority: _string(json['authority']),
      modulePath: _string(json['module_path']),
      symbol: _string(json['symbol']),
      note: _string(json['note']),
    );
  }
}

class TeacherProjectionAction {
  const TeacherProjectionAction({
    required this.action,
    required this.enabled,
    required this.target,
    required this.reason,
    required this.routePath,
    required this.authorityNote,
  });

  final String? action;
  final bool enabled;
  final Map<String, Object?> target;
  final String? reason;
  final String? routePath;
  final String? authorityNote;

  factory TeacherProjectionAction.fromJson(Object? payload) {
    final json = _map(payload);
    return TeacherProjectionAction(
      action: _string(json['action']),
      enabled: _bool(json['enabled']),
      target: _objectMap(json['target']),
      reason: _string(json['reason']),
      routePath: _string(json['route_path']),
      authorityNote: _string(json['authority_note']),
    );
  }
}

class TeacherProjectionTeacher {
  const TeacherProjectionTeacher({
    required this.userId,
    required this.role,
    required this.status,
  });

  final String? userId;
  final String? role;
  final String? status;

  factory TeacherProjectionTeacher.fromJson(Object? payload) {
    final json = _map(payload);
    return TeacherProjectionTeacher(
      userId: _string(json['user_id']),
      role: _string(json['role']),
      status: _string(json['status']),
    );
  }
}

class TeacherProjectionScope {
  const TeacherProjectionScope({
    required this.teacherId,
    required this.courseIds,
    required this.courseFamilyIds,
  });

  final String? teacherId;
  final List<String> courseIds;
  final List<String> courseFamilyIds;

  factory TeacherProjectionScope.fromJson(Object? payload) {
    final json = _map(payload);
    return TeacherProjectionScope(
      teacherId: _string(json['teacher_id']),
      courseIds: _stringList(json['course_ids']),
      courseFamilyIds: _stringList(json['course_family_ids']),
    );
  }
}

class TeacherCourseDripAuthoring {
  const TeacherCourseDripAuthoring({
    required this.mode,
    required this.scheduleLocked,
    required this.lockReason,
  });

  final String? mode;
  final bool scheduleLocked;
  final String? lockReason;

  factory TeacherCourseDripAuthoring.fromJson(Object? payload) {
    final json = _map(payload);
    return TeacherCourseDripAuthoring(
      mode: _string(json['mode']),
      scheduleLocked: _bool(json['schedule_locked']),
      lockReason: _string(json['lock_reason']),
    );
  }
}

class TeacherCourseSummary {
  const TeacherCourseSummary({
    required this.courseId,
    required this.slug,
    required this.title,
    required this.courseGroupId,
    required this.groupPosition,
    required this.visibility,
    required this.requiredEnrollmentSource,
    required this.enrollable,
    required this.purchasable,
    required this.dripAuthoring,
    required this.learnerCount,
  });

  final String? courseId;
  final String? slug;
  final String? title;
  final String? courseGroupId;
  final int groupPosition;
  final String? visibility;
  final String? requiredEnrollmentSource;
  final bool enrollable;
  final bool purchasable;
  final TeacherCourseDripAuthoring dripAuthoring;
  final int learnerCount;

  factory TeacherCourseSummary.fromJson(Object? payload) {
    final json = _map(payload);
    return TeacherCourseSummary(
      courseId: _string(json['course_id']),
      slug: _string(json['slug']),
      title: _string(json['title']),
      courseGroupId: _string(json['course_group_id']),
      groupPosition: _int(json['group_position']),
      visibility: _string(json['visibility']),
      requiredEnrollmentSource: _string(json['required_enrollment_source']),
      enrollable: _bool(json['enrollable']),
      purchasable: _bool(json['purchasable']),
      dripAuthoring: TeacherCourseDripAuthoring.fromJson(
        json['drip_authoring'],
      ),
      learnerCount: _int(json['learner_count']),
    );
  }
}

class TeacherLearnerIdentity {
  const TeacherLearnerIdentity({
    required this.userId,
    required this.displayName,
  });

  final String? userId;
  final String? displayName;

  factory TeacherLearnerIdentity.fromJson(Object? payload) {
    final json = _map(payload);
    return TeacherLearnerIdentity(
      userId: _string(json['user_id']),
      displayName: _string(json['display_name']),
    );
  }
}

class TeacherLearnerCourseRef {
  const TeacherLearnerCourseRef({
    required this.courseId,
    required this.slug,
    required this.title,
    required this.courseGroupId,
    required this.groupPosition,
  });

  final String? courseId;
  final String? slug;
  final String? title;
  final String? courseGroupId;
  final int groupPosition;

  factory TeacherLearnerCourseRef.fromJson(Object? payload) {
    final json = _map(payload);
    return TeacherLearnerCourseRef(
      courseId: _string(json['course_id']),
      slug: _string(json['slug']),
      title: _string(json['title']),
      courseGroupId: _string(json['course_group_id']),
      groupPosition: _int(json['group_position']),
    );
  }
}

class TeacherLearnerEnrollment {
  const TeacherLearnerEnrollment({
    required this.enrollmentId,
    required this.source,
    required this.grantedAt,
    required this.dripStartedAt,
    required this.currentUnlockPosition,
    required this.nextUnlockAt,
  });

  final String? enrollmentId;
  final String? source;
  final DateTime? grantedAt;
  final DateTime? dripStartedAt;
  final int currentUnlockPosition;
  final DateTime? nextUnlockAt;

  factory TeacherLearnerEnrollment.fromJson(Object? payload) {
    final json = _map(payload);
    return TeacherLearnerEnrollment(
      enrollmentId: _string(json['enrollment_id']),
      source: _string(json['source']),
      grantedAt: _dateTime(json['granted_at']),
      dripStartedAt: _dateTime(json['drip_started_at']),
      currentUnlockPosition: _int(json['current_unlock_position']),
      nextUnlockAt: _dateTime(json['next_unlock_at']),
    );
  }
}

class TeacherLearnerAccess {
  const TeacherLearnerAccess({
    required this.canAccess,
    required this.requiredEnrollmentSource,
    required this.isInDrip,
  });

  final bool canAccess;
  final String? requiredEnrollmentSource;
  final bool isInDrip;

  factory TeacherLearnerAccess.fromJson(Object? payload) {
    final json = _map(payload);
    return TeacherLearnerAccess(
      canAccess: _bool(json['can_access']),
      requiredEnrollmentSource: _string(json['required_enrollment_source']),
      isInDrip: _bool(json['is_in_drip']),
    );
  }
}

class TeacherLearnerProgress {
  const TeacherLearnerProgress({
    required this.completedLessonCount,
    required this.totalLessonCount,
    required this.availableLessonCount,
    required this.percent,
    required this.lastActivityAt,
    required this.state,
  });

  final int completedLessonCount;
  final int totalLessonCount;
  final int availableLessonCount;
  final double percent;
  final DateTime? lastActivityAt;
  final String? state;

  factory TeacherLearnerProgress.fromJson(Object? payload) {
    final json = _map(payload);
    return TeacherLearnerProgress(
      completedLessonCount: _int(json['completed_lesson_count']),
      totalLessonCount: _int(json['total_lesson_count']),
      availableLessonCount: _int(json['available_lesson_count']),
      percent: _double(json['percent']),
      lastActivityAt: _dateTime(json['last_activity_at']),
      state: _string(json['state']),
    );
  }
}

class TeacherCurrentLesson {
  const TeacherCurrentLesson({
    required this.lessonId,
    required this.title,
    required this.position,
    required this.availabilityState,
    required this.progressionState,
  });

  final String? lessonId;
  final String? title;
  final int position;
  final String? availabilityState;
  final String? progressionState;

  factory TeacherCurrentLesson.fromJson(Object? payload) {
    final json = _map(payload);
    if (json.isEmpty) return const TeacherCurrentLesson.empty();
    return TeacherCurrentLesson(
      lessonId: _string(json['lesson_id']),
      title: _string(json['title']),
      position: _int(json['position']),
      availabilityState: _string(json['availability_state']),
      progressionState: _string(json['progression_state']),
    );
  }

  const TeacherCurrentLesson.empty()
    : lessonId = null,
      title = null,
      position = 0,
      availabilityState = null,
      progressionState = null;
}

class TeacherLearnerAttentionState {
  const TeacherLearnerAttentionState({
    required this.severity,
    required this.codes,
  });

  final String? severity;
  final List<String> codes;

  factory TeacherLearnerAttentionState.fromJson(Object? payload) {
    final json = _map(payload);
    return TeacherLearnerAttentionState(
      severity: _string(json['severity']),
      codes: _stringList(json['codes']),
    );
  }
}

class TeacherAttentionItem {
  const TeacherAttentionItem({
    required this.attentionId,
    required this.severity,
    required this.code,
    required this.learnerId,
    required this.courseId,
    required this.lessonId,
    required this.sourceAuthority,
    required this.reasonCode,
    required this.messageTextId,
    required this.retryAfter,
    required this.evidence,
    required this.allowedActions,
  });

  final String? attentionId;
  final String? severity;
  final String? code;
  final String? learnerId;
  final String? courseId;
  final String? lessonId;
  final String? sourceAuthority;
  final String? reasonCode;
  final String? messageTextId;
  final DateTime? retryAfter;
  final Map<String, Object?> evidence;
  final List<TeacherProjectionAction> allowedActions;

  factory TeacherAttentionItem.fromJson(Object? payload) {
    final json = _map(payload);
    return TeacherAttentionItem(
      attentionId: _string(json['attention_id']),
      severity: _string(json['severity']),
      code: _string(json['code']),
      learnerId: _string(json['learner_id']),
      courseId: _string(json['course_id']),
      lessonId: _string(json['lesson_id']),
      sourceAuthority: _string(json['source_authority']),
      reasonCode: _string(json['reason_code']),
      messageTextId: _string(json['message_text_id']),
      retryAfter: _dateTime(json['retry_after']),
      evidence: _objectMap(json['evidence']),
      allowedActions: _list(
        json['allowed_actions'],
        TeacherProjectionAction.fromJson,
      ),
    );
  }
}

class TeacherLearnerRow {
  const TeacherLearnerRow({
    required this.rowId,
    required this.learner,
    required this.course,
    required this.enrollment,
    required this.access,
    required this.progress,
    required this.currentLesson,
    required this.attentionState,
    required this.actions,
  });

  final String? rowId;
  final TeacherLearnerIdentity learner;
  final TeacherLearnerCourseRef course;
  final TeacherLearnerEnrollment enrollment;
  final TeacherLearnerAccess access;
  final TeacherLearnerProgress progress;
  final TeacherCurrentLesson? currentLesson;
  final TeacherLearnerAttentionState attentionState;
  final List<TeacherProjectionAction> actions;

  factory TeacherLearnerRow.fromJson(Object? payload) {
    final json = _map(payload);
    final currentLessonPayload = json['current_lesson'];
    return TeacherLearnerRow(
      rowId: _string(json['row_id']),
      learner: TeacherLearnerIdentity.fromJson(json['learner']),
      course: TeacherLearnerCourseRef.fromJson(json['course']),
      enrollment: TeacherLearnerEnrollment.fromJson(json['enrollment']),
      access: TeacherLearnerAccess.fromJson(json['access']),
      progress: TeacherLearnerProgress.fromJson(json['progress']),
      currentLesson: currentLessonPayload == null
          ? null
          : TeacherCurrentLesson.fromJson(currentLessonPayload),
      attentionState: TeacherLearnerAttentionState.fromJson(
        json['attention_state'],
      ),
      actions: _list(json['actions'], TeacherProjectionAction.fromJson),
    );
  }
}

class TeacherLessonTimelineItem {
  const TeacherLessonTimelineItem({
    required this.lessonId,
    required this.title,
    required this.position,
    required this.availability,
    required this.progression,
    required this.completedAt,
  });

  final String? lessonId;
  final String? title;
  final int position;
  final String? availability;
  final String? progression;
  final DateTime? completedAt;

  factory TeacherLessonTimelineItem.fromJson(Object? payload) {
    final json = _map(payload);
    return TeacherLessonTimelineItem(
      lessonId: _string(json['lesson_id']),
      title: _string(json['title']),
      position: _int(json['position']),
      availability: _string(json['availability']),
      progression: _string(json['progression']),
      completedAt: _dateTime(json['completed_at']),
    );
  }
}

class TeacherContinueLearningTarget {
  const TeacherContinueLearningTarget({
    required this.lessonId,
    required this.courseId,
  });

  final String? lessonId;
  final String? courseId;

  factory TeacherContinueLearningTarget.fromJson(Object? payload) {
    final json = _map(payload);
    if (json.isEmpty) return const TeacherContinueLearningTarget.empty();
    return TeacherContinueLearningTarget(
      lessonId: _string(json['lesson_id']),
      courseId: _string(json['course_id']),
    );
  }

  const TeacherContinueLearningTarget.empty()
    : lessonId = null,
      courseId = null;
}

class TeacherContinueLearning {
  const TeacherContinueLearning({
    required this.status,
    required this.target,
    required this.lastOpenedAt,
    required this.updateSource,
  });

  final String? status;
  final TeacherContinueLearningTarget? target;
  final DateTime? lastOpenedAt;
  final String? updateSource;

  factory TeacherContinueLearning.fromJson(Object? payload) {
    final json = _map(payload);
    if (json.isEmpty) return const TeacherContinueLearning.empty();
    final targetPayload = json['target'];
    return TeacherContinueLearning(
      status: _string(json['status']),
      target: targetPayload == null
          ? null
          : TeacherContinueLearningTarget.fromJson(targetPayload),
      lastOpenedAt: _dateTime(json['last_opened_at']),
      updateSource: _string(json['update_source']),
    );
  }

  const TeacherContinueLearning.empty()
    : status = null,
      target = null,
      lastOpenedAt = null,
      updateSource = null;
}

class TeacherLatestCompletion {
  const TeacherLatestCompletion({
    required this.completionId,
    required this.lessonId,
    required this.completedAt,
    required this.completionSource,
  });

  final String? completionId;
  final String? lessonId;
  final DateTime? completedAt;
  final String? completionSource;

  factory TeacherLatestCompletion.fromJson(Object? payload) {
    final json = _map(payload);
    if (json.isEmpty) return const TeacherLatestCompletion.empty();
    return TeacherLatestCompletion(
      completionId: _string(json['completion_id']),
      lessonId: _string(json['lesson_id']),
      completedAt: _dateTime(json['completed_at']),
      completionSource: _string(json['completion_source']),
    );
  }

  const TeacherLatestCompletion.empty()
    : completionId = null,
      lessonId = null,
      completedAt = null,
      completionSource = null;
}

class TeacherCourseFamilyNextStep {
  const TeacherCourseFamilyNextStep({required this.raw});

  final Map<String, Object?> raw;

  String? get outcome => _string(raw['outcome']);
  String? get reasonCode => _string(raw['reason_code']);
  String? get targetCourseId => _string(raw['target_course_id']);
  String? get targetLessonId => _string(raw['target_lesson_id']);
  Map<String, Object?> get blockedReason => _objectMap(raw['blocked_reason']);
  Map<String, Object?> get evidence => _objectMap(raw['evidence']);
  bool get isEmpty => raw.isEmpty;

  factory TeacherCourseFamilyNextStep.fromJson(Object? payload) {
    return TeacherCourseFamilyNextStep(raw: _objectMap(payload));
  }
}

class TeacherLearnerDetailProjection {
  const TeacherLearnerDetailProjection({
    required this.learner,
    required this.course,
    required this.enrollment,
    required this.courseAccess,
    required this.progressSummary,
    required this.lessonTimeline,
    required this.continueLearning,
    required this.latestCompletion,
    required this.courseFamilyNextStep,
    required this.attention,
    required this.actions,
    required this.sources,
  });

  final TeacherLearnerIdentity learner;
  final TeacherLearnerCourseRef course;
  final TeacherLearnerEnrollment enrollment;
  final TeacherLearnerAccess courseAccess;
  final TeacherLearnerProgress progressSummary;
  final List<TeacherLessonTimelineItem> lessonTimeline;
  final TeacherContinueLearning? continueLearning;
  final TeacherLatestCompletion? latestCompletion;
  final TeacherCourseFamilyNextStep? courseFamilyNextStep;
  final List<TeacherAttentionItem> attention;
  final List<TeacherProjectionAction> actions;
  final List<SourceProvenance> sources;

  factory TeacherLearnerDetailProjection.fromJson(Object? payload) {
    final json = _map(payload);
    final continueLearningPayload = json['continue_learning'];
    final latestCompletionPayload = json['latest_completion'];
    final nextStepPayload = json['course_family_next_step'];
    return TeacherLearnerDetailProjection(
      learner: TeacherLearnerIdentity.fromJson(json['learner']),
      course: TeacherLearnerCourseRef.fromJson(json['course']),
      enrollment: TeacherLearnerEnrollment.fromJson(json['enrollment']),
      courseAccess: TeacherLearnerAccess.fromJson(json['course_access']),
      progressSummary: TeacherLearnerProgress.fromJson(
        json['progress_summary'],
      ),
      lessonTimeline: _list(
        json['lesson_timeline'],
        TeacherLessonTimelineItem.fromJson,
      ),
      continueLearning: continueLearningPayload == null
          ? null
          : TeacherContinueLearning.fromJson(continueLearningPayload),
      latestCompletion: latestCompletionPayload == null
          ? null
          : TeacherLatestCompletion.fromJson(latestCompletionPayload),
      courseFamilyNextStep: nextStepPayload == null
          ? null
          : TeacherCourseFamilyNextStep.fromJson(nextStepPayload),
      attention: _list(json['attention'], TeacherAttentionItem.fromJson),
      actions: _list(json['actions'], TeacherProjectionAction.fromJson),
      sources: _list(json['sources'], SourceProvenance.fromJson),
    );
  }
}

Map<String, Object?> _map(Object? value) {
  if (value is Map<String, Object?>) return value;
  if (value is Map) {
    return Map<String, Object?>.unmodifiable(
      value.map((key, value) => MapEntry(key.toString(), value)),
    );
  }
  return const <String, Object?>{};
}

Map<String, Object?> _objectMap(Object? value) => _map(value);

List<T> _list<T>(Object? value, T Function(Object? item) parser) {
  if (value is! Iterable) return <T>[];
  return value.map(parser).toList(growable: false);
}

List<String> _stringList(Object? value) {
  if (value is! Iterable) return const <String>[];
  return value
      .map(_string)
      .whereType<String>()
      .where((item) => item.trim().isNotEmpty)
      .toList(growable: false);
}

String? _string(Object? value) {
  if (value == null) return null;
  final text = value.toString().trim();
  return text.isEmpty ? null : text;
}

int _int(Object? value) {
  if (value is int) return value;
  if (value is num) return value.toInt();
  if (value is String) return int.tryParse(value.trim()) ?? 0;
  return 0;
}

double _double(Object? value) {
  if (value is double) return value;
  if (value is num) return value.toDouble();
  if (value is String) return double.tryParse(value.trim()) ?? 0;
  return 0;
}

bool _bool(Object? value) {
  if (value is bool) return value;
  if (value is num) return value != 0;
  if (value is String) {
    final normalized = value.trim().toLowerCase();
    return normalized == 'true' || normalized == '1' || normalized == 'yes';
  }
  return false;
}

DateTime? _dateTime(Object? value) {
  final text = _string(value);
  if (text == null) return null;
  return DateTime.tryParse(text);
}
