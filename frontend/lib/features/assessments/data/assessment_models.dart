import 'package:flutter/foundation.dart';

import 'package:aveli/data/models/text_bundle.dart';
import 'package:aveli/features/assessments/data/assessment_presentation.dart';


const Set<String> assessmentForbiddenFields = <String>{
  'correct',
  'answer_keys',
  'keys',
};

const Set<String> diplomaResultForbiddenFields = <String>{
  'wrong_positions',
  'explanation',
  'correct_count',
};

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

bool _requireBool(Object? value, String fieldName) {
  switch (value) {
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

Map<String, Object?> _requireMap(Object? value, String fieldName) {
  switch (value) {
    case final Map<String, Object?> data:
      return data;
    case final Map data:
      return Map<String, Object?>.from(data);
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

void rejectForbiddenAssessmentFields(
  Object? payload,
  Set<String> forbidden,
  String context,
) {
  if (payload case final Map data) {
    for (final key in forbidden) {
      if (data.containsKey(key)) {
        throw StateError('Forbidden field "$key" in $context');
      }
    }
  }
}

abstract final class AssessmentLearnerTextIds {
  static const String bundleId = 'assessment.learner.v1';

  static const String subtestRowTitle = 'assessment.learner.subtest.row.title';
  static const String subtestRowLocked =
      'assessment.learner.subtest.row.locked';
  static const String subtestRowReady = 'assessment.learner.subtest.row.ready';
  static const String subtestRowPassed =
      'assessment.learner.subtest.row.passed';
  static const String subtestRowRetired =
      'assessment.learner.subtest.row.retired';
  static const String subtestIntroTitle =
      'assessment.learner.subtest.intro.title';
  static const String subtestIntroBody =
      'assessment.learner.subtest.intro.body';
  static const String subtestIntroCta = 'assessment.learner.subtest.intro.cta';
  static const String subtestResultPassedTitle =
      'assessment.learner.subtest.result.passed.title';
  static const String subtestResultPassedBody =
      'assessment.learner.subtest.result.passed.body';
  static const String subtestResultFailedTitle =
      'assessment.learner.subtest.result.failed.title';
  static const String subtestResultFailedBody =
      'assessment.learner.subtest.result.failed.body';
  static const String subtestResultWrongItem =
      'assessment.learner.subtest.result.wrong_item';
  static const String subtestResultRetry =
      'assessment.learner.subtest.result.retry';
  static const String gateRowTitle = 'assessment.learner.gate.row.title';
  static const String gateRowLocked = 'assessment.learner.gate.row.locked';
  static const String gateRowReady = 'assessment.learner.gate.row.ready';
  static const String gateRowPassed = 'assessment.learner.gate.row.passed';
  static const String gateChecklistTitle =
      'assessment.learner.gate.checklist.title';
  static const String gateChecklistCourseDone =
      'assessment.learner.gate.checklist.course_done';
  static const String gateChecklistCta =
      'assessment.learner.gate.checklist.cta';
  static const String gateItemNotCompleted =
      'assessment.learner.gate.item.not_completed';
  static const String gateItemLocked = 'assessment.learner.gate.item.locked';
  static const String gateItemCannotComplete =
      'assessment.learner.gate.item.cannot_complete';
  static const String gateItemMustRepublish =
      'assessment.learner.gate.item.must_republish';
  static const String gateItemOpen = 'assessment.learner.gate.item.open';
  static const String gateItemDo = 'assessment.learner.gate.item.do';
  static const String gateMissingLessons =
      'assessment.learner.gate.saknas.lessons';
  static const String gateMissingSubtests =
      'assessment.learner.gate.saknas.subtests';
  static const String gateMissingLessonsAndSubtests =
      'assessment.learner.gate.saknas.lessons_and_subtests';
  static const String diplomaIntroTitle =
      'assessment.learner.diploma.intro.title';
  static const String diplomaIntroBody =
      'assessment.learner.diploma.intro.body';
  static const String diplomaIntroExaminer =
      'assessment.learner.diploma.intro.examiner';
  static const String diplomaIntroCta = 'assessment.learner.diploma.intro.cta';
  static const String diplomaConductTitle =
      'assessment.learner.diploma.conduct.title';
  static const String diplomaConductAccept =
      'assessment.learner.diploma.conduct.accept';
  static const String diplomaCooldown = 'assessment.learner.diploma.cooldown';
  static const String diplomaResultFailedTitle =
      'assessment.learner.diploma.result.failed.title';
  static const String diplomaResultFailedBody =
      'assessment.learner.diploma.result.failed.body';
  static const String questionProgress = 'assessment.learner.question.progress';
  static const String questionNext = 'assessment.learner.question.next';
  static const String resultBack = 'assessment.learner.result.back';
  static const String refusedGateClosed =
      'assessment.learner.refused.gate_closed';
  static const String refusedCooldownActive =
      'assessment.learner.refused.cooldown_active';
  static const String refusedConductNotAccepted =
      'assessment.learner.refused.conduct_not_accepted';
  static const String refusedVersionRetired =
      'assessment.learner.refused.version_retired';

  static const String subtestRowTitleCourse =
      'assessment.learner.subtest.row.title.course';
  static const String subtestRowLockedCourse =
      'assessment.learner.subtest.row.locked.course';
  static const String subtestIntroTitleCourse =
      'assessment.learner.subtest.intro.title.course';
  static const String subtestPurpose = 'assessment.learner.subtest.purpose';
  static const String gatePointerRow = 'assessment.learner.gate.pointer.row';
  static const String gatePointerStepEnd =
      'assessment.learner.gate.pointer.step_end';
  static const String gatePointerLastStepEnd =
      'assessment.learner.gate.pointer.last_step_end';
}

const String credentialBundleId = 'credential.v1';

abstract final class CredentialConductTextIds {
  static const String bundleId = 'credential.conduct.v1';

  static const String title = 'credential.conduct.title';
  static const String body = 'credential.conduct.body';
}

@immutable
class SurfaceTextBundle {
  const SurfaceTextBundle._(this._texts, [this.identities = const {}]);

  static const SurfaceTextBundle empty = SurfaceTextBundle._(
    <String, TextNode>{},
  );

  final Map<String, TextNode> _texts;
  final Map<String, SurfaceTextBundleIdentity> identities;

  bool get isEmpty => _texts.isEmpty;

  bool has(String textId) => _texts.containsKey(textId);

  String? textOrNull(String textId) => _texts[textId]?.value;

  String text(String textId) {
    final node = _texts[textId];
    if (node == null) {
      throw StateError('Text bundle has no value for $textId');
    }
    return node.value;
  }

  static SurfaceTextBundle parseRequired(
    Object? raw, {
    required Set<String> bundleIds,
  }) {
    final result = parse(raw, bundleIds: bundleIds);
    if (result.isEmpty) {
      throw StateError('Missing assessment text bundle');
    }
    return result;
  }

  static SurfaceTextBundle parse(
    Object? raw, {
    required Set<String> bundleIds,
  }) {
    if (raw is! List) {
      return empty;
    }
    final resolved = <String, TextNode>{};
    final identities = <String, SurfaceTextBundleIdentity>{};
    for (final entry in raw) {
      if (entry is! Map) {
        continue;
      }
      if (!bundleIds.contains(entry['bundle_id'])) {
        continue;
      }
      final texts = entry['texts'];
      if (texts is! Map) {
        continue;
      }
      final bundleId = entry['bundle_id'];
      final locale = entry['locale'];
      final version = entry['version'];
      final hash = entry['hash'];
      if (bundleId is String &&
          locale is String &&
          version is String &&
          hash is String) {
        identities[bundleId] = SurfaceTextBundleIdentity(
          locale: locale,
          version: version,
          hash: hash,
        );
      }
      texts.forEach((key, value) {
        if (key is String && key.isNotEmpty) {
          resolved[key] = TextNode.fromResponse(value, key);
        }
      });
    }
    if (resolved.isEmpty) {
      return empty;
    }
    return SurfaceTextBundle._(
      Map<String, TextNode>.unmodifiable(resolved),
      Map<String, SurfaceTextBundleIdentity>.unmodifiable(identities),
    );
  }
}

@immutable
class SurfaceTextBundleIdentity {
  const SurfaceTextBundleIdentity({
    required this.locale,
    required this.version,
    required this.hash,
  });
  final String locale;
  final String version;
  final String hash;
}

enum AssessmentScope {
  lesson('lesson'),
  course('course'),
  family('family');

  const AssessmentScope(this.wire);

  final String wire;

  static AssessmentScope parse(Object? value, String fieldName) {
    final raw = _requireString(value, fieldName);
    for (final scope in values) {
      if (scope.wire == raw) {
        return scope;
      }
    }
    throw StateError('Unknown assessment scope for $fieldName: $raw');
  }
}

enum AssessmentGateState {
  locked('locked'),
  ready('ready'),
  passed('passed');

  const AssessmentGateState(this.wire);

  final String wire;

  static AssessmentGateState parse(Object? value, String fieldName) {
    final raw = _requireString(value, fieldName);
    for (final state in values) {
      if (state.wire == raw) {
        return state;
      }
    }
    throw StateError('Unknown gate state for $fieldName: $raw');
  }
}

enum AssessmentItemKind {
  lesson('lesson'),
  subtest('subtest'),
  diplomaTest('diploma_test');

  const AssessmentItemKind(this.wire);

  final String wire;

  static AssessmentItemKind parse(Object? value, String fieldName) {
    final raw = _requireString(value, fieldName);
    for (final kind in values) {
      if (kind.wire == raw) {
        return kind;
      }
    }
    throw StateError('Unknown checklist item kind for $fieldName: $raw');
  }
}

enum AssessmentItemState {
  notCompleted('not_completed'),
  locked('locked'),
  cannotComplete('cannot_complete'),
  mustRepublish('must_republish');

  const AssessmentItemState(this.wire);

  final String wire;

  static AssessmentItemState parse(Object? value, String fieldName) {
    final raw = _requireString(value, fieldName);
    for (final state in values) {
      if (state.wire == raw) {
        return state;
      }
    }
    throw StateError('Unknown checklist item state for $fieldName: $raw');
  }
}

enum AssessmentQuestionKind {
  single('single'),
  multi('multi'),
  boolean('boolean');

  const AssessmentQuestionKind(this.wire);

  final String wire;

  static AssessmentQuestionKind parse(Object? value, String fieldName) {
    final raw = _requireString(value, fieldName);
    for (final kind in values) {
      if (kind.wire == raw) {
        return kind;
      }
    }
    throw StateError('Unknown question kind for $fieldName: $raw');
  }
}

@immutable
class AssessmentSummary {
  const AssessmentSummary({
    required this.id,
    required this.scope,
    required this.title,
    required this.courseId,
    required this.lessonId,
    required this.servedQuestionCount,
  });

  final String id;
  final AssessmentScope scope;
  final String? title;
  final String? courseId;
  final String? lessonId;
  final int servedQuestionCount;

  factory AssessmentSummary.fromResponse(Object? payload) {
    rejectForbiddenAssessmentFields(
      payload,
      assessmentForbiddenFields,
      'assessment',
    );
    return AssessmentSummary(
      id: _requireString(_requiredField(payload, 'id'), 'id'),
      scope: AssessmentScope.parse(_requiredField(payload, 'scope'), 'scope'),
      title: _optionalString(_requiredField(payload, 'title'), 'title'),
      courseId: _optionalString(
        _requiredField(payload, 'course_id'),
        'course_id',
      ),
      lessonId: _optionalString(
        _requiredField(payload, 'lesson_id'),
        'lesson_id',
      ),
      servedQuestionCount: _requireInt(
        _requiredField(payload, 'served_question_count'),
        'served_question_count',
      ),
    );
  }
}

@immutable
class AssessmentVersionRef {
  const AssessmentVersionRef({required this.id, required this.version});

  final String id;
  final int version;

  factory AssessmentVersionRef.fromResponse(Object? payload) {
    return AssessmentVersionRef(
      id: _requireString(_requiredField(payload, 'id'), 'id'),
      version: _requireInt(_requiredField(payload, 'version'), 'version'),
    );
  }

  static AssessmentVersionRef? fromOptionalResponse(Object? payload) {
    if (payload == null) {
      return null;
    }
    return AssessmentVersionRef.fromResponse(payload);
  }
}

@immutable
class AssessmentGateItem {
  const AssessmentGateItem({
    required this.kind,
    required this.id,
    required this.state,
    required this.title,
    this.presentation = SurfacePresentation.empty,
  });

  final AssessmentItemKind kind;
  final String id;
  final AssessmentItemState state;

  final String? title;
  final SurfacePresentation presentation;

  factory AssessmentGateItem.fromResponse(Object? payload) {
    return AssessmentGateItem(
      kind: AssessmentItemKind.parse(_requiredField(payload, 'kind'), 'kind'),
      id: _requireString(_requiredField(payload, 'id'), 'id'),
      state: AssessmentItemState.parse(
        _requiredField(payload, 'state'),
        'state',
      ),
      title: _optionalString(_optionalField(payload, 'title'), 'title'),
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
        requiredFields: const {'status'},
      ),
    );
  }

  static List<AssessmentGateItem> listFromResponse(
    Object? payload,
    String fieldName,
  ) {
    return List<AssessmentGateItem>.unmodifiable(
      _requireList(payload, fieldName).map(AssessmentGateItem.fromResponse),
    );
  }
}

@immutable
class CourseAssessmentRow {
  const CourseAssessmentRow({
    required this.assessment,
    required this.version,
    required this.state,
    required this.items,
    required this.passedAt,
    this.presentation = SurfacePresentation.empty,
    this.afterLessonPosition,
    this.stepNumber,
  });

  final AssessmentSummary assessment;
  final AssessmentVersionRef? version;
  final AssessmentGateState state;
  final List<AssessmentGateItem> items;
  final DateTime? passedAt;
  final SurfacePresentation presentation;
  final int? afterLessonPosition;

  final int? stepNumber;

  String? get purpose => presentation.optional('purpose');

  factory CourseAssessmentRow.fromResponse(Object? payload) {
    rejectForbiddenAssessmentFields(
      payload,
      assessmentForbiddenFields,
      'course assessment row',
    );
    return CourseAssessmentRow(
      assessment: AssessmentSummary.fromResponse(
        _requiredField(payload, 'assessment'),
      ),
      version: AssessmentVersionRef.fromOptionalResponse(
        _requiredField(payload, 'version'),
      ),
      state: AssessmentGateState.parse(
        _requiredField(payload, 'state'),
        'state',
      ),
      items: AssessmentGateItem.listFromResponse(
        _requiredField(payload, 'items'),
        'items',
      ),
      passedAt: _optionalDateTime(
        _requiredField(payload, 'passed_at'),
        'passed_at',
      ),
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
        requiredFields: const {'title', 'status', 'intro_title', 'intro_body'},
      ),
      afterLessonPosition: _requireInt(
        _requiredField(payload, 'after_lesson_position'),
        'after_lesson_position',
      ),
      stepNumber: switch (_optionalField(payload, 'step_number')) {
        null => null,
        final Object value => _requireInt(value, 'step_number'),
      },
    );
  }
}

enum DiplomaStepEndTargetKind {
  subtest('subtest'),
  diploma('diploma'),
  none('none');

  const DiplomaStepEndTargetKind(this.wire);

  final String wire;

  static DiplomaStepEndTargetKind parse(Object? value, String fieldName) {
    final raw = _requireString(value, fieldName);
    for (final kind in values) {
      if (kind.wire == raw) {
        return kind;
      }
    }
    throw StateError('Unknown step-end target kind for $fieldName: $raw');
  }
}

@immutable
class DiplomaStepEndTarget {
  const DiplomaStepEndTarget({required this.kind, required this.assessmentId});

  final DiplomaStepEndTargetKind kind;
  final String? assessmentId;

  factory DiplomaStepEndTarget.fromResponse(Object? payload) {
    return DiplomaStepEndTarget(
      kind: DiplomaStepEndTargetKind.parse(
        _requiredField(payload, 'kind'),
        'kind',
      ),
      assessmentId: _optionalString(
        _requiredField(payload, 'assessment_id'),
        'assessment_id',
      ),
    );
  }
}

@immutable
class DiplomaPointer {
  const DiplomaPointer({
    this.presentation = SurfacePresentation.empty,
    required this.exists,
    required this.published,
    required this.lastStepIndex,
    required this.lastCourseId,
    required this.lastCourseTitle,
    required this.thisStepIndex,
    required this.subtestsRemainingInCourse,
    required this.stepEndTarget,
  });

  final bool exists;
  final bool published;
  final int? lastStepIndex;
  final String? lastCourseId;
  final String? lastCourseTitle;
  final int? thisStepIndex;
  final int subtestsRemainingInCourse;
  final DiplomaStepEndTarget stepEndTarget;
  final SurfacePresentation presentation;

  String? get row => presentation.optional('row');

  String? get stepEnd => presentation.optional('step_end');

  factory DiplomaPointer.fromResponse(Object? payload) {
    return DiplomaPointer(
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
      ),
      exists: _requireBool(_requiredField(payload, 'exists'), 'exists'),
      published: _requireBool(
        _requiredField(payload, 'published'),
        'published',
      ),
      lastStepIndex: switch (_requiredField(payload, 'last_step_index')) {
        null => null,
        final Object value => _requireInt(value, 'last_step_index'),
      },
      lastCourseId: _optionalString(
        _requiredField(payload, 'last_course_id'),
        'last_course_id',
      ),
      lastCourseTitle: _optionalString(
        _requiredField(payload, 'last_course_title'),
        'last_course_title',
      ),
      thisStepIndex: switch (_requiredField(payload, 'this_step_index')) {
        null => null,
        final Object value => _requireInt(value, 'this_step_index'),
      },
      subtestsRemainingInCourse: _requireInt(
        _requiredField(payload, 'subtests_remaining_in_course'),
        'subtests_remaining_in_course',
      ),
      stepEndTarget: DiplomaStepEndTarget.fromResponse(
        _requiredField(payload, 'step_end_target'),
      ),
    );
  }

  static DiplomaPointer? fromOptionalResponse(Object? payload) {
    if (payload == null) {
      return null;
    }
    return DiplomaPointer.fromResponse(payload);
  }
}

@immutable
class CourseAssessmentsPayload {
  const CourseAssessmentsPayload({
    required this.courseId,
    required this.courseFamilyId,
    required this.isFamilyLastCourse,
    required this.assessments,
    required this.text,
    this.diplomaPointer,
  });

  final String courseId;

  final String? courseFamilyId;

  final bool isFamilyLastCourse;

  final List<CourseAssessmentRow> assessments;
  final SurfaceTextBundle text;

  final DiplomaPointer? diplomaPointer;

  factory CourseAssessmentsPayload.fromResponse(Object? payload) {
    rejectForbiddenAssessmentFields(
      payload,
      assessmentForbiddenFields,
      'course assessments',
    );
    return CourseAssessmentsPayload(
      diplomaPointer: DiplomaPointer.fromOptionalResponse(
        _optionalField(payload, 'diploma_pointer'),
      ),
      courseId: _requireString(
        _requiredField(payload, 'course_id'),
        'course_id',
      ),
      courseFamilyId: _optionalString(
        _requiredField(payload, 'course_family_id'),
        'course_family_id',
      ),
      isFamilyLastCourse: _requireBool(
        _requiredField(payload, 'is_family_last_course'),
        'is_family_last_course',
      ),
      assessments: List<CourseAssessmentRow>.unmodifiable(
        _requireList(
          _requiredField(payload, 'assessments'),
          'assessments',
        ).map(CourseAssessmentRow.fromResponse),
      ),
      text: SurfaceTextBundle.parseRequired(
        _optionalField(payload, 'text_bundles'),
        bundleIds: const <String>{AssessmentLearnerTextIds.bundleId},
      ),
    );
  }
}

@immutable
class DiplomaChecklistEntry {
  const DiplomaChecklistEntry({
    required this.courseId,
    required this.title,
    required this.items,
  });

  final String? courseId;
  final String? title;
  final List<AssessmentGateItem> items;

  bool get isDone => items.isEmpty;

  factory DiplomaChecklistEntry.fromResponse(Object? payload) {
    return DiplomaChecklistEntry(
      courseId: _optionalString(
        _requiredField(payload, 'course_id'),
        'course_id',
      ),
      title: _optionalString(_optionalField(payload, 'title'), 'title'),
      items: AssessmentGateItem.listFromResponse(
        _requiredField(payload, 'items'),
        'items',
      ),
    );
  }
}

@immutable
class CredentialSummary {
  const CredentialSummary({
    required this.credentialId,
    required this.credentialNumber,
    required this.title,
    required this.examinerSignatureName,
    required this.issuedAt,
    required this.issuedByAuthority,
    required this.status,
    required this.assessmentVersion,
    this.presentation = SurfacePresentation.empty,
    this.profileActionAvailable = false,
  });

  final String credentialId;
  final String credentialNumber;
  final String title;
  final String examinerSignatureName;
  final DateTime issuedAt;
  final String issuedByAuthority;
  final String status;
  final int? assessmentVersion;
  final SurfacePresentation presentation;
  final bool profileActionAvailable;

  factory CredentialSummary.fromResponse(Object? payload) {
    rejectForbiddenAssessmentFields(payload, const <String>{
      'enrollment_source_provenance',
      'user_id',
    }, 'credential summary');
    final status = _requireString(_requiredField(payload, 'status'), 'status');
    if (!const {'active', 'revoked'}.contains(status)) {
      throw StateError('Unknown credential status');
    }
    return CredentialSummary(
      credentialId: _requireString(
        _requiredField(payload, 'credential_id'),
        'credential_id',
      ),
      credentialNumber: _requireString(
        _requiredField(payload, 'credential_number'),
        'credential_number',
      ),
      title: _requireString(_requiredField(payload, 'title'), 'title'),
      examinerSignatureName: _requireString(
        _requiredField(payload, 'examiner_signature_name'),
        'examiner_signature_name',
      ),
      issuedAt: _requireDateTime(
        _requiredField(payload, 'issued_at'),
        'issued_at',
      ),
      issuedByAuthority: _requireString(
        _requiredField(payload, 'issued_by_authority'),
        'issued_by_authority',
      ),
      status: status,
      assessmentVersion: _optionalInt(
        _optionalField(payload, 'assessment_version'),
        'assessment_version',
      ),
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
        requiredFields: status == 'revoked'
            ? const {'title', 'body', 'record'}
            : const {
                'title',
                'number',
                'issued_by',
                'examiner',
                'profile_hint',
              },
      ),
      profileActionAvailable: _requireBool(
        _requiredField(payload, 'profile_action_available'),
        'profile_action_available',
      ),
    );
  }

  static CredentialSummary? fromOptionalResponse(Object? payload) {
    if (payload == null) {
      return null;
    }
    return CredentialSummary.fromResponse(payload);
  }
}

