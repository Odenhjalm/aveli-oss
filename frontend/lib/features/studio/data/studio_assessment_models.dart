import 'package:aveli/features/assessments/data/assessment_review_models.dart';
import 'package:flutter/foundation.dart';
import 'package:aveli/features/assessments/data/assessment_presentation.dart';

import 'package:aveli/features/assessments/data/assessment_models.dart'
    show
        AssessmentQuestionKind,
        AssessmentScope,
        SurfaceTextBundle,
        rejectForbiddenAssessmentFields;


Object? _requiredField(Object? payload, String fieldName) {
  switch (payload) {
    case final Map data when data.containsKey(fieldName):
      return data[fieldName];
    case final Map _:
      throw StateError('Missing required field: $fieldName');
    default:
      throw StateError('Invalid payload for $fieldName');
  }
}

Object? _optionalField(Object? payload, String fieldName) {
  switch (payload) {
    case final Map data when data.containsKey(fieldName):
      return data[fieldName];
    case final Map _:
      return null;
    default:
      throw StateError('Invalid payload for $fieldName');
  }
}

String _requireString(Object? value, String fieldName) {
  switch (value) {
    case final String text when text.isNotEmpty:
      return text;
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

String _requireText(Object? value, String fieldName) {
  switch (value) {
    case final String text:
      return text;
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

String? _optionalString(Object? value, String fieldName) {
  switch (value) {
    case null:
      return null;
    case final String text:
      return text;
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

int _requireInt(Object? value, String fieldName) {
  switch (value) {
    case final int number:
      return number;
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

bool _requireBool(Object? value, String fieldName) {
  switch (value) {
    case final bool flag:
      return flag;
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

int? _optionalInt(Object? value, String fieldName) {
  switch (value) {
    case null:
      return null;
    case final int number:
      return number;
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

bool? _optionalBool(Object? value, String fieldName) {
  switch (value) {
    case null:
      return null;
    case final bool flag:
      return flag;
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

DateTime _requireDateTime(Object? value, String fieldName) {
  return DateTime.parse(_requireString(value, fieldName));
}

DateTime? _optionalDateTime(Object? value, String fieldName) {
  final raw = _optionalString(value, fieldName);
  if (raw == null) {
    return null;
  }
  return DateTime.parse(raw);
}

List<Object?> _requireList(Object? value, String fieldName) {
  switch (value) {
    case final List items:
      return items;
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

List<String> _requireStringList(Object? value, String fieldName) {
  return List<String>.unmodifiable(
    _requireList(
      value,
      fieldName,
    ).map((item) => _requireString(item, fieldName)),
  );
}

List<Object> _requireOptionList(Object? value) => List<Object>.unmodifiable(
  _requireList(value, 'options').map(
    (option) => option is bool ? option : _requireString(option, 'options'),
  ),
);

List<int> _requireIntList(Object? value, String fieldName) {
  return List<int>.unmodifiable(
    _requireList(value, fieldName).map((item) => _requireInt(item, fieldName)),
  );
}

Map<String, Object?> _requireMap(Object? value, String fieldName) {
  switch (value) {
    case final Map<String, Object?> data:
      return Map<String, Object?>.unmodifiable(data);
    case final Map data:
      return Map<String, Object?>.unmodifiable(Map<String, Object?>.from(data));
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

List<SurfaceRefusal> _publicationRefusalDetails(Object? payload) {
  final details = List<SurfaceRefusal>.unmodifiable(
    _requireList(
      _requiredField(payload, 'publication_refusal_details'),
      'publication_refusal_details',
    ).map(SurfaceRefusal.fromResponse),
  );
  final codes = _requireStringList(
    _requiredField(payload, 'publication_refusals'),
    'publication_refusals',
  ).toSet();
  if (!setEquals(codes, details.map((item) => item.code).toSet())) {
    throw StateError(
      'Publication refusal details do not match the reason codes',
    );
  }
  return details;
}

abstract final class StudioAssessmentTextIds {
  static const String bundleId = 'assessment.studio.v1';

  static const String practiceBundleId = 'practice.studio.v1';

  static const String sectionTitle = 'assessment.studio.section.title';
  static const String bankStatus = 'assessment.studio.bank.status';
  static const String generateCta = 'assessment.studio.generate.cta';
  static const String generateNoText = 'assessment.studio.generate.no_text';
  static const String reviewHeader = 'assessment.studio.review.header';
  static const String reviewSource = 'assessment.studio.review.source';
  static const String reviewApprove = 'assessment.studio.review.approve';
  static const String reviewEdit = 'assessment.studio.review.edit';
  static const String reviewRegenerate = 'assessment.studio.review.regenerate';
  static const String reviewReject = 'assessment.studio.review.reject';
  static const String checklistFollowsText =
      'assessment.studio.checklist.follows_text';
  static const String checklistOneAnswer =
      'assessment.studio.checklist.one_answer';
  static const String checklistNoTrick = 'assessment.studio.checklist.no_trick';
  static const String checklistBalanced =
      'assessment.studio.checklist.balanced';
  static const String publishTitle = 'assessment.studio.publish.title';
  static const String publishBody = 'assessment.studio.publish.body';
  static const String publishCta = 'assessment.studio.publish.cta';
  static const String publishRefusedBankTooSmall =
      'assessment.studio.publish.refused.bank_too_small';
  static const String publishRefusedUnapproved =
      'assessment.studio.publish.refused.unapproved';
  static const String publishRefusedNoSource =
      'assessment.studio.publish.refused.no_source';
  static const String publishRefusedBooleanInDiploma =
      'assessment.studio.publish.refused.boolean_in_diploma';
  static const String publishRefusedEmptyLesson =
      'assessment.studio.publish.refused.empty_lesson';
  static const String publishRefusedOperatorApproval =
      'assessment.studio.publish.refused.operator_approval';
  static const String publishRefusedQaConfirmation =
      'assessment.studio.publish.refused.qa_confirmation';
  static const String publishRefusedAveliPartMissing =
      'assessment.studio.publish.refused.aveli_part_missing';
  static const String publishRefusedDrawOutOfLaw =
      'assessment.studio.publish.refused.draw_out_of_law';
  static const String versionRetiredByLesson =
      'assessment.studio.version.retired_by_lesson';
  static const String signatureTitle = 'assessment.studio.signature.title';
  static const String signatureLabel = 'assessment.studio.signature.label';
  static const String signatureSave = 'assessment.studio.signature.save';
  static const String titleTitle = 'assessment.studio.title.title';
  static const String titleBody = 'assessment.studio.title.body';
  static const String titlePrefix = 'assessment.studio.title.prefix';
  static const String titleSubmit = 'assessment.studio.title.submit';
  static const String titlePending = 'assessment.studio.title.pending';
  static const String titleApproved = 'assessment.studio.title.approved';
  static const String qaCheckbox = 'assessment.studio.qa.checkbox';
  static const String resultsSubtests = 'assessment.studio.results.subtests';
  static const String resultsCredentials =
      'assessment.studio.results.credentials';
  static const String resultsHolders = 'assessment.studio.results.holders';
  static const String loading = 'assessment.studio.loading';
  static const String loadFailed = 'assessment.studio.load_failed';
  static const String saveFailed = 'assessment.studio.save_failed';
  static const String retry = 'assessment.studio.retry';
  static const String refresh = 'assessment.studio.refresh';
  static const String placementLessonLabel =
      'assessment.studio.placement.lesson.label';
  static const String placementTitleLabel =
      'assessment.studio.placement.title.label';
  static const String placementDrawLabel =
      'assessment.studio.placement.draw.label';
  static const String placementCreate = 'assessment.studio.placement.create';
  static const String placementScopeFamily =
      'assessment.studio.placement.scope.family';
  static const String questionAdd = 'assessment.studio.question.add';
  static const String questionKindLabel =
      'assessment.studio.question.kind.label';
  static const String questionSourceLesson =
      'assessment.studio.question.source.lesson.label';
  static const String questionSourceBlock =
      'assessment.studio.question.source.block.label';
  static const String questionEditTitle =
      'assessment.studio.question.edit.title';
  static const String questionPromptLabel =
      'assessment.studio.question.prompt.label';
  static const String questionOptionLabel =
      'assessment.studio.question.option.label';
  static const String questionCorrectOption =
      'assessment.studio.question.correct.option';
  static const String questionExplanationLabel =
      'assessment.studio.question.explanation.label';
  static const String questionSave = 'assessment.studio.question.save';
  static const String questionCancel = 'assessment.studio.question.cancel';
  static const String titleLabel = 'assessment.studio.title.label';

  static const String stepCreateAndGenerate =
      'assessment.studio.step.create_and_generate';
  static const String placementScopeCourse =
      'assessment.studio.placement.scope.course';
  static const String placementDelete = 'assessment.studio.placement.delete';
  static const String placementDeleted = 'assessment.studio.placement.deleted';
  static const String placementRefusedDrawLockedPublished =
      'assessment.studio.placement.refused.draw_locked.published';
  static const String placementRefusedDrawLockedOperatorApproved =
      'assessment.studio.placement.refused.draw_locked.operator_approved';
  static const String versionNew = 'assessment.studio.version.new';
  static const String reviewRejectConfirm =
      'assessment.studio.review.reject_confirm';
  static const String reviewApproved = 'assessment.studio.review.approved';
  static const String signatureRefusedSignatureLocked =
      'assessment.studio.signature.refused.signature_locked';
}

enum StudioAssessmentStatus {
  draft('draft'),
  published('published'),
  retired('retired');

  const StudioAssessmentStatus(this.wire);

  final String wire;

  static StudioAssessmentStatus parse(Object? value, String fieldName) {
    final raw = _requireString(value, fieldName);
    for (final status in values) {
      if (status.wire == raw) {
        return status;
      }
    }
    throw StateError('Unknown assessment status for $fieldName: $raw');
  }
}

enum StudioGenerationRunStatus {
  requested('requested'),
  running('running'),
  completed('completed'),
  failed('failed');

  const StudioGenerationRunStatus(this.wire);

  final String wire;

  bool get isTerminal => this == completed || this == failed;

  static StudioGenerationRunStatus parse(Object? value, String fieldName) {
    final raw = _requireString(value, fieldName);
    for (final status in values) {
      if (status.wire == raw) {
        return status;
      }
    }
    throw StateError('Unknown generation run status for $fieldName: $raw');
  }
}

enum StudioCredentialTitleStatus {
  proposed('proposed'),
  approved('approved');

  const StudioCredentialTitleStatus(this.wire);

  final String wire;

  static StudioCredentialTitleStatus parse(Object? value, String fieldName) {
    final raw = _requireString(value, fieldName);
    for (final status in values) {
      if (status.wire == raw) {
        return status;
      }
    }
    throw StateError('Unknown credential title status for $fieldName: $raw');
  }
}

enum StudioDrawLockReason {
  published(
    'published',
    StudioAssessmentTextIds.placementRefusedDrawLockedPublished,
  ),
  operatorApproved(
    'operator_approved',
    StudioAssessmentTextIds.placementRefusedDrawLockedOperatorApproved,
  );

  const StudioDrawLockReason(this.wire, this.textId);

  final String wire;

  final String textId;

  static StudioDrawLockReason parse(Object? value, String fieldName) {
    final raw = _requireString(value, fieldName);
    for (final reason in values) {
      if (reason.wire == raw) {
        return reason;
      }
    }
    throw StateError('Unknown draw lock reason for $fieldName: $raw');
  }

  static StudioDrawLockReason? parseOptional(Object? value, String fieldName) {
    if (value == null) {
      return null;
    }
    return parse(value, fieldName);
  }
}

@immutable
class StudioDrawLock {
  const StudioDrawLock({required this.locked, required this.reason});

  final bool locked;
  final StudioDrawLockReason? reason;

  factory StudioDrawLock.fromResponse(Object? payload) {
    return StudioDrawLock(
      locked: _requireBool(_requiredField(payload, 'locked'), 'locked'),
      reason: StudioDrawLockReason.parseOptional(
        _requiredField(payload, 'reason'),
        'reason',
      ),
    );
  }

  static StudioDrawLock? fromOptionalResponse(Object? payload) {
    if (payload == null) {
      return null;
    }
    return StudioDrawLock.fromResponse(payload);
  }
}

enum StudioOperatorApprovalState {
  approved('approved'),
  missing('missing'),
  invalidated('invalidated');

  const StudioOperatorApprovalState(this.wire);

  final String wire;

  static StudioOperatorApprovalState parse(Object? value, String fieldName) {
    final raw = _requireString(value, fieldName);
    for (final state in values) {
      if (state.wire == raw) {
        return state;
      }
    }
    throw StateError('Unknown operator approval state for $fieldName: $raw');
  }
}

enum StudioOperatorApprovalReason {
  questionsChanged('questions_changed'),
  lessonsChanged('lessons_changed'),
  settingsChanged('settings_changed');

  const StudioOperatorApprovalReason(this.wire);

  final String wire;

  static StudioOperatorApprovalReason parse(Object? value, String fieldName) {
    final raw = _requireString(value, fieldName);
    for (final reason in values) {
      if (reason.wire == raw) {
        return reason;
      }
    }
    throw StateError('Unknown operator approval reason for $fieldName: $raw');
  }

  static StudioOperatorApprovalReason? parseOptional(
    Object? value,
    String fieldName,
  ) {
    if (value == null) {
      return null;
    }
    return parse(value, fieldName);
  }
}

@immutable
class StudioOperatorApproval {
  const StudioOperatorApproval({required this.state, required this.reason});

  final StudioOperatorApprovalState state;
  final StudioOperatorApprovalReason? reason;

  factory StudioOperatorApproval.fromResponse(Object? payload) {
    return StudioOperatorApproval(
      state: StudioOperatorApprovalState.parse(
        _requiredField(payload, 'state'),
        'state',
      ),
      reason: StudioOperatorApprovalReason.parseOptional(
        _requiredField(payload, 'reason'),
        'reason',
      ),
    );
  }

  static StudioOperatorApproval? fromOptionalResponse(Object? payload) {
    if (payload == null) {
      return null;
    }
    return StudioOperatorApproval.fromResponse(payload);
  }
}

@immutable
class StudioNamedRef {
  const StudioNamedRef({required this.id, required this.title});

  final String id;
  final String title;

  factory StudioNamedRef.fromResponse(Object? payload) {
    return StudioNamedRef(
      id: _requireString(_requiredField(payload, 'id'), 'id'),
      title: _requireString(_requiredField(payload, 'title'), 'title'),
    );
  }

  static StudioNamedRef? fromOptionalResponse(Object? payload) {
    if (payload == null) {
      return null;
    }
    return StudioNamedRef.fromResponse(payload);
  }
}

@immutable
class StudioPremiumStep {
  const StudioPremiumStep({required this.index, required this.total});

  final int index;
  final int total;

  factory StudioPremiumStep.fromResponse(Object? payload) {
    return StudioPremiumStep(
      index: _requireInt(_requiredField(payload, 'index'), 'index'),
      total: _requireInt(_requiredField(payload, 'total'), 'total'),
    );
  }

  static StudioPremiumStep? fromOptionalResponse(Object? payload) {
    if (payload == null) {
      return null;
    }
    return StudioPremiumStep.fromResponse(payload);
  }
}

@immutable
class StudioFamilyFacts {
  const StudioFamilyFacts({
    this.presentation = SurfacePresentation.empty,
    required this.isIntroCourse,
    required this.isStep,
    required this.isLastCourse,
    required this.diplomaEligible,
    required this.premiumStep,
    required this.lastCourse,
    required this.diplomaAssessment,
  });

  final bool isIntroCourse;
  final bool isStep;
  final bool isLastCourse;
  final bool diplomaEligible;
  final StudioPremiumStep? premiumStep;
  final StudioNamedRef? lastCourse;
  final StudioNamedRef? diplomaAssessment;
  final SurfacePresentation presentation;

  String? get createConfirm => presentation.optional('create_confirm');

  factory StudioFamilyFacts.fromResponse(Object? payload) {
    return StudioFamilyFacts(
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
      ),
      isIntroCourse: _requireBool(
        _requiredField(payload, 'is_intro_course'),
        'is_intro_course',
      ),
      isStep: _requireBool(_requiredField(payload, 'is_step'), 'is_step'),
      isLastCourse: _requireBool(
        _requiredField(payload, 'is_last_course'),
        'is_last_course',
      ),
      diplomaEligible: _requireBool(
        _requiredField(payload, 'diploma_eligible'),
        'diploma_eligible',
      ),
      premiumStep: StudioPremiumStep.fromOptionalResponse(
        _requiredField(payload, 'premium_step'),
      ),
      lastCourse: StudioNamedRef.fromOptionalResponse(
        _requiredField(payload, 'last_course'),
      ),
      diplomaAssessment: StudioNamedRef.fromOptionalResponse(
        _requiredField(payload, 'diploma_assessment'),
      ),
    );
  }

  static StudioFamilyFacts? fromOptionalResponse(Object? payload) {
    if (payload == null) {
      return null;
    }
    return StudioFamilyFacts.fromResponse(payload);
  }
}

@immutable
class StudioFamilyShare {
  const StudioFamilyShare({
    this.presentation = SurfacePresentation.empty,
    this.need,
    required this.quota,
    required this.drafted,
    required this.approved,
  });

  final int quota;
  final int drafted;
  final int approved;
  final int? need;
  final SurfacePresentation presentation;

  factory StudioFamilyShare.fromResponse(Object? payload) {
    return StudioFamilyShare(
      presentation: SurfacePresentation.fromResponse(
        _optionalField(payload, 'presentation') ?? const <String, Object?>{},
      ),
      need: _optionalInt(_optionalField(payload, 'need'), 'need'),
      quota: _requireInt(_requiredField(payload, 'quota'), 'quota'),
      drafted: _requireInt(_requiredField(payload, 'drafted'), 'drafted'),
      approved: _requireInt(_requiredField(payload, 'approved'), 'approved'),
    );
  }

  static StudioFamilyShare? fromOptionalResponse(Object? payload) {
    if (payload == null) {
      return null;
    }
    return StudioFamilyShare.fromResponse(payload);
  }
}

@immutable
class StudioDiplomaDrawOption {
  const StudioDiplomaDrawOption({
    required this.draw,
    required this.bank,
    required this.isDefault,
    required this.presentation,
  });

  final int draw;
  final int bank;
  final bool isDefault;
  final SurfacePresentation presentation;

  factory StudioDiplomaDrawOption.fromResponse(Object? payload) {
    return StudioDiplomaDrawOption(
      draw: _requireInt(_requiredField(payload, 'draw'), 'draw'),
      bank: _requireInt(_requiredField(payload, 'bank'), 'bank'),
      isDefault: _requireBool(_requiredField(payload, 'default'), 'default'),
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
        requiredFields: const {'label', 'create_confirm'},
      ),
    );
  }

  static List<StudioDiplomaDrawOption>? listFromOptionalResponse(
    Object? payload,
  ) {
    if (payload == null) {
      return null;
    }
    return List<StudioDiplomaDrawOption>.unmodifiable(
      _requireList(
        payload,
        'diploma_draw_options',
      ).map(StudioDiplomaDrawOption.fromResponse),
    );
  }
}

@immutable
class StudioGenerationNeed {
  const StudioGenerationNeed({
    required this.lessons,
    required this.subtest,
    required this.familyShare,
    required this.total,
  });

  final int lessons;
  final int subtest;
  final int familyShare;
  final int total;

  factory StudioGenerationNeed.fromResponse(Object? payload) {
    return StudioGenerationNeed(
      lessons: _requireInt(_requiredField(payload, 'lessons'), 'lessons'),
      subtest: _requireInt(_requiredField(payload, 'subtest'), 'subtest'),
      familyShare: _requireInt(
        _requiredField(payload, 'family_share'),
        'family_share',
      ),
      total: _requireInt(_requiredField(payload, 'total'), 'total'),
    );
  }
}

@immutable
class StudioGenerationTarget {
  const StudioGenerationTarget({
    required this.assessmentId,
    required this.scope,
    required this.need,
    required this.textLessons,
    required this.share,
  });

  final String assessmentId;
  final AssessmentScope scope;
  final int need;
  final int textLessons;

  final int? share;

  factory StudioGenerationTarget.fromResponse(Object? payload) {
    return StudioGenerationTarget(
      assessmentId: _requireString(
        _requiredField(payload, 'assessment_id'),
        'assessment_id',
      ),
      scope: AssessmentScope.parse(_requiredField(payload, 'scope'), 'scope'),
      need: _requireInt(_requiredField(payload, 'need'), 'need'),
      textLessons: _requireInt(
        _requiredField(payload, 'text_lessons'),
        'text_lessons',
      ),
      share: _optionalInt(_requiredField(payload, 'share'), 'share'),
    );
  }
}

@immutable
class StudioGenerationProgress {
  const StudioGenerationProgress({
    required this.lessonsDone,
    required this.lessonsTotal,
    required this.lessonsSkipped,
    required this.draftsSoFar,
  });

  final int lessonsDone;
  final int lessonsTotal;
  final int lessonsSkipped;
  final int draftsSoFar;

  factory StudioGenerationProgress.fromResponse(Object? payload) {
    return StudioGenerationProgress(
      lessonsDone: _requireInt(
        _requiredField(payload, 'lessons_done'),
        'lessons_done',
      ),
      lessonsTotal: _requireInt(
        _requiredField(payload, 'lessons_total'),
        'lessons_total',
      ),
      lessonsSkipped: _requireInt(
        _requiredField(payload, 'lessons_skipped'),
        'lessons_skipped',
      ),
      draftsSoFar: _requireInt(
        _requiredField(payload, 'drafts_so_far'),
        'drafts_so_far',
      ),
    );
  }

  static StudioGenerationProgress? fromOptionalResponse(Object? payload) {
    if (payload == null) {
      return null;
    }
    return StudioGenerationProgress.fromResponse(payload);
  }
}

@immutable
class StudioGenerationWritten {
  const StudioGenerationWritten({
    required this.assessmentId,
    required this.count,
  });

  final String assessmentId;
  final int count;

  factory StudioGenerationWritten.fromResponse(Object? payload) {
    return StudioGenerationWritten(
      assessmentId: _requireString(
        _requiredField(payload, 'assessment_id'),
        'assessment_id',
      ),
      count: _requireInt(_requiredField(payload, 'count'), 'count'),
    );
  }

  static List<StudioGenerationWritten> listFromOptionalResponse(
    Object? payload,
  ) {
    if (payload == null) {
      return const [];
    }
    return List<StudioGenerationWritten>.unmodifiable(
      _requireList(
        payload,
        'written',
      ).map(StudioGenerationWritten.fromResponse),
    );
  }
}

@immutable
class StudioAssessment {
  const StudioAssessment({
    required this.id,
    required this.courseFamilyId,
    required this.scope,
    required this.courseId,
    required this.lessonId,
    required this.title,
    required this.servedQuestionCount,
    required this.status,
    required this.authorUserId,
    required this.createdAt,
    required this.updatedAt,
  });

  final String id;
  final String courseFamilyId;
  final AssessmentScope scope;
  final String? courseId;
  final String? lessonId;
  final String title;
  final int servedQuestionCount;
  final StudioAssessmentStatus status;
  final String authorUserId;
  final DateTime createdAt;
  final DateTime updatedAt;

  factory StudioAssessment.fromResponse(Object? payload) {
    rejectForbiddenAssessmentFields(payload, const <String>{
      'correct',
      'answer_keys',
      'keys',
    }, 'studio assessment');
    return StudioAssessment(
      id: _requireString(_requiredField(payload, 'id'), 'id'),
      courseFamilyId: _requireString(
        _requiredField(payload, 'course_family_id'),
        'course_family_id',
      ),
      scope: AssessmentScope.parse(_requiredField(payload, 'scope'), 'scope'),
      courseId: _optionalString(
        _requiredField(payload, 'course_id'),
        'course_id',
      ),
      lessonId: _optionalString(
        _requiredField(payload, 'lesson_id'),
        'lesson_id',
      ),
      title: _requireString(_requiredField(payload, 'title'), 'title'),
      servedQuestionCount: _requireInt(
        _requiredField(payload, 'served_question_count'),
        'served_question_count',
      ),
      status: StudioAssessmentStatus.parse(
        _requiredField(payload, 'status'),
        'status',
      ),
      authorUserId: _requireString(
        _requiredField(payload, 'author_user_id'),
        'author_user_id',
      ),
      createdAt: _requireDateTime(
        _requiredField(payload, 'created_at'),
        'created_at',
      ),
      updatedAt: _requireDateTime(
        _requiredField(payload, 'updated_at'),
        'updated_at',
      ),
    );
  }
}

@immutable
class StudioAssessmentVersion {
  const StudioAssessmentVersion({
    this.presentation = SurfacePresentation.empty,
    required this.id,
    required this.assessmentId,
    required this.version,
    required this.publishedAt,
    required this.publishedBy,
    required this.questionBankHash,
    required this.lessonIds,
    required this.operatorApprovedBy,
    required this.operatorApprovedAt,
    required this.createdAt,
  });

  final String id;
  final String assessmentId;
  final int version;
  final DateTime? publishedAt;
  final String? publishedBy;
  final String? questionBankHash;
  final List<String> lessonIds;
  final String? operatorApprovedBy;
  final DateTime? operatorApprovedAt;
  final DateTime createdAt;

  bool get isPublished => publishedAt != null;

  bool get isOperatorApproved => operatorApprovedAt != null;

  final SurfacePresentation presentation;

  factory StudioAssessmentVersion.fromResponse(Object? payload) {
    return StudioAssessmentVersion(
      presentation: SurfacePresentation.fromResponse(
        _optionalField(payload, 'presentation') ?? const <String, Object?>{},
      ),
      id: _requireString(_requiredField(payload, 'id'), 'id'),
      assessmentId: _requireString(
        _requiredField(payload, 'assessment_id'),
        'assessment_id',
      ),
      version: _requireInt(_requiredField(payload, 'version'), 'version'),
      publishedAt: _optionalDateTime(
        _requiredField(payload, 'published_at'),
        'published_at',
      ),
      publishedBy: _optionalString(
        _requiredField(payload, 'published_by'),
        'published_by',
      ),
      questionBankHash: _optionalString(
        _requiredField(payload, 'question_bank_hash'),
        'question_bank_hash',
      ),
      lessonIds: _requireStringList(
        _requiredField(payload, 'lesson_ids'),
        'lesson_ids',
      ),
      operatorApprovedBy: _optionalString(
        _requiredField(payload, 'operator_approved_by'),
        'operator_approved_by',
      ),
      operatorApprovedAt: _optionalDateTime(
        _requiredField(payload, 'operator_approved_at'),
        'operator_approved_at',
      ),
      createdAt: _requireDateTime(
        _requiredField(payload, 'created_at'),
        'created_at',
      ),
    );
  }

  static StudioAssessmentVersion? fromOptionalResponse(Object? payload) {
    if (payload == null) {
      return null;
    }
    return StudioAssessmentVersion.fromResponse(payload);
  }
}

@immutable
class StudioVersionRef {
  const StudioVersionRef({required this.id, required this.version});

  final String id;
  final int version;

  factory StudioVersionRef.fromResponse(Object? payload) {
    return StudioVersionRef(
      id: _requireString(_requiredField(payload, 'id'), 'id'),
      version: _requireInt(_requiredField(payload, 'version'), 'version'),
    );
  }
}

@immutable
class StudioCourseAssessmentRow {
  const StudioCourseAssessmentRow({
    this.presentation = SurfacePresentation.empty,
    this.review,
    this.reviewRefusals = const [],
    this.reviewNotices = const [],
    this.publicationRefusalDetails = const [],
    this.canDelete = false,
    this.drawLocked,
    this.canNewVersion = false,
    this.operatorApproval,
    required this.assessment,
    required this.draftVersion,
    required this.publishedVersion,
    required this.bankSize,
    required this.drawSize,
    required this.publicationRefusals,
  });

  final StudioAssessment assessment;
  final StudioAssessmentVersion? draftVersion;
  final StudioAssessmentVersion? publishedVersion;
  final int bankSize;
  final int drawSize;
  final List<String> publicationRefusals;
  final SurfacePresentation presentation;
  final AssessmentReviewState? review;
  final List<SurfaceRefusal> reviewRefusals;
  final List<AssessmentReviewNotice> reviewNotices;
  final List<SurfaceRefusal> publicationRefusalDetails;

  final bool canDelete;
  final StudioDrawLock? drawLocked;
  final bool canNewVersion;
  final StudioOperatorApproval? operatorApproval;

  bool get isPublishable =>
      publicationRefusals.isEmpty &&
      (assessment.scope != AssessmentScope.family ||
          review?.allows('publish') == true);

  bool get isDrawLocked => drawLocked?.locked ?? false;

  String? get deleteConfirm => presentation.optional('delete_confirm');

  bool get canOfferDelete => canDelete && deleteConfirm != null;

  String? get newVersionConfirm => presentation.optional('new_version_confirm');

  bool get canOfferNewVersion => canNewVersion && newVersionConfirm != null;

  factory StudioCourseAssessmentRow.fromResponse(Object? payload) {
    return StudioCourseAssessmentRow(
      review: AssessmentReviewState.optional(_optionalField(payload, 'review')),
      reviewRefusals: _reviewRefusals(payload),
      reviewNotices: AssessmentReviewNotice.list(
        _optionalField(payload, 'review_notices'),
      ),
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
        requiredFields: {
          'title',
          'draw',
          if (_requiredField(payload, 'draft_version') != null) ...{
            'publish_title',
            'publish_body',
          },
        },
      ),
      publicationRefusalDetails: _publicationRefusalDetails(payload),
      assessment: StudioAssessment.fromResponse(
        _requiredField(payload, 'assessment'),
      ),
      draftVersion: StudioAssessmentVersion.fromOptionalResponse(
        _requiredField(payload, 'draft_version'),
      ),
      publishedVersion: StudioAssessmentVersion.fromOptionalResponse(
        _requiredField(payload, 'published_version'),
      ),
      bankSize: _requireInt(_requiredField(payload, 'bank_size'), 'bank_size'),
      drawSize: _requireInt(_requiredField(payload, 'draw_size'), 'draw_size'),
      publicationRefusals: _requireStringList(
        _requiredField(payload, 'publication_refusals'),
        'publication_refusals',
      ),
      canDelete:
          _optionalBool(_optionalField(payload, 'can_delete'), 'can_delete') ??
          false,
      drawLocked: StudioDrawLock.fromOptionalResponse(
        _optionalField(payload, 'draw_locked'),
      ),
      canNewVersion:
          _optionalBool(
            _optionalField(payload, 'can_new_version'),
            'can_new_version',
          ) ??
          false,
      operatorApproval: StudioOperatorApproval.fromOptionalResponse(
        _optionalField(payload, 'operator_approval'),
      ),
    );
  }

  static StudioCourseAssessmentRow? fromOptionalResponse(Object? payload) {
    if (payload == null) {
      return null;
    }
    return StudioCourseAssessmentRow.fromResponse(payload);
  }
}

@immutable
class StudioSourceBlockOption {
  const StudioSourceBlockOption({
    required this.block,
    required this.label,
    this.blockId,
  });

  final int block;
  final String? blockId;

  final String label;

  factory StudioSourceBlockOption.fromResponse(Object? payload) {
    final block = _requireInt(_requiredField(payload, 'block'), 'block');
    if (block < 0) throw StateError('Invalid source block index');
    final blockId = payload is Map && payload.containsKey('block_id')
        ? _requireString(_requiredField(payload, 'block_id'), 'block_id')
        : null;
    if (blockId != null && blockId.trim().isEmpty) {
      throw StateError('Invalid source block id');
    }
    final label = _requireString(
      _requiredField(_requiredField(payload, 'presentation'), 'label'),
      'label',
    );
    if (label.trim().isEmpty) throw StateError('Invalid source block label');
    return StudioSourceBlockOption(
      block: block,
      blockId: blockId,
      label: label,
    );
  }
}

@immutable
class StudioLessonOption {
  const StudioLessonOption({
    required this.id,
    required this.title,
    required this.position,
    required this.presentation,
    this.sourceBlocks,
  });
  final String id;
  final String title;
  final int position;
  final SurfacePresentation presentation;

  final List<StudioSourceBlockOption>? sourceBlocks;

  static List<StudioSourceBlockOption>? _parseSourceBlocks(Object? payload) {
    if (payload == null) return null;
    final blocks = _requireList(
      payload,
      'source_blocks',
    ).map(StudioSourceBlockOption.fromResponse).toList(growable: false);
    final indexes = <int>{};
    if (blocks.any((option) => !indexes.add(option.block))) {
      throw StateError('Duplicate source block index');
    }
    return List<StudioSourceBlockOption>.unmodifiable(blocks);
  }

  factory StudioLessonOption.fromResponse(Object? payload) =>
      StudioLessonOption(
        id: _requireString(_requiredField(payload, 'lesson_id'), 'lesson_id'),
        title: _requireString(
          _requiredField(payload, 'lesson_title'),
          'lesson_title',
        ),
        position: _requireInt(_requiredField(payload, 'position'), 'position'),
        presentation: SurfacePresentation.fromResponse(
          _requiredField(payload, 'presentation'),
          requiredFields: const {'label'},
        ),
        sourceBlocks: _parseSourceBlocks(
          _optionalField(payload, 'source_blocks'),
        ),
      );
}

@immutable
class StudioCourseAssessmentsPayload {
  const StudioCourseAssessmentsPayload({
    this.presentation = SurfacePresentation.empty,
    this.lessonOptions = const [],
    this.reviewNotices = const [],
    this.family,
    this.familyShare,
    this.diplomaDrawOptions,
    this.generation,
    required this.courseId,
    required this.courseFamilyId,
    required this.assessments,
    required this.familyAssessment,
    required this.credentialDefinition,
    required this.text,
  });

  final String courseId;
  final String? courseFamilyId;
  final List<StudioCourseAssessmentRow> assessments;
  final StudioCourseAssessmentRow? familyAssessment;

  final StudioCredentialDefinition? credentialDefinition;

  final SurfaceTextBundle text;
  final SurfacePresentation presentation;
  final List<StudioLessonOption> lessonOptions;
  final List<AssessmentReviewNotice> reviewNotices;

  final StudioFamilyFacts? family;
  final StudioFamilyShare? familyShare;
  final List<StudioDiplomaDrawOption>? diplomaDrawOptions;
  final StudioGenerationState? generation;

  factory StudioCourseAssessmentsPayload.fromResponse(Object? payload) {
    return StudioCourseAssessmentsPayload(
      reviewNotices: AssessmentReviewNotice.list(
        _optionalField(payload, 'review_notices'),
      ),
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
        requiredFields: const {'bank_status'},
      ),
      family: StudioFamilyFacts.fromOptionalResponse(
        _optionalField(payload, 'family'),
      ),
      familyShare: StudioFamilyShare.fromOptionalResponse(
        _optionalField(payload, 'family_share'),
      ),
      diplomaDrawOptions: StudioDiplomaDrawOption.listFromOptionalResponse(
        _optionalField(payload, 'diploma_draw_options'),
      ),
      generation: StudioGenerationState.fromOptionalResponse(
        _optionalField(payload, 'generation'),
      ),
      lessonOptions: List<StudioLessonOption>.unmodifiable(
        _requireList(
          _requiredField(payload, 'lesson_options'),
          'lesson_options',
        ).map(StudioLessonOption.fromResponse),
      ),
      courseId: _requireString(
        _requiredField(payload, 'course_id'),
        'course_id',
      ),
      courseFamilyId: _optionalString(
        _requiredField(payload, 'course_family_id'),
        'course_family_id',
      ),
      assessments: List<StudioCourseAssessmentRow>.unmodifiable(
        _requireList(
          _requiredField(payload, 'assessments'),
          'assessments',
        ).map(StudioCourseAssessmentRow.fromResponse),
      ),
      familyAssessment: StudioCourseAssessmentRow.fromOptionalResponse(
        _requiredField(payload, 'family_assessment'),
      ),
      credentialDefinition: switch (_requiredField(
        payload,
        'credential_definition',
      )) {
        null => null,
        final Object definition => StudioCredentialDefinition.fromResponse(
          definition,
        ),
      },
      text: SurfaceTextBundle.parse(
        _optionalField(payload, 'text_bundles'),
        bundleIds: const <String>{
          StudioAssessmentTextIds.bundleId,
          StudioAssessmentTextIds.practiceBundleId,
        },
      ),
    );
  }
}

@immutable
class StudioDraftQuestion {
  const StudioDraftQuestion({
    this.presentation = SurfacePresentation.empty,
    this.editorRevision,
    required this.id,
    required this.versionId,
    required this.position,
    required this.kind,
    required this.prompt,
    required this.options,
    required this.explanation,
    required this.sourceBlockRef,
    required this.authoredByAuthority,
    required this.source,
    required this.approvedBy,
    required this.approvedAt,
    required this.createdAt,
    required this.correct,
  });

  final String id;
  final String versionId;

  final String? editorRevision;
  final int position;
  final AssessmentQuestionKind kind;
  final String prompt;
  final List<Object> options;
  final String explanation;
  final Map<String, Object?> sourceBlockRef;
  final String authoredByAuthority;
  final Map<String, Object?> source;
  final String? approvedBy;
  final DateTime? approvedAt;
  final DateTime createdAt;

  final List<int> correct;
  final SurfacePresentation presentation;

  bool get isApproved => approvedAt != null;

  factory StudioDraftQuestion.fromResponse(Object? payload) {
    final editorRevision = _optionalString(
      _optionalField(payload, 'editor_revision'),
      'editor_revision',
    );
    if (editorRevision != null &&
        !RegExp(r'^[0-9a-f]{64}$').hasMatch(editorRevision)) {
      throw StateError('Invalid editor_revision');
    }
    return StudioDraftQuestion(
      editorRevision: editorRevision,
      presentation: SurfacePresentation.fromResponse(
        _optionalField(payload, 'presentation') ?? const <String, Object?>{},
      ),
      id: _requireString(_requiredField(payload, 'id'), 'id'),
      versionId: _requireString(
        _requiredField(payload, 'version_id'),
        'version_id',
      ),
      position: _requireInt(_requiredField(payload, 'position'), 'position'),
      kind: AssessmentQuestionKind.parse(
        _requiredField(payload, 'kind'),
        'kind',
      ),
      prompt: _requireString(_requiredField(payload, 'prompt'), 'prompt'),
      options: _requireOptionList(_requiredField(payload, 'options')),
      explanation: _requireText(
        _requiredField(payload, 'explanation'),
        'explanation',
      ),
      sourceBlockRef: _requireMap(
        _requiredField(payload, 'source_block_ref') ??
            const <String, Object?>{},
        'source_block_ref',
      ),
      authoredByAuthority: _requireString(
        _requiredField(payload, 'authored_by_authority'),
        'authored_by_authority',
      ),
      source: _requireMap(_requiredField(payload, 'source'), 'source'),
      approvedBy: _optionalString(
        _requiredField(payload, 'approved_by'),
        'approved_by',
      ),
      approvedAt: _optionalDateTime(
        _requiredField(payload, 'approved_at'),
        'approved_at',
      ),
      createdAt: _requireDateTime(
        _requiredField(payload, 'created_at'),
        'created_at',
      ),
      correct: _requireIntList(_requiredField(payload, 'correct'), 'correct'),
    );
  }
}

@immutable
class StudioDraftQuestionEditorState {
  const StudioDraftQuestionEditorState({
    required this.assessmentId,
    required this.version,
    required this.questions,
    required this.editable,
  });

  final String assessmentId;
  final StudioVersionRef version;
  final List<StudioDraftQuestion> questions;
  final bool editable;

  factory StudioDraftQuestionEditorState.fromResponse(Object? payload) =>
      StudioDraftQuestionEditorState(
        assessmentId: _requireString(
          _requiredField(payload, 'assessment_id'),
          'assessment_id',
        ),
        version: StudioVersionRef.fromResponse(
          _requiredField(payload, 'version'),
        ),
        questions: List<StudioDraftQuestion>.unmodifiable(
          _requireList(
            _requiredField(payload, 'questions'),
            'questions',
          ).map(StudioDraftQuestion.fromResponse),
        ),
        editable: _requireBool(_requiredField(payload, 'editable'), 'editable'),
      );
}

@immutable
class StudioDraftQuestionsSaveReceipt {
  const StudioDraftQuestionsSaveReceipt({
    required this.assessmentId,
    required this.version,
    required this.questions,
    required this.presentation,
  });

  final String assessmentId;
  final StudioVersionRef version;
  final List<StudioDraftQuestion> questions;
  final SurfacePresentation presentation;

  factory StudioDraftQuestionsSaveReceipt.fromResponse(Object? payload) =>
      StudioDraftQuestionsSaveReceipt(
        assessmentId: _requireString(
          _requiredField(payload, 'assessment_id'),
          'assessment_id',
        ),
        version: StudioVersionRef.fromResponse(
          _requiredField(payload, 'version'),
        ),
        questions: List<StudioDraftQuestion>.unmodifiable(
          _requireList(
            _requiredField(payload, 'questions'),
            'questions',
          ).map(StudioDraftQuestion.fromResponse),
        ),
        presentation: SurfacePresentation.fromResponse(
          _requiredField(payload, 'presentation'),
          requiredFields: const {'status'},
        ),
      );
}

@immutable
class StudioDraftBankPayload {
  const StudioDraftBankPayload({
    this.presentation = SurfacePresentation.empty,
    this.review,
    this.reviewRefusals = const [],
    this.reviewNotices = const [],
    this.publicationRefusalDetails = const [],
    this.lessonOptions = const [],
    required this.assessmentId,
    required this.version,
    required this.questions,
    required this.publicationRefusals,
    required this.text,
  });

  final String assessmentId;
  final StudioVersionRef version;
  final List<StudioDraftQuestion> questions;
  final List<StudioLessonOption> lessonOptions;
  final List<String> publicationRefusals;
  final SurfaceTextBundle text;
  final SurfacePresentation presentation;
  final AssessmentReviewState? review;
  final List<SurfaceRefusal> reviewRefusals;
  final List<AssessmentReviewNotice> reviewNotices;
  final List<SurfaceRefusal> publicationRefusalDetails;

  factory StudioDraftBankPayload.fromResponse(Object? payload) {
    return StudioDraftBankPayload(
      review: AssessmentReviewState.optional(_optionalField(payload, 'review')),
      reviewRefusals: _reviewRefusals(payload),
      reviewNotices: AssessmentReviewNotice.list(
        _optionalField(payload, 'review_notices'),
      ),
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
        requiredFields: const {'review_header'},
      ),
      publicationRefusalDetails: _publicationRefusalDetails(payload),
      lessonOptions: List<StudioLessonOption>.unmodifiable(
        _requireList(
          _optionalField(payload, 'lesson_options') ?? const [],
          'lesson_options',
        ).map(StudioLessonOption.fromResponse),
      ),
      assessmentId: _requireString(
        _requiredField(payload, 'assessment_id'),
        'assessment_id',
      ),
      version: StudioVersionRef.fromResponse(
        _requiredField(payload, 'version'),
      ),
      questions: List<StudioDraftQuestion>.unmodifiable(
        _requireList(
          _requiredField(payload, 'questions'),
          'questions',
        ).map(StudioDraftQuestion.fromResponse),
      ),
      publicationRefusals: _requireStringList(
        _requiredField(payload, 'publication_refusals'),
        'publication_refusals',
      ),
      text: SurfaceTextBundle.parse(
        _optionalField(payload, 'text_bundles'),
        bundleIds: const <String>{StudioAssessmentTextIds.bundleId},
      ),
    );
  }
}

@immutable
class StudioNoTextLesson {
  const StudioNoTextLesson({
    required this.lessonId,
    required this.lessonTitle,
    required this.textLength,
  });

  final String lessonId;
  final String? lessonTitle;
  final int textLength;

  factory StudioNoTextLesson.fromResponse(Object? payload) {
    return StudioNoTextLesson(
      lessonId: _requireString(
        _requiredField(payload, 'lesson_id'),
        'lesson_id',
      ),
      lessonTitle: _optionalString(
        _requiredField(payload, 'lesson_title'),
        'lesson_title',
      ),
      textLength: _requireInt(
        _requiredField(payload, 'text_length'),
        'text_length',
      ),
    );
  }
}

@immutable
class StudioGenerationRunReceipt {
  const StudioGenerationRunReceipt({
    required this.runId,
    required this.status,
    this.reused = false,
    this.presentation = SurfacePresentation.empty,
  });

  final String runId;
  final StudioGenerationRunStatus status;

  final bool reused;
  final SurfacePresentation presentation;

  factory StudioGenerationRunReceipt.fromResponse(Object? payload) {
    return StudioGenerationRunReceipt(
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
        requiredFields: const {'status'},
      ),
      runId: _requireString(_requiredField(payload, 'run_id'), 'run_id'),
      status: StudioGenerationRunStatus.parse(
        _requiredField(payload, 'status'),
        'status',
      ),
      reused:
          _optionalBool(_optionalField(payload, 'reused'), 'reused') ?? false,
    );
  }
}

@immutable
class StudioGenerationRun {
  const StudioGenerationRun({
    this.presentation = SurfacePresentation.empty,
    this.courseTitle,
    this.unapprovedDraftCount,
    this.progress,
    this.written = const [],
    this.releaseReason,
    required this.id,
    required this.courseId,
    required this.requestedBy,
    required this.model,
    required this.registerRow,
    required this.status,
    required this.inputLessonCount,
    required this.outputQuestionCount,
    required this.requestedAt,
    required this.startedAt,
    required this.completedAt,
    required this.noTextLessons,
    required this.textLessonCount,
  });

  final String id;
  final String courseId;
  final String requestedBy;
  final String model;
  final int registerRow;
  final StudioGenerationRunStatus status;
  final int inputLessonCount;
  final int outputQuestionCount;
  final SurfacePresentation presentation;
  final DateTime requestedAt;
  final DateTime? startedAt;
  final DateTime? completedAt;
  final List<StudioNoTextLesson> noTextLessons;
  final int textLessonCount;
  final String? courseTitle;
  final int? unapprovedDraftCount;
  final StudioGenerationProgress? progress;
  final List<StudioGenerationWritten> written;
  final String? releaseReason;

  bool get wasReleasedStale => releaseReason == 'released_stale';

  bool get hasNoTextLessons => noTextLessons.isNotEmpty;

  factory StudioGenerationRun.fromResponse(Object? payload) {
    return StudioGenerationRun(
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
        requiredFields: const {'status'},
      ),
      courseTitle: _optionalString(
        _optionalField(payload, 'course_title'),
        'course_title',
      ),
      unapprovedDraftCount: _optionalInt(
        _optionalField(payload, 'unapproved_draft_count'),
        'unapproved_draft_count',
      ),
      progress: StudioGenerationProgress.fromOptionalResponse(
        _optionalField(payload, 'progress'),
      ),
      written: StudioGenerationWritten.listFromOptionalResponse(
        _optionalField(payload, 'written'),
      ),
      releaseReason: _optionalString(
        _optionalField(payload, 'release_reason'),
        'release_reason',
      ),
      id: _requireString(_requiredField(payload, 'id'), 'id'),
      courseId: _requireString(
        _requiredField(payload, 'course_id'),
        'course_id',
      ),
      requestedBy: _requireString(
        _requiredField(payload, 'requested_by'),
        'requested_by',
      ),
      model: _requireString(_requiredField(payload, 'model'), 'model'),
      registerRow: _requireInt(
        _requiredField(payload, 'register_row'),
        'register_row',
      ),
      status: StudioGenerationRunStatus.parse(
        _requiredField(payload, 'status'),
        'status',
      ),
      inputLessonCount: _requireInt(
        _requiredField(payload, 'input_lesson_count'),
        'input_lesson_count',
      ),
      outputQuestionCount: _requireInt(
        _requiredField(payload, 'output_question_count'),
        'output_question_count',
      ),
      requestedAt: _requireDateTime(
        _requiredField(payload, 'requested_at'),
        'requested_at',
      ),
      startedAt: _optionalDateTime(
        _requiredField(payload, 'started_at'),
        'started_at',
      ),
      completedAt: _optionalDateTime(
        _requiredField(payload, 'completed_at'),
        'completed_at',
      ),
      noTextLessons: List<StudioNoTextLesson>.unmodifiable(
        _requireList(
          _requiredField(payload, 'no_text_lessons'),
          'no_text_lessons',
        ).map(StudioNoTextLesson.fromResponse),
      ),
      textLessonCount: _requireInt(
        _requiredField(payload, 'text_lesson_count'),
        'text_lesson_count',
      ),
    );
  }

  static StudioGenerationRun? fromOptionalResponse(Object? payload) {
    if (payload == null) {
      return null;
    }
    return StudioGenerationRun.fromResponse(payload);
  }
}

@immutable
class StudioGenerationState {
  const StudioGenerationState({
    this.presentation = SurfacePresentation.empty,
    this.targets = const [],
    required this.canGenerate,
    required this.needed,
    required this.familyShare,
    required this.activeRun,
    required this.latestRun,
  });

  final bool canGenerate;
  final StudioGenerationNeed needed;
  final List<StudioGenerationTarget> targets;
  final StudioFamilyShare? familyShare;
  final StudioGenerationRun? activeRun;
  final StudioGenerationRun? latestRun;
  final SurfacePresentation presentation;

  String? get blocked => presentation.optional('blocked');

  factory StudioGenerationState.fromResponse(Object? payload) {
    return StudioGenerationState(
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
        requiredFields: const {'cta'},
      ),
      targets: List<StudioGenerationTarget>.unmodifiable(
        _requireList(
          _requiredField(payload, 'targets'),
          'targets',
        ).map(StudioGenerationTarget.fromResponse),
      ),
      canGenerate: _requireBool(
        _requiredField(payload, 'can_generate'),
        'can_generate',
      ),
      needed: StudioGenerationNeed.fromResponse(
        _requiredField(payload, 'needed'),
      ),
      familyShare: StudioFamilyShare.fromOptionalResponse(
        _requiredField(payload, 'family_share'),
      ),
      activeRun: StudioGenerationRun.fromOptionalResponse(
        _requiredField(payload, 'active_run'),
      ),
      latestRun: StudioGenerationRun.fromOptionalResponse(
        _requiredField(payload, 'latest_run'),
      ),
    );
  }

  static StudioGenerationState? fromOptionalResponse(Object? payload) {
    if (payload == null) {
      return null;
    }
    return StudioGenerationState.fromResponse(payload);
  }
}

@immutable
class StudioAssessmentStepReceipt {
  const StudioAssessmentStepReceipt({
    this.presentation = SurfacePresentation.empty,
    required this.assessment,
    required this.created,
    required this.runId,
    required this.status,
    required this.reused,
    required this.run,
  });

  final StudioAssessment assessment;
  final bool created;
  final String runId;
  final StudioGenerationRunStatus status;
  final bool reused;
  final StudioGenerationRun run;
  final SurfacePresentation presentation;

  factory StudioAssessmentStepReceipt.fromResponse(Object? payload) {
    return StudioAssessmentStepReceipt(
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
        requiredFields: const {'status'},
      ),
      assessment: StudioAssessment.fromResponse(
        _requiredField(payload, 'assessment'),
      ),
      created: _requireBool(_requiredField(payload, 'created'), 'created'),
      runId: _requireString(_requiredField(payload, 'run_id'), 'run_id'),
      status: StudioGenerationRunStatus.parse(
        _requiredField(payload, 'status'),
        'status',
      ),
      reused: _requireBool(_requiredField(payload, 'reused'), 'reused'),
      run: StudioGenerationRun.fromResponse(_requiredField(payload, 'run')),
    );
  }
}

@immutable
class StudioAssessmentStepRequest {
  const StudioAssessmentStepRequest({this.assessmentId});

  final String? assessmentId;

  Map<String, Object?> toJson() => <String, Object?>{
    if (assessmentId != null) 'assessment_id': assessmentId,
  };
}

@immutable
class StudioAssessmentPutResult {
  const StudioAssessmentPutResult({
    this.presentation = SurfacePresentation.empty,
    required this.assessment,
    required this.created,
  });

  final StudioAssessment assessment;
  final bool created;
  final SurfacePresentation presentation;

  factory StudioAssessmentPutResult.fromResponse(Object? payload) {
    return StudioAssessmentPutResult(
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
        requiredFields: const {'status'},
      ),
      assessment: StudioAssessment.fromResponse(
        _requiredField(payload, 'assessment'),
      ),
      created: _requireBool(_requiredField(payload, 'created'), 'created'),
    );
  }
}

@immutable
class StudioAssessmentPutRequest {
  const StudioAssessmentPutRequest({
    required this.scope,
    required this.title,
    required this.servedQuestionCount,
    this.courseFamilyId,
    this.courseId,
    this.lessonId,
    this.status,
  });

  final AssessmentScope scope;
  final String? courseFamilyId;
  final String? courseId;
  final String? lessonId;
  final String title;
  final int servedQuestionCount;
  final StudioAssessmentStatus? status;

  Map<String, Object?> toJson() => <String, Object?>{
    'scope': scope.wire,
    if (courseFamilyId != null) 'course_family_id': courseFamilyId,
    if (courseId != null) 'course_id': courseId,
    if (lessonId != null) 'lesson_id': lessonId,
    'title': title,
    'served_question_count': servedQuestionCount,
    if (status != null) 'status': status!.wire,
  };
}

@immutable
class StudioDraftQuestionInput {
  const StudioDraftQuestionInput({
    required this.position,
    required this.kind,
    required this.prompt,
    required this.options,
    required this.explanation,
    required this.sourceBlockRef,
    required this.correct,
    this.id,
    this.creationId,
    this.source,
  });

  final String? id;

  final String? creationId;
  final int position;
  final AssessmentQuestionKind kind;
  final String prompt;
  final List<Object> options;
  final String explanation;
  final Map<String, Object?> sourceBlockRef;
  final List<int> correct;
  final Map<String, Object?>? source;

  Map<String, Object?> toJson() => <String, Object?>{
    if (id != null) 'id': id,
    if (creationId != null) 'creation_id': creationId,
    'position': position,
    'kind': kind.wire,
    'prompt': prompt,
    'options': List<Object>.unmodifiable(options),
    'explanation': explanation,
    'source_block_ref': Map<String, Object?>.unmodifiable(sourceBlockRef),
    'correct': List<int>.unmodifiable(correct),
    if (source != null) 'source': Map<String, Object?>.unmodifiable(source!),
  };
}

@immutable
class StudioQuestionEditRequest {
  const StudioQuestionEditRequest({
    required this.kind,
    required this.prompt,
    required this.options,
    required this.explanation,
    required this.sourceBlockRef,
    required this.correct,
    this.position,
    this.source,
    this.expectedRevision,
  });

  final int? position;
  final AssessmentQuestionKind kind;
  final String prompt;
  final List<Object> options;
  final String explanation;
  final Map<String, Object?> sourceBlockRef;
  final List<int> correct;
  final Map<String, Object?>? source;
  final String? expectedRevision;

  Map<String, Object?> toJson() => <String, Object?>{
    if (expectedRevision != null) 'expected_revision': expectedRevision,
    if (position != null) 'position': position,
    'kind': kind.wire,
    'prompt': prompt,
    'options': List<Object>.unmodifiable(options),
    'explanation': explanation,
    'source_block_ref': Map<String, Object?>.unmodifiable(sourceBlockRef),
    'correct': List<int>.unmodifiable(correct),
    if (source != null) 'source': Map<String, Object?>.unmodifiable(source!),
  };
}

@immutable
class StudioCredentialDefinition {
  const StudioCredentialDefinition({
    this.presentation = SurfacePresentation.empty,
    this.signatureLocked = false,
    required this.courseFamilyId,
    required this.title,
    required this.titleStatus,
    required this.titleApprovedBy,
    required this.titleApprovedAt,
    required this.examinerUserId,
    required this.examinerSignatureName,
    required this.familyAssessmentId,
    required this.qualityAssuranceConfirmedBy,
    required this.qualityAssuranceConfirmedAt,
    required this.active,
    required this.createdAt,
    required this.updatedAt,
  });

  final String courseFamilyId;
  final String title;
  final StudioCredentialTitleStatus titleStatus;
  final String? titleApprovedBy;
  final DateTime? titleApprovedAt;
  final String examinerUserId;
  final String examinerSignatureName;
  final String? familyAssessmentId;
  final String? qualityAssuranceConfirmedBy;
  final DateTime? qualityAssuranceConfirmedAt;
  final bool active;
  final DateTime createdAt;
  final DateTime updatedAt;
  final SurfacePresentation presentation;

  final bool signatureLocked;

  bool get isTitleApproved =>
      titleStatus == StudioCredentialTitleStatus.approved;

  bool get isQualityAssuranceConfirmed => qualityAssuranceConfirmedAt != null;

  factory StudioCredentialDefinition.fromResponse(Object? payload) {
    return StudioCredentialDefinition(
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
        requiredFields: const {'title'},
      ),
      signatureLocked:
          _optionalBool(
            _optionalField(payload, 'signature_locked'),
            'signature_locked',
          ) ??
          false,
      courseFamilyId: _requireString(
        _requiredField(payload, 'course_family_id'),
        'course_family_id',
      ),
      title: _requireString(_requiredField(payload, 'title'), 'title'),
      titleStatus: StudioCredentialTitleStatus.parse(
        _requiredField(payload, 'title_status'),
        'title_status',
      ),
      titleApprovedBy: _optionalString(
        _requiredField(payload, 'title_approved_by'),
        'title_approved_by',
      ),
      titleApprovedAt: _optionalDateTime(
        _requiredField(payload, 'title_approved_at'),
        'title_approved_at',
      ),
      examinerUserId: _requireString(
        _requiredField(payload, 'examiner_user_id'),
        'examiner_user_id',
      ),
      examinerSignatureName: _requireString(
        _requiredField(payload, 'examiner_signature_name'),
        'examiner_signature_name',
      ),
      familyAssessmentId: _optionalString(
        _requiredField(payload, 'family_assessment_id'),
        'family_assessment_id',
      ),
      qualityAssuranceConfirmedBy: _optionalString(
        _requiredField(payload, 'quality_assurance_confirmed_by'),
        'quality_assurance_confirmed_by',
      ),
      qualityAssuranceConfirmedAt: _optionalDateTime(
        _requiredField(payload, 'quality_assurance_confirmed_at'),
        'quality_assurance_confirmed_at',
      ),
      active: _requireBool(_requiredField(payload, 'active'), 'active'),
      createdAt: _requireDateTime(
        _requiredField(payload, 'created_at'),
        'created_at',
      ),
      updatedAt: _requireDateTime(
        _requiredField(payload, 'updated_at'),
        'updated_at',
      ),
    );
  }
}

@immutable
class StudioCredentialDefinitionPayload {
  const StudioCredentialDefinitionPayload({
    this.presentation = SurfacePresentation.empty,
    required this.definition,
    required this.text,
  });

  final StudioCredentialDefinition definition;
  final SurfaceTextBundle text;
  final SurfacePresentation presentation;

  factory StudioCredentialDefinitionPayload.fromResponse(Object? payload) {
    return StudioCredentialDefinitionPayload(
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
        requiredFields: const {'status'},
      ),
      definition: StudioCredentialDefinition.fromResponse(
        _requiredField(payload, 'definition'),
      ),
      text: SurfaceTextBundle.parse(
        _optionalField(payload, 'text_bundles'),
        bundleIds: const <String>{StudioAssessmentTextIds.bundleId},
      ),
    );
  }
}

@immutable
class StudioCredentialDefinitionPutRequest {
  const StudioCredentialDefinitionPutRequest({
    required this.title,
    this.examinerSignatureName,
    required this.qualityAssuranceConfirmed,
  });

  final String title;
  final String? examinerSignatureName;
  final bool qualityAssuranceConfirmed;

  Map<String, Object?> toJson() => <String, Object?>{
    'title': title,
    'quality_assurance_confirmed': qualityAssuranceConfirmed,
  };
}

@immutable
class StudioCredentialResults {
  const StudioCredentialResults({
    required this.courseFamilyId,
    required this.passedSubtests,
    required this.issuedCredentials,
    required this.holderNames,
    required this.text,
  });

  final String courseFamilyId;
  final int passedSubtests;
  final int issuedCredentials;
  final List<String> holderNames;
  final SurfaceTextBundle text;

  factory StudioCredentialResults.fromResponse(Object? payload) {
    rejectForbiddenAssessmentFields(payload, const <String>{
      'answers',
      'attempts',
      'correct',
    }, 'credential results');
    return StudioCredentialResults(
      courseFamilyId: _requireString(
        _requiredField(payload, 'course_family_id'),
        'course_family_id',
      ),
      passedSubtests: _requireInt(
        _requiredField(payload, 'passed_subtests'),
        'passed_subtests',
      ),
      issuedCredentials: _requireInt(
        _requiredField(payload, 'issued_credentials'),
        'issued_credentials',
      ),
      holderNames: List<String>.unmodifiable(
        _requireList(
          _requiredField(payload, 'holder_names'),
          'holder_names',
        ).map((item) => _requireText(item, 'holder_names')),
      ),
      text: SurfaceTextBundle.parse(
        _optionalField(payload, 'text_bundles'),
        bundleIds: const <String>{StudioAssessmentTextIds.bundleId},
      ),
    );
  }
}

List<SurfaceRefusal> _reviewRefusals(Object? payload) {
  final readiness = _optionalField(payload, 'review_readiness');
  if (readiness == null) return const [];
  final raw = _optionalField(readiness, 'refusals');
  if (raw is! List) throw StateError('Invalid review readiness');
  return List.unmodifiable(raw.map(SurfaceRefusal.fromResponse));
}

typedef StudioDiplomaEntry = ({
  String courseId,
  String title,
  List<String> detail,
  bool familyEditor,
});

class StudioDiplomaOverview {
  const StudioDiplomaOverview({
    required this.familyId,
    required this.title,
    required this.emptyText,
    required this.entries,
  });

  final String familyId;
  final String title;
  final String emptyText;
  final List<StudioDiplomaEntry> entries;

  factory StudioDiplomaOverview.fromResponse(
    Object? payload,
  ) => StudioDiplomaOverview(
    familyId: _requireString(_requiredField(payload, 'family_id'), 'family_id'),
    title: _requireString(_requiredField(payload, 'title'), 'title'),
    emptyText: _requireString(
      _requiredField(payload, 'empty_text'),
      'empty_text',
    ),
    entries: [
      for (final row in _requireList(
        _requiredField(payload, 'entries'),
        'entries',
      ))
        (
          courseId: _requireString(
            _requiredField(row, 'course_id'),
            'course_id',
          ),
          title: _requireString(_requiredField(row, 'title'), 'title'),
          detail: _requireStringList(_requiredField(row, 'detail'), 'detail'),
          familyEditor: _optionalField(row, 'family_editor') == true,
        ),
    ],
  );
}
