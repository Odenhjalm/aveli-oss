import 'package:flutter/foundation.dart';

import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle, rejectForbiddenAssessmentFields;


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
    case final String text when text.trim().isNotEmpty:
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

const Set<String> credentialBadgeForbiddenFields = <String>{
  'enrollment_source_provenance',
  'user_id',
  'attempt_id',
  'assessment_attempt_id',
};

abstract final class CredentialTextIds {
  static const String bundleId = 'credential.v1';

  static const String badgesSectionTitle = 'credential.badges.section.title';
  static const String badgesToggle = 'credential.badges.toggle';
  static const String badgesOptinTitle = 'credential.badges.optin.title';
  static const String badgesOptinBody = 'credential.badges.optin.body';
  static const String badgesOptinAccept = 'credential.badges.optin.accept';
  static const String badgesOptinDecline = 'credential.badges.optin.decline';
  static const String badgesCourseBadge = 'credential.badges.course_badge';
  static const String badgesDiplomaBadge = 'credential.badges.diploma_badge';
  static const String issuedTitle = 'credential.issued.title';
  static const String issuedNumber = 'credential.issued.number';
  static const String issuedExaminer = 'credential.issued.examiner';
  static const String issuedIssuedBy = 'credential.issued.issued_by';
  static const String issuedCta = 'credential.issued.cta';
  static const String issuedProfileHint = 'credential.issued.profile_hint';
  static const String loading = 'credential.badges.loading';
  static const String loadFailed = 'credential.badges.load_failed';
  static const String retry = 'credential.badges.retry';
  static const String visibilitySaveFailed =
      'credential.badges.visibility.save_failed';
  static const String visibilityRefresh =
      'credential.badges.visibility.refresh';
  static const String visibilityConsentChanged =
      'credential.badges.visibility.consent_changed';
}

enum CredentialBadgeKind {
  course('course'),
  diploma('diploma');

  const CredentialBadgeKind(this.wire);

  final String wire;

  static CredentialBadgeKind parse(Object? value, String fieldName) {
    final raw = _requireString(value, fieldName);
    for (final kind in values) {
      if (kind.wire == raw) {
        return kind;
      }
    }
    throw StateError('Unknown badge kind for $fieldName: $raw');
  }
}

@immutable
class CredentialBadge {
  const CredentialBadge({
    required this.kind,
    required this.achievementId,
    required this.courseId,
    required this.courseFamilyId,
    required this.title,
    required this.date,
    required this.label,
    required this.credentialNumber,
    required this.assessmentVersion,
  });

  final CredentialBadgeKind kind;
  final String? achievementId;
  final String? courseId;
  final String courseFamilyId;
  final String title;
  final DateTime date;
  final String label;
  final String? credentialNumber;
  final int? assessmentVersion;

  String get stableKey => switch (kind) {
    CredentialBadgeKind.course => 'course:$achievementId',
    CredentialBadgeKind.diploma => 'diploma:$credentialNumber',
  };

  factory CredentialBadge.fromResponse(Object? payload) {
    rejectForbiddenAssessmentFields(
      payload,
      credentialBadgeForbiddenFields,
      'credential badge',
    );
    final kind = CredentialBadgeKind.parse(
      _requiredField(payload, 'kind'),
      'kind',
    );
    final diploma = kind == CredentialBadgeKind.diploma;
    final number = diploma
        ? _requireString(
            _requiredField(payload, 'credential_number'),
            'credential_number',
          )
        : null;
    final version = diploma
        ? _requireInt(
            _requiredField(payload, 'assessment_version'),
            'assessment_version',
          )
        : null;
    if (diploma && (!isCredentialNumber(number) || version! < 1)) {
      throw StateError('Diploma badge lacks its original number or version');
    }
    return CredentialBadge(
      kind: kind,
      achievementId: diploma
          ? null
          : _requireString(
              _requiredField(payload, 'achievement_id'),
              'achievement_id',
            ),
      courseId: diploma
          ? null
          : _requireString(_requiredField(payload, 'course_id'), 'course_id'),
      courseFamilyId: _requireString(
        _requiredField(payload, 'course_family_id'),
        'course_family_id',
      ),
      title: _requireString(_requiredField(payload, 'title'), 'title'),
      date: _requireDateTime(_requiredField(payload, 'date'), 'date'),
      label: _requireString(_requiredField(payload, 'label'), 'label'),
      credentialNumber: number,
      assessmentVersion: version,
    );
  }