@immutable
class DiplomaGatePayload {
  const DiplomaGatePayload({
    required this.courseFamilyId,
    required this.assessment,
    required this.version,
    required this.state,
    required this.credentialTitle,
    required this.checklist,
    required this.drawSize,
    required this.cooldownHours,
    required this.examinerSignatureName,
    required this.conductTextVersion,
    required this.credential,
    required this.passedAt,
    required this.text,
    this.presentation = SurfacePresentation.empty,
    this.learnerState = AssessmentGateState.locked,
    this.issuanceReadiness,
    this.nextAttemptAt,
    this.attemptState,
    this.diplomaProgress,
    this.diplomaActions = const [],
  });

  final String courseFamilyId;
  final AssessmentSummary assessment;
  final AssessmentVersionRef? version;
  final AssessmentGateState state;

  final String? credentialTitle;

  final List<DiplomaChecklistEntry> checklist;
  final int? drawSize;
  final int? cooldownHours;
  final String? examinerSignatureName;
  final int? conductTextVersion;
  final CredentialSummary? credential;
  final DateTime? passedAt;
  final SurfaceTextBundle text;
  final SurfacePresentation presentation;
  final AssessmentGateState learnerState;
  final AssessmentIssuanceReadiness? issuanceReadiness;
  final DateTime? nextAttemptAt;
  final FamilyAttemptOverview? attemptState;
  final DiplomaProgress? diplomaProgress;
  final List<DiplomaAction> diplomaActions;
  bool get pendingPractice => diplomaProgress?.pendingPractice == true;
  String get displayTitle =>
      presentation.text(pendingPractice ? 'intro_title' : 'title');

  factory DiplomaGatePayload.fromResponse(Object? payload) {
    rejectForbiddenAssessmentFields(
      payload,
      assessmentForbiddenFields,
      'diploma gate',
    );
    final state = AssessmentGateState.parse(
      _requiredField(payload, 'state'),
      'state',
    );
    final checklist = switch (state) {
      AssessmentGateState.locked => List<DiplomaChecklistEntry>.unmodifiable(
        _requireList(
          _requiredField(payload, 'checklist'),
          'checklist',
        ).map(DiplomaChecklistEntry.fromResponse),
      ),
      _ => const <DiplomaChecklistEntry>[],
    };
    final ready = state == AssessmentGateState.ready;
    final passed = state == AssessmentGateState.passed;
    final progressRaw = _optionalField(payload, 'diploma_progress');
    final progress = progressRaw == null
        ? null
        : DiplomaProgress.fromResponse(progressRaw);
    final pending = progress?.pendingPractice == true;
    if (pending && (!passed || _requiredField(payload, 'credential') != null)) {
      throw StateError('Pending gate contradicts its credential or pass');
    }
    final actions =
        (_optionalField(payload, 'diploma_actions') as List? ?? const [])
            .map(DiplomaAction.fromResponse)
            .toList(growable: false);
    final familyId = _requireString(
      _requiredField(payload, 'course_family_id'),
      'course_family_id',
    );
    if (pending &&
        (actions.length != 1 ||
            actions.single.kind != 'view_requirements' ||
            actions.single.target['course_family_id'] != familyId ||
            actions.single.target['qualification_round_ref'] !=
                progress!.qualificationRoundRef ||
            actions.single.target['requirements_version_ref'] !=
                progress.requirementsVersionRef)) {
      throw StateError('Pending gate changed requirements identity');
    }
    return DiplomaGatePayload(
      diplomaProgress: progress,
      diplomaActions: List.unmodifiable(actions),
      attemptState: _optionalField(payload, 'attempt_state') == null
          ? null
          : FamilyAttemptOverview.fromResponse({
              ..._requireMap(
                _requiredField(payload, 'attempt_state'),
                'attempt_state',
              ),
              'text_bundles': _requiredField(payload, 'text_bundles'),
            }),
      courseFamilyId: _requireString(
        _requiredField(payload, 'course_family_id'),
        'course_family_id',
      ),
      assessment: AssessmentSummary.fromResponse(
        _requiredField(payload, 'assessment'),
      ),
      version: AssessmentVersionRef.fromOptionalResponse(
        _requiredField(payload, 'version'),
      ),
      state: state,
      learnerState: AssessmentGateState.parse(
        _requiredField(payload, 'learner_state'),
        'learner_state',
      ),
      issuanceReadiness: AssessmentIssuanceReadiness.fromResponse(
        _requiredField(payload, 'issuance_readiness'),
      ),
      nextAttemptAt: _optionalDateTime(
        _optionalField(payload, 'next_attempt_at'),
        'next_attempt_at',
      ),
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
        requiredFields: pending
            ? const {'status', 'intro_title', 'intro_body'}
            : const {'title', 'status', 'intro_title', 'intro_body'},
      ),
      credentialTitle: _optionalString(
        _requiredField(payload, 'credential_title'),
        'credential_title',
      ),
      checklist: checklist,
      drawSize: ready
          ? _requireInt(_requiredField(payload, 'draw_size'), 'draw_size')
          : null,
      cooldownHours: ready
          ? _requireInt(
              _requiredField(payload, 'cooldown_hours'),
              'cooldown_hours',
            )
          : null,
      examinerSignatureName: ready
          ? _optionalString(
              _requiredField(payload, 'examiner_signature_name'),
              'examiner_signature_name',
            )
          : null,
      conductTextVersion: ready
          ? _requireInt(
              _requiredField(payload, 'conduct_text_version'),
              'conduct_text_version',
            )
          : null,
      credential: passed
          ? CredentialSummary.fromOptionalResponse(
              _requiredField(payload, 'credential'),
            )
          : null,
      passedAt: passed
          ? _optionalDateTime(_requiredField(payload, 'passed_at'), 'passed_at')
          : null,
      text: SurfaceTextBundle.parseRequired(
        _optionalField(payload, 'text_bundles'),
        bundleIds: const <String>{
          AssessmentLearnerTextIds.bundleId,
          CredentialConductTextIds.bundleId,
          credentialBundleId,
        },
      ),
    );
  }
}