  static List<CredentialBadge> listFromResponse(
    Object? payload,
    String fieldName,
  ) {
    if (payload is! List) {
      throw StateError('Invalid field type for $fieldName');
    }
    final badges = List<CredentialBadge>.unmodifiable(
      payload.map(CredentialBadge.fromResponse),
    );
    if (badges.map((badge) => badge.stableKey).toSet().length !=
        badges.length) {
      throw StateError('Duplicate badge achievement identity');
    }
    return badges;
  }
}

@immutable
class CredentialBadgesProjection {
  const CredentialBadgesProjection({
    required this.badges,
    required this.badgesVisible,
    required this.consentTextVersion,
    required this.text,
  });

  final List<CredentialBadge> badges;
  final bool? badgesVisible;

  final int consentTextVersion;

  final SurfaceTextBundle text;

  bool get hasChosen => badgesVisible != null;

  static CredentialBadgesProjection? fromProfileResponse(Object? payload) {
    if (payload is! Map) {
      throw StateError('Invalid payload for profile badges');
    }
    if (!payload.containsKey('badges')) {
      return null;
    }
    return CredentialBadgesProjection(
      badges: CredentialBadge.listFromResponse(payload['badges'], 'badges'),
      badgesVisible: _optionalBool(
        _requiredField(payload, 'badges_visible'),
        'badges_visible',
      ),
      consentTextVersion: _requireInt(
        _requiredField(payload, 'badges_consent_text_version'),
        'badges_consent_text_version',
      ),
      text: SurfaceTextBundle.parse(
        _optionalField(payload, 'text_bundles'),
        bundleIds: const <String>{CredentialTextIds.bundleId},
      ),
    );
  }
}

enum CredentialVisibilityDecision {
  shown('shown'),
  hidden('hidden');

  const CredentialVisibilityDecision(this.wire);

  final String wire;
}

@immutable
class CredentialVisibilityDecisionRequest {
  const CredentialVisibilityDecisionRequest({
    required this.decision,
    required this.consentTextVersion,
  });

  final CredentialVisibilityDecision decision;
  final int consentTextVersion;

  Map<String, Object?> toJson() => <String, Object?>{
    'decision': decision.wire,
    'consent_text_version': consentTextVersion,
  };
}

@immutable
class CredentialVisibilityDecisionResult {
  const CredentialVisibilityDecisionResult({
    required this.badgesVisible,
    required this.consentTextVersion,
    required this.decidedAt,
    required this.text,
  });

  final bool badgesVisible;
  final int consentTextVersion;
  final DateTime decidedAt;
  final SurfaceTextBundle text;

  factory CredentialVisibilityDecisionResult.fromResponse(Object? payload) {
    return CredentialVisibilityDecisionResult(
      badgesVisible: _requireBool(
        _requiredField(payload, 'badges_visible'),
        'badges_visible',
      ),
      consentTextVersion: _requireInt(
        _requiredField(payload, 'consent_text_version'),
        'consent_text_version',
      ),
      decidedAt: _requireDateTime(
        _requiredField(payload, 'decided_at'),
        'decided_at',
      ),
      text: SurfaceTextBundle.parse(
        _optionalField(payload, 'text_bundles'),
        bundleIds: const <String>{CredentialTextIds.bundleId},
      ),
    );
  }
}

bool isCredentialNumber(String? value) {
  if (value == null) {
    return false;
  }
  return RegExp(r'^AV-[0-9]{4}-[0-9]{6}$').hasMatch(value);
}