@immutable
class ServedQuestion {
  const ServedQuestion({
    required this.n,
    required this.id,
    required this.kind,
    required this.prompt,
    required this.options,
    required this.authority,
    this.presentation = SurfacePresentation.empty,
  });

  final int n;
  final String id;
  final AssessmentQuestionKind kind;
  final String prompt;
  final List<String> options;
  final String authority;
  final SurfacePresentation presentation;

  factory ServedQuestion.fromResponse(Object? payload) {
    rejectForbiddenAssessmentFields(payload, <String>{
      ...assessmentForbiddenFields,
      'explanation',
    }, 'served question');
    return ServedQuestion(
      n: _requireInt(_requiredField(payload, 'n'), 'n'),
      id: _requireString(_requiredField(payload, 'id'), 'id'),
      kind: AssessmentQuestionKind.parse(
        _requiredField(payload, 'kind'),
        'kind',
      ),
      prompt: _requireString(_requiredField(payload, 'prompt'), 'prompt'),
      options: _requireStringList(
        _requiredField(payload, 'options'),
        'options',
      ),
      authority: _requireString(
        _requiredField(payload, 'authority'),
        'authority',
      ),
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
        requiredFields: const {'help'},
      ),
    );
  }
}

@immutable
class AssessmentAttempt {
  const AssessmentAttempt({
    required this.id,
    required this.assessmentId,
    required this.versionId,
    required this.scope,
    required this.startedAt,
    required this.questionCount,
    required this.conductAcceptedAt,
  });

  final String id;
  final String assessmentId;
  final String versionId;
  final AssessmentScope scope;
  final DateTime startedAt;
  final int questionCount;
  final DateTime? conductAcceptedAt;

  factory AssessmentAttempt.fromResponse(Object? payload) {
    rejectForbiddenAssessmentFields(
      payload,
      assessmentForbiddenFields,
      'attempt',
    );
    return AssessmentAttempt(
      id: _requireString(_requiredField(payload, 'id'), 'id'),
      assessmentId: _requireString(
        _requiredField(payload, 'assessment_id'),
        'assessment_id',
      ),
      versionId: _requireString(
        _requiredField(payload, 'version_id'),
        'version_id',
      ),
      scope: AssessmentScope.parse(_requiredField(payload, 'scope'), 'scope'),
      startedAt: _requireDateTime(
        _requiredField(payload, 'started_at'),
        'started_at',
      ),
      questionCount: _requireInt(
        _requiredField(payload, 'question_count'),
        'question_count',
      ),
      conductAcceptedAt: _optionalDateTime(
        _requiredField(payload, 'conduct_accepted_at'),
        'conduct_accepted_at',
      ),
    );
  }
}

@immutable
class AssessmentAttemptStart {
  const AssessmentAttemptStart({
    required this.attempt,
    required this.questions,
    this.text = SurfaceTextBundle.empty,
    this.courseTarget,
  });

  final AssessmentAttempt attempt;
  final List<ServedQuestion> questions;
  final SurfaceTextBundle text;
  final AssessmentCourseTarget? courseTarget;

  factory AssessmentAttemptStart.fromResponse(Object? payload) {
    rejectForbiddenAssessmentFields(
      payload,
      assessmentForbiddenFields,
      'attempt start',
    );
    final questions = List<ServedQuestion>.unmodifiable(
      _requireList(
        _requiredField(payload, 'questions'),
        'questions',
      ).map(ServedQuestion.fromResponse),
    );
    final attempt = AssessmentAttempt.fromResponse(
      _requiredField(payload, 'attempt'),
    );
    if (questions.length != attempt.questionCount) {
      throw StateError(
        'Attempt start served ${questions.length} questions for a count of '
        '${attempt.questionCount}',
      );
    }
    return AssessmentAttemptStart(
      attempt: attempt,
      questions: questions,
      courseTarget: AssessmentCourseTarget.fromOptionalResponse(
        _optionalField(payload, 'course_target'),
      ),
      text: SurfaceTextBundle.parseRequired(
        _requiredField(payload, 'text_bundles'),
        bundleIds: const {AssessmentLearnerTextIds.bundleId},
      ),
    );
  }
}

@immutable
class AssessmentAttemptStartRequest {
  const AssessmentAttemptStartRequest({this.conductTextVersion});

  final int? conductTextVersion;

  Map<String, Object?> toJson() => <String, Object?>{
    if (conductTextVersion != null) 'conduct_text_version': conductTextVersion,
  };
}

@immutable
class AssessmentAttemptSubmitRequest {
  const AssessmentAttemptSubmitRequest({required this.answers});

  final Map<String, List<int>> answers;

  Map<String, Object?> toJson() => <String, Object?>{
    'answers': <String, Object?>{
      for (final entry in answers.entries)
        entry.key: List<int>.unmodifiable(entry.value),
    },
  };
}

@immutable
class SubtestWrongPosition {
  const SubtestWrongPosition({
    required this.position,
    required this.questionId,
    required this.lessonId,
    required this.sourceBlockRef,
    required this.explanation,
    this.presentation = SurfacePresentation.empty,
  });

  final int position;
  final String questionId;
  final String? lessonId;
  final Map<String, Object?> sourceBlockRef;
  final String? explanation;
  final SurfacePresentation presentation;

  factory SubtestWrongPosition.fromResponse(Object? payload) {
    rejectForbiddenAssessmentFields(
      payload,
      assessmentForbiddenFields,
      'wrong position',
    );
    return SubtestWrongPosition(
      position: _requireInt(_requiredField(payload, 'position'), 'position'),
      questionId: _requireString(
        _requiredField(payload, 'question_id'),
        'question_id',
      ),
      lessonId: _optionalString(
        _requiredField(payload, 'lesson_id'),
        'lesson_id',
      ),
      sourceBlockRef: Map<String, Object?>.unmodifiable(
        _requireMap(
          _requiredField(payload, 'source_block_ref'),
          'source_block_ref',
        ),
      ),
      explanation: _optionalString(
        _requiredField(payload, 'explanation'),
        'explanation',
      ),
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
        requiredFields: const {'label'},
      ),
    );
  }
}

@immutable
sealed class AssessmentResult {
  const AssessmentResult({
    required this.attemptId,
    required this.submittedAt,
    required this.passed,
    required this.text,
    this.presentation = SurfacePresentation.empty,
    this.courseTarget,
  });

  final String attemptId;
  final DateTime submittedAt;
  final bool passed;
  final SurfaceTextBundle text;
  final SurfacePresentation presentation;
  final AssessmentCourseTarget? courseTarget;

  factory AssessmentResult.fromResponse(Object? payload) {
    rejectForbiddenAssessmentFields(
      payload,
      assessmentForbiddenFields,
      'assessment result',
    );
    final scope = _requireString(_requiredField(payload, 'scope'), 'scope');
    switch (scope) {
      case 'subtest':
        return SubtestResult.fromResponse(payload);
      case 'family':
        return DiplomaResult.fromResponse(payload);
      default:
        throw StateError('Unknown result scope: $scope');
    }
  }
}

@immutable
class SubtestResult extends AssessmentResult {
  const SubtestResult({
    required super.attemptId,
    required super.submittedAt,
    required super.passed,
    required super.text,
    super.presentation,
    super.courseTarget,
    required this.correctCount,
    required this.questionCount,
    required this.wrongPositions,
  });

  final int correctCount;
  final int questionCount;
  final List<SubtestWrongPosition> wrongPositions;

  factory SubtestResult.fromResponse(Object? payload) {
    rejectForbiddenAssessmentFields(
      payload,
      assessmentForbiddenFields,
      'subtest result',
    );
    return SubtestResult(
      courseTarget: AssessmentCourseTarget.fromOptionalResponse(
        _optionalField(payload, 'course_target'),
      ),
      attemptId: _requireString(
        _requiredField(payload, 'attempt_id'),
        'attempt_id',
      ),
      submittedAt: _requireDateTime(
        _requiredField(payload, 'submitted_at'),
        'submitted_at',
      ),
      passed: _requireBool(_requiredField(payload, 'passed'), 'passed'),
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
        requiredFields: const {'title'},
      ),
      correctCount: _requireInt(
        _requiredField(payload, 'correct_count'),
        'correct_count',
      ),
      questionCount: _requireInt(
        _requiredField(payload, 'question_count'),
        'question_count',
      ),
      wrongPositions: List<SubtestWrongPosition>.unmodifiable(
        _requireList(
          _requiredField(payload, 'wrong_positions'),
          'wrong_positions',
        ).map(SubtestWrongPosition.fromResponse),
      ),
      text: SurfaceTextBundle.parseRequired(
        _optionalField(payload, 'text_bundles'),
        bundleIds: const <String>{AssessmentLearnerTextIds.bundleId},
      ),
    );
  }
}

@immutable
class DiplomaProgress {
  const DiplomaProgress({
    required this.state,
    required this.qualificationRoundRef,
    required this.requirementsVersionRef,
  });

  final String state;
  final String? qualificationRoundRef;
  final String? requirementsVersionRef;

  bool get pendingPractice => state == 'pending_practice';

  factory DiplomaProgress.fromResponse(Object? payload) {
    final state = _requireString(_requiredField(payload, 'state'), 'state');
    if (state != 'pending_practice' && state != 'issued') {
      throw StateError('Unknown diploma progress state');
    }
    final round = _optionalField(payload, 'qualification_round_ref');
    final version = _optionalField(payload, 'requirements_version_ref');
    if (state == 'pending_practice' && (round == null || version == null)) {
      throw StateError('Pending diploma progress lacks its exact pin');
    }
    return DiplomaProgress(
      state: state,
      qualificationRoundRef: round == null
          ? null
          : _requireString(round, 'qualification_round_ref'),
      requirementsVersionRef: version == null
          ? null
          : _requireString(version, 'requirements_version_ref'),
    );
  }
}

@immutable
class DiplomaAction {
  const DiplomaAction({
    required this.kind,
    required this.label,
    this.target = const {},
  });

  final String kind;
  final String label;
  final Map<String, String> target;

  factory DiplomaAction.fromResponse(Object? payload) {
    final presentation = SurfacePresentation.fromResponse(
      _requiredField(payload, 'presentation'),
      requiredFields: const {'label'},
    );
    final kind = _requireString(_requiredField(payload, 'kind'), 'kind');
    final rawTarget = _optionalField(payload, 'target');
    final target = rawTarget == null
        ? <String, String>{}
        : _requireMap(
            rawTarget,
            'diploma action target',
          ).map((key, value) => MapEntry(key, _requireString(value, key)));
    if (kind == 'view_requirements' &&
        (target.length != 3 ||
            !target.keys.toSet().containsAll(const {
              'course_family_id',
              'qualification_round_ref',
              'requirements_version_ref',
            }))) {
      throw StateError('Requirements action lacks its exact target');
    }
    return DiplomaAction(
      kind: kind,
      label: presentation.text('label'),
      target: Map.unmodifiable(target),
    );
  }
}

@immutable
class EvidenceRecovery {
  const EvidenceRecovery({
    required this.state,
    required this.recoveryRef,
    required this.body,
    required this.action,
    required this.targetAttemptId,
  });

  final String state;
  final String? recoveryRef;
  final String body;
  final DiplomaAction action;

  final String targetAttemptId;

  bool get recorded => state == 'recorded';

  static const _actions = {
    'required': 'request_recovery',
    'recorded': 'view_recovery',
  };

  factory EvidenceRecovery.fromResponse(Object? payload) {
    final state = _requireString(_requiredField(payload, 'state'), 'state');
    final expectedKind = _actions[state];
    if (expectedKind == null) {
      throw FormatException('EvidenceRecovery.state: $state');
    }
    final ref = (payload as Map)['recovery_ref'];
    if (ref != null && (ref is! String || ref.isEmpty)) {
      throw const FormatException('EvidenceRecovery.recovery_ref');
    }
    if ((state == 'recorded') != (ref != null)) {
      throw FormatException('EvidenceRecovery.$state with ref $ref');
    }
    final presentation = SurfacePresentation.fromResponse(
      _requiredField(payload, 'presentation'),
      requiredFields: const {'body'},
    );
    final actionPayload = _requiredField(payload, 'action');
    final action = DiplomaAction.fromResponse(actionPayload);
    if (action.kind != expectedKind) {
      throw FormatException('EvidenceRecovery.action: ${action.kind}');
    }
    final target = _requiredField(actionPayload, 'target');
    final targetAttemptId = _requireString(
      _requiredField(target, 'attempt_id'),
      'attempt_id',
    );
    if (state == 'recorded' && (target as Map)['recovery_ref'] != ref) {
      throw const FormatException('EvidenceRecovery.view target mismatch');
    }
    return EvidenceRecovery(
      state: state,
      recoveryRef: ref as String?,
      body: presentation.text('body'),
      action: action,
      targetAttemptId: targetAttemptId,
    );
  }
}

@immutable
class DiplomaResult extends AssessmentResult {
  const DiplomaResult({
    required super.attemptId,
    required super.submittedAt,
    required super.passed,
    required super.text,
    super.presentation,
    super.courseTarget,
    required this.percentCorrect,
    required this.nextAttemptAt,
    required this.credential,
    this.diplomaProgress,
    this.diplomaActions = const [],
  });

  final int percentCorrect;
  final DateTime? nextAttemptAt;
  final CredentialSummary? credential;
  final DiplomaProgress? diplomaProgress;
  final List<DiplomaAction> diplomaActions;

  bool get pendingPractice =>
      passed && credential == null && diplomaProgress?.pendingPractice == true;

  factory DiplomaResult.fromResponse(Object? payload) {
    rejectForbiddenAssessmentFields(payload, <String>{
      ...assessmentForbiddenFields,
      ...diplomaResultForbiddenFields,
    }, 'diploma result');
    final passed = _requireBool(_requiredField(payload, 'passed'), 'passed');
    final credential = passed
        ? CredentialSummary.fromOptionalResponse(
            _requiredField(payload, 'credential'),
          )
        : null;
    final rawProgress = _optionalField(payload, 'diploma_progress');
    final progress = rawProgress == null
        ? null
        : DiplomaProgress.fromResponse(rawProgress);
    if (!passed && progress != null) {
      throw StateError('Failed result cannot carry diploma progress');
    }
    final pending = passed && progress?.pendingPractice == true;
    if (pending && credential != null) {
      throw StateError('Pending diploma progress with a credential');
    }
    if (passed &&
        !pending &&
        (credential == null ||
            credential.assessmentVersion == null ||
            credential.assessmentVersion! < 1 ||
            credential.issuedByAuthority != 'aveli')) {
      throw StateError('Passed diploma lacks complete original credential');
    }
    final rawActions = _optionalField(payload, 'diploma_actions');
    final actions = rawActions == null
        ? const <DiplomaAction>[]
        : List<DiplomaAction>.unmodifiable(
            _requireList(
              rawActions,
              'diploma_actions',
            ).map(DiplomaAction.fromResponse),
          );
    if (pending &&
        (actions.length != 1 ||
            actions.single.kind != 'view_requirements' ||
            actions.single.target['qualification_round_ref'] !=
                progress!.qualificationRoundRef ||
            actions.single.target['requirements_version_ref'] !=
                progress.requirementsVersionRef)) {
      throw StateError('Pending result and requirements target disagree');
    }
    return DiplomaResult(
      courseTarget: AssessmentCourseTarget.fromOptionalResponse(
        _optionalField(payload, 'course_target'),
      ),
      attemptId: _requireString(
        _requiredField(payload, 'attempt_id'),
        'attempt_id',
      ),
      submittedAt: _requireDateTime(
        _requiredField(payload, 'submitted_at'),
        'submitted_at',
      ),
      passed: passed,
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
        requiredFields: passed && !pending
            ? const {'title'}
            : const {'title', 'body'},
      ),
      percentCorrect: _requireInt(
        _requiredField(payload, 'percent_correct'),
        'percent_correct',
      ),
      nextAttemptAt: passed
          ? null
          : _requireDateTime(
              _requiredField(payload, 'next_attempt_at'),
              'next_attempt_at',
            ),
      credential: credential,
      diplomaProgress: progress,
      diplomaActions: actions,
      text: SurfaceTextBundle.parseRequired(
        _optionalField(payload, 'text_bundles'),
        bundleIds: const <String>{
          AssessmentLearnerTextIds.bundleId,
          credentialBundleId,
        },
      ),
    );
  }
}

@immutable
class AssessmentIssuanceReadiness {
  const AssessmentIssuanceReadiness({
    required this.isReady,
    required this.refusals,
    required this.presentation,
  });

  final bool isReady;
  final List<SurfaceRefusal> refusals;
  final SurfacePresentation presentation;

  factory AssessmentIssuanceReadiness.fromResponse(Object? payload) {
    final state = _requireString(
      _requiredField(payload, 'state'),
      'readiness state',
    );
    if (state != 'ready' && state != 'blocked') {
      throw StateError('Unknown issuance readiness state');
    }
    return AssessmentIssuanceReadiness(
      isReady: state == 'ready',
      refusals: List<SurfaceRefusal>.unmodifiable(
        _requireList(
          _requiredField(payload, 'refusals'),
          'refusals',
        ).map(SurfaceRefusal.fromResponse),
      ),
      presentation: state == 'blocked'
          ? SurfacePresentation.fromResponse(
              _requiredField(payload, 'presentation'),
              requiredFields: const {'title', 'body'},
            )
          : SurfacePresentation.empty,
    );
  }
}

@immutable
class AssessmentCourseTarget {
  const AssessmentCourseTarget({required this.courseId});

  final String courseId;

  static AssessmentCourseTarget? fromOptionalResponse(Object? payload) {
    if (payload == null) return null;
    final data = _requireMap(payload, 'course_target');
    if (data.length != 1 || !data.containsKey('course_id')) {
      throw StateError('Invalid course target');
    }
    final id = _requireString(data['course_id'], 'course_target.course_id');
    if (id.trim() != id || id.trim().isEmpty) {
      throw StateError('Invalid course target identity');
    }
    return AssessmentCourseTarget(courseId: id);
  }
}

@immutable
class AssessmentContext {
  const AssessmentContext({
    required this.assessmentId,
    required this.scope,
    required this.courseId,
    required this.courseFamilyId,
    required this.lessonId,
    required this.subtest,
    required this.diploma,
    required this.presentation,
    required this.text,
    this.courseTarget,
  });

  final String assessmentId;
  final AssessmentScope scope;
  final String? courseId;
  final String courseFamilyId;
  final String? lessonId;
  final CourseAssessmentRow? subtest;
  final DiplomaGatePayload? diploma;
  final SurfacePresentation presentation;
  final SurfaceTextBundle text;
  final AssessmentCourseTarget? courseTarget;

  AssessmentGateState get state => diploma?.state ?? subtest!.state;
  bool get isDiploma => scope == AssessmentScope.family;

  factory AssessmentContext.fromResponse(Object? payload) {
    rejectForbiddenAssessmentFields(
      payload,
      assessmentForbiddenFields,
      'assessment context',
    );
    final scope = AssessmentScope.parse(
      _requiredField(payload, 'scope'),
      'scope',
    );
    final id = _requireString(
      _requiredField(payload, 'assessment_id'),
      'assessment_id',
    );
    final rawGate = _requireMap(_requiredField(payload, 'gate'), 'gate');
    final bundles = _requiredField(payload, 'text_bundles');
    final diploma = scope == AssessmentScope.family
        ? DiplomaGatePayload.fromResponse({...rawGate, 'text_bundles': bundles})
        : null;
    final subtest = scope == AssessmentScope.family
        ? null
        : CourseAssessmentRow.fromResponse(rawGate);
    final assessment = diploma?.assessment ?? subtest!.assessment;
    if (assessment.id != id || assessment.scope != scope) {
      throw StateError('Assessment context identity does not match its gate');
    }
    return AssessmentContext(
      courseTarget: AssessmentCourseTarget.fromOptionalResponse(
        _optionalField(payload, 'course_target'),
      ),
      assessmentId: id,
      scope: scope,
      courseId: _optionalString(
        _requiredField(payload, 'course_id'),
        'course_id',
      ),
      courseFamilyId: _requireString(
        _requiredField(payload, 'course_family_id'),
        'course_family_id',
      ),
      lessonId: _optionalString(
        _requiredField(payload, 'lesson_id'),
        'lesson_id',
      ),
      subtest: subtest,
      diploma: diploma,
      presentation: SurfacePresentation.fromResponse(
        _requiredField(payload, 'presentation'),
        requiredFields: const {'title', 'status', 'intro_title', 'intro_body'},
      ),
      text: SurfaceTextBundle.parseRequired(
        bundles,
        bundleIds: const {
          AssessmentLearnerTextIds.bundleId,
          CredentialConductTextIds.bundleId,
          credentialBundleId,
        },
      ),
    );
  }
}

enum FamilyAttemptState {
  open,
  submitted,
  aborted,
  closedLegacy,
  closedRetired;

  static FamilyAttemptState parse(Object? value) => switch (value) {
    'open' => open,
    'submitted' => submitted,
    'aborted' => aborted,
    'closed_legacy' => closedLegacy,
    'closed_retired' => closedRetired,
    _ => throw StateError('Unknown family attempt state'),
  };
}

bool assessmentIdentityMatches(String? left, String? right) {
  if (left == null || right == null) return false;
  String key(String value) {
    var candidate = value.trim().toLowerCase();
    if (candidate.startsWith('urn:uuid:')) candidate = candidate.substring(9);
    if (candidate.startsWith('{') && candidate.endsWith('}')) {
      candidate = candidate.substring(1, candidate.length - 1);
    }
    candidate = candidate.replaceAll('-', '');
    return RegExp(r'^[0-9a-f]{32}$').hasMatch(candidate) ? candidate : value;
  }

  return key(left) == key(right);
}

enum FamilyAttemptAction {
  resume,
  start,
  wait,
  back;

  static FamilyAttemptAction parse(Object? value) => switch (value) {
    'resume' => resume,
    'start' => start,
    'wait' => wait,
    'back' => back,
    _ => throw StateError('Unknown family attempt action'),
  };
}

@immutable
class FamilyAttemptActionTarget {
  const FamilyAttemptActionTarget({
    this.attemptId,
    this.assessmentId,
    this.courseFamilyId,
  });
  final String? attemptId;
  final String? assessmentId;
  final String? courseFamilyId;

  static FamilyAttemptActionTarget? parse(
    Object? raw,
    FamilyAttemptAction action,
  ) {
    if (action == FamilyAttemptAction.wait ||
        action == FamilyAttemptAction.back) {
      if (raw != null) {
        throw StateError('Unexpected target for non-mutation action');
      }
      return null;
    }
    final data = _requireMap(raw, 'action_target');
    if (action == FamilyAttemptAction.resume) {
      return FamilyAttemptActionTarget(
        attemptId: _requireString(data['attempt_id'], 'resume target'),
      );
    }
    return FamilyAttemptActionTarget(
      assessmentId: _requireString(data['assessment_id'], 'start placement'),
      courseFamilyId: _requireString(data['course_family_id'], 'start family'),
    );
  }
}

@immutable
class FamilyRetainedAttempt {
  const FamilyRetainedAttempt({
    required this.id,
    required this.version,
    required this.startedAt,
    required this.state,
    required this.href,
    required this.label,
  });
  final String id;
  final int version;
  final DateTime startedAt;
  final FamilyAttemptState state;
  final String href;
  final String label;

  factory FamilyRetainedAttempt.fromResponse(Object? raw) {
    final id = _requireString(_requiredField(raw, 'id'), 'retained id');
    final version = _requireInt(
      _requiredField(raw, 'version'),
      'retained version',
    );
    final href = _requireString(_requiredField(raw, 'href'), 'retained href');
    if (version < 1 || href != '/assessments/attempts/$id') {
      throw StateError('Invalid retained identity');
    }
    return FamilyRetainedAttempt(
      id: id,
      version: version,
      startedAt: _requireDateTime(
        _requiredField(raw, 'started_at'),
        'retained start',
      ),
      state: FamilyAttemptState.parse(_requiredField(raw, 'state')),
      href: href,
      label: _requireString(_requiredField(raw, 'label'), 'retained label'),
    );
  }
}

@immutable
class FamilyAttemptClosure {
  const FamilyAttemptClosure({
    required this.reason,
    required this.closedAt,
    this.retainedAttemptId,
    this.retainedAttempt,
  });
  final String reason;
  final DateTime closedAt;
  final String? retainedAttemptId;
  final FamilyRetainedAttempt? retainedAttempt;

  factory FamilyAttemptClosure.fromResponse(
    Object? raw,
    FamilyAttemptState state,
  ) {
    final expected = switch (state) {
      FamilyAttemptState.aborted => 'voluntary_cancel',
      FamilyAttemptState.closedLegacy => 'legacy_parallel',
      FamilyAttemptState.closedRetired => 'version_retired',
      _ => throw StateError('Closure on non-closed attempt'),
    };
    final reason = _requireString(
      _requiredField(raw, 'reason'),
      'closure reason',
    );
    if (reason != expected) {
      throw StateError('Closure differs from attempt state');
    }
    final retainedId = _optionalString(
      _optionalField(raw, 'retained_attempt_id'),
      'retained id',
    );
    final retainedRaw = _optionalField(raw, 'retained_attempt');
    final retained = retainedRaw == null
        ? null
        : FamilyRetainedAttempt.fromResponse(retainedRaw);
    if (retained != null && retained.id != retainedId) {
      throw StateError('Retained attempt differs from closure');
    }
    return FamilyAttemptClosure(
      reason: reason,
      closedAt: _requireDateTime(_requiredField(raw, 'closed_at'), 'closed at'),
      retainedAttemptId: retainedId,
      retainedAttempt: retained,
    );
  }
}

@immutable
class FamilyAttemptCommandReceipt {
  const FamilyAttemptCommandReceipt({
    required this.id,
    required this.action,
    required this.resolution,
    required this.originalHttpStatus,
    required this.replayed,
  });
  final String id;
  final String action;
  final String resolution;
  final int originalHttpStatus;
  final bool replayed;

  factory FamilyAttemptCommandReceipt.fromResponse(Object? raw) {
    final action = _requireString(
      _requiredField(raw, 'action'),
      'command action',
    );
    final resolution = _requireString(
      _requiredField(raw, 'resolution'),
      'command resolution',
    );
    final status = _requireInt(
      _requiredField(raw, 'original_http_status'),
      'command status',
    );
    final allowed = action == 'start'
        ? const {'started', 'resumed'}
        : action == 'cancel'
        ? const {'cancelled', 'already_terminal'}
        : const <String>{};
    if (!allowed.contains(resolution) ||
        status != (resolution == 'started' ? 201 : 200)) {
      throw StateError('Invalid family command receipt');
    }
    return FamilyAttemptCommandReceipt(
      id: _requireString(_requiredField(raw, 'id'), 'command id'),
      action: action,
      resolution: resolution,
      originalHttpStatus: status,
      replayed: _requireBool(
        _requiredField(raw, 'replayed'),
        'command replayed',
      ),
    );
  }
}

@immutable
class FamilyAttemptStartCommand {
  const FamilyAttemptStartCommand({
    required this.commandId,
    required this.assessmentId,
    required this.conductTextVersion,
    this.revokedCredentialId,
  });
  final String commandId;
  final String assessmentId;
  final int conductTextVersion;
  final String? revokedCredentialId;

  Map<String, Object?> toJson() => Map<String, Object?>.unmodifiable({
    'command_id': commandId,
    'conduct_text_version': conductTextVersion,
    if (revokedCredentialId != null)
      'restart_target': {'revoked_credential_id': revokedCredentialId},
  });
}

Set<String> _familyActionPresentationFields(FamilyAttemptAction action) =>
    switch (action) {
      FamilyAttemptAction.resume || FamilyAttemptAction.start => const {'cta'},
      FamilyAttemptAction.wait => const {'cooldown'},
      FamilyAttemptAction.back => const {},
    };

@immutable
class FamilyAttemptLifecycle {
  const FamilyAttemptLifecycle({
    required this.state,
    required this.attempt,
    required this.version,
    required this.courseFamilyId,
    required this.questions,
    required this.nextAction,
    required this.presentation,
    required this.text,
    this.result,
    this.closure,
    this.actionTarget,
    this.nextAttemptAt,
    this.courseTarget,
    this.command,
    this.displayNumber,
  });
  final FamilyAttemptState state;
  final AssessmentAttempt attempt;
  final int version;
  final String courseFamilyId;
  final List<ServedQuestion> questions;
  final DiplomaResult? result;
  final FamilyAttemptClosure? closure;
  final FamilyAttemptAction nextAction;
  final FamilyAttemptActionTarget? actionTarget;
  final DateTime? nextAttemptAt;
  final AssessmentCourseTarget? courseTarget;
  final SurfacePresentation presentation;
  final SurfaceTextBundle text;
  final FamilyAttemptCommandReceipt? command;
  final int? displayNumber;
  bool get isOpen => state == FamilyAttemptState.open;

  AssessmentAttemptStart get asStart {
    if (!isOpen) throw StateError('Only open attempts have a served draw');
    return AssessmentAttemptStart(
      attempt: attempt,
      questions: questions,
      text: text,
      courseTarget: courseTarget,
    );
  }

  factory FamilyAttemptLifecycle.fromResponse(Object? raw) {
    rejectForbiddenAssessmentFields(raw, {
      ...assessmentForbiddenFields,
      ...diplomaResultForbiddenFields,
      'answers',
      'source_block_ref',
      'request_hash',
    }, 'family lifecycle');
    final state = FamilyAttemptState.parse(_requiredField(raw, 'state'));
    final attemptRaw = _requiredField(raw, 'attempt');
    final attempt = AssessmentAttempt.fromResponse(attemptRaw);
    final version = _requireInt(
      _requiredField(attemptRaw, 'version'),
      'attempt version',
    );
    final family = _requireString(
      _requiredField(attemptRaw, 'course_family_id'),
      'attempt family',
    );
    if (attempt.scope != AssessmentScope.family ||
        version < 1 ||
        attempt.questionCount < 1 ||
        (state != FamilyAttemptState.submitted &&
            attempt.conductAcceptedAt == null)) {
      throw StateError('Invalid family attempt identity');
    }
    final action = FamilyAttemptAction.parse(
      _requiredField(raw, 'next_action'),
    );
    final target = FamilyAttemptActionTarget.parse(
      _optionalField(raw, 'action_target'),
      action,
    );
    if (target?.courseFamilyId != null && target!.courseFamilyId != family) {
      throw StateError('Action changes attempt family');
    }
    final nextAt = _optionalDateTime(
      _optionalField(raw, 'next_attempt_at'),
      'next attempt at',
    );
    if (action == FamilyAttemptAction.wait && nextAt == null) {
      throw StateError('Wait lacks deadline');
    }
    final questions = state == FamilyAttemptState.open
        ? List<ServedQuestion>.unmodifiable(
            _requireList(
              _requiredField(raw, 'questions'),
              'questions',
            ).map(ServedQuestion.fromResponse),
          )
        : const <ServedQuestion>[];
    if (state == FamilyAttemptState.open &&
        (action != FamilyAttemptAction.resume ||
            target?.attemptId != attempt.id ||
            questions.length != attempt.questionCount ||
            questions.map((q) => q.id).toSet().length != questions.length ||
            questions.any((q) => q.kind == AssessmentQuestionKind.boolean))) {
      throw StateError('Open family attempt differs from its original draw');
    }
    if (state != FamilyAttemptState.open &&
        _optionalField(raw, 'questions') != null) {
      throw StateError('Terminal family attempt exposes a draw');
    }
    final result = state == FamilyAttemptState.submitted
        ? DiplomaResult.fromResponse(raw)
        : null;
    if (result != null && result.attemptId != attempt.id) {
      throw StateError('Result attempt mismatch');
    }
    if (result != null &&
        result.diplomaActions.any(
          (action) =>
              action.target['course_family_id'] != null &&
              !assessmentIdentityMatches(
                action.target['course_family_id'],
                family,
              ),
        )) {
      throw StateError('Diploma action changes attempt family');
    }
    if (result?.credential != null &&
        result!.credential!.assessmentVersion != version) {
      throw StateError('Credential original version differs from attempt');
    }
    final closed =
        state != FamilyAttemptState.open &&
        state != FamilyAttemptState.submitted;
    final closure = closed
        ? FamilyAttemptClosure.fromResponse(
            _requiredField(raw, 'closure'),
            state,
          )
        : null;
    if (!closed && _optionalField(raw, 'closure') != null) {
      throw StateError('Unexpected attempt closure');
    }
    final commandRaw = _optionalField(raw, 'command');
    return FamilyAttemptLifecycle(
      state: state,
      attempt: attempt,
      version: version,
      courseFamilyId: family,
      questions: questions,
      result: result,
      closure: closure,
      displayNumber: _optionalInt(
        _optionalField(raw, 'display_number'),
        'display number',
      ),
      nextAction: action,
      actionTarget: target,
      nextAttemptAt: nextAt,
      command: commandRaw == null
          ? null
          : FamilyAttemptCommandReceipt.fromResponse(commandRaw),
      courseTarget: AssessmentCourseTarget.fromOptionalResponse(
        _optionalField(raw, 'course_target'),
      ),
      presentation: SurfacePresentation.fromResponse(
        _requiredField(raw, 'presentation'),
        requiredFields: {
          'identity',
          'title',
          ..._familyActionPresentationFields(action),
          if (state == FamilyAttemptState.open) ...{
            'body',
            'unsaved_answers',
            'leave_hint',
            'cancel_body',
          },
          if (closed) 'body',
        },
      ),
      text: SurfaceTextBundle.parseRequired(
        _requiredField(raw, 'text_bundles'),
        bundleIds: const {
          AssessmentLearnerTextIds.bundleId,
          credentialBundleId,
        },
      ),
    );
  }
}

@immutable
class FamilyAttemptOverview {
  const FamilyAttemptOverview({
    required this.courseFamilyId,
    required this.openAttempt,
    required this.closures,
    required this.nextAction,
    required this.presentation,
    required this.text,
    this.actionTarget,
    this.nextAttemptAt,
    this.courseTarget,
  });
  final String courseFamilyId;
  final FamilyAttemptLifecycle? openAttempt;
  final List<FamilyAttemptLifecycle> closures;
  final FamilyAttemptAction nextAction;
  final FamilyAttemptActionTarget? actionTarget;
  final DateTime? nextAttemptAt;
  final AssessmentCourseTarget? courseTarget;
  final SurfacePresentation presentation;
  final SurfaceTextBundle text;

  factory FamilyAttemptOverview.fromResponse(Object? raw) {
    rejectForbiddenAssessmentFields(raw, {
      ...assessmentForbiddenFields,
      ...diplomaResultForbiddenFields,
      'answers',
    }, 'family overview');
    final family = _requireString(
      _requiredField(raw, 'course_family_id'),
      'overview family',
    );
    final bundles = _requiredField(raw, 'text_bundles');
    FamilyAttemptLifecycle child(Object? value) =>
        FamilyAttemptLifecycle.fromResponse({
          ..._requireMap(value, 'overview attempt'),
          'text_bundles': bundles,
        });
    final openRaw = _requiredField(raw, 'open_attempt');
    final open = openRaw == null ? null : child(openRaw);
    if (open != null && (!open.isOpen || open.courseFamilyId != family)) {
      throw StateError('Overview open attempt mismatch');
    }
    final closures = List<FamilyAttemptLifecycle>.unmodifiable(
      _requireList(_requiredField(raw, 'closures'), 'closures').map(child),
    );
    if (closures.any((c) => c.courseFamilyId != family || c.closure == null)) {
      throw StateError('Invalid overview closure');
    }
    final action = FamilyAttemptAction.parse(
      _requiredField(raw, 'next_action'),
    );
    final target = FamilyAttemptActionTarget.parse(
      _optionalField(raw, 'action_target'),
      action,
    );
    if ((open != null &&
            (action != FamilyAttemptAction.resume ||
                target?.attemptId != open.attempt.id)) ||
        (open == null && action == FamilyAttemptAction.resume) ||
        (target?.courseFamilyId != null && target!.courseFamilyId != family)) {
      throw StateError('Overview action differs from confirmed state');
    }
    final nextAt = _optionalDateTime(
      _optionalField(raw, 'next_attempt_at'),
      'next attempt at',
    );
    if (action == FamilyAttemptAction.wait && nextAt == null) {
      throw StateError('Wait lacks deadline');
    }
    return FamilyAttemptOverview(
      courseFamilyId: family,
      openAttempt: open,
      closures: closures,
      nextAction: action,
      actionTarget: target,
      nextAttemptAt: nextAt,
      courseTarget: AssessmentCourseTarget.fromOptionalResponse(
        _optionalField(raw, 'course_target'),
      ),
      presentation: SurfacePresentation.fromResponse(
        _requiredField(raw, 'presentation'),
        requiredFields: {'title', ..._familyActionPresentationFields(action)},
      ),
      text: SurfaceTextBundle.parseRequired(
        bundles,
        bundleIds: const {
          AssessmentLearnerTextIds.bundleId,
          credentialBundleId,
        },
      ),
    );
  }
}
