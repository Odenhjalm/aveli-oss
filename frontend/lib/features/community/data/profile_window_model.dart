import 'package:flutter/foundation.dart';

import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle, rejectForbiddenAssessmentFields;
import 'package:aveli/features/profile/data/badge_models.dart';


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

bool _requireBool(Object? value, String fieldName) {
  switch (value) {
    case final bool flag:
      return flag;
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

const Set<String> profileWindowForbiddenFields = <String>{
  'email',
  'role',
  'onboarding_state',
  'deletion_state',
  'membership',
  'tier',
  'enrollments',
  'lesson_completions',
  'completions',
  'attempts',
  'enrollment_source_provenance',
  'consents',
  'badges_visible',
  'show_badges',
};

abstract final class ProfileWindowTextIds {
  static const String bundleId = 'profile_window.v1';

  static const String loading = 'profile_window.loading';
  static const String loadFailed = 'profile_window.load_failed';
  static const String retry = 'profile_window.retry';
  static const String unavailable = 'profile_window.unavailable';
  static const String badgesTitle = 'profile_window.badges.title';
  static const String teacherTitle = 'profile_window.teacher.title';
  static const String close = 'profile_window.close';
  static const String selfHint = 'profile_window.self_hint';
  static const String noticeTitle = 'profile_window.notice.title';
  static const String noticeBody = 'profile_window.notice.body';
}

abstract final class ProfileWindowSections {
  static const String identity = 'identity';
  static const String teacher = 'teacher';
  static const String badges = 'badges';
}

enum ProfileWindowState {
  active('active'),
  anonymized('anonymized');

  const ProfileWindowState(this.wire);

  final String wire;

  static ProfileWindowState parse(Object? value, String fieldName) {
    final raw = _requireString(value, fieldName);
    for (final state in values) {
      if (state.wire == raw) {
        return state;
      }
    }
    throw StateError('Unknown profile window state for $fieldName: $raw');
  }
}

@immutable
class ProfileWindow {
  const ProfileWindow({
    required this.userId,
    required this.state,
    required this.displayName,
    required this.photoUrl,
    required this.bio,
    required this.teacher,
    required this.sections,
    required this.selfView,
    required this.badges,
    required this.text,
  });

  final String userId;
  final ProfileWindowState state;
  final String? displayName;
  final String? photoUrl;
  final String? bio;

  final Map<String, Object?>? teacher;

  final List<String> sections;
  final bool selfView;

  final List<CredentialBadge>? badges;

  final SurfaceTextBundle text;

  bool get isAnonymized => state == ProfileWindowState.anonymized;

  bool get showsBadges => badges != null && badges!.isNotEmpty;

  bool get hasRequiredPresentation {
    final identity = text.identities[ProfileWindowTextIds.bundleId];
    if (identity == null ||
        identity.locale != 'sv-SE' ||
        identity.version.trim().isEmpty ||
        identity.hash.trim().isEmpty) {
      return false;
    }
    return {
      ProfileWindowTextIds.close,
      if (selfView) ProfileWindowTextIds.selfHint,
      if (teacher != null) ProfileWindowTextIds.teacherTitle,
      if (showsBadges) ProfileWindowTextIds.badgesTitle,
    }.every((id) {
      final value = text.textOrNull(id);
      return value != null &&
          value.trim().isNotEmpty &&
          !value.contains('{') &&
          !value.contains('}');
    });
  }

  factory ProfileWindow.fromResponse(Object? payload) {
    rejectForbiddenAssessmentFields(
      payload,
      profileWindowForbiddenFields,
      'profile window',
    );
    final teacherRaw = _requiredField(payload, 'teacher');
    final Map<String, Object?>? teacher = switch (teacherRaw) {
      null => null,
      final Map<String, Object?> data => Map<String, Object?>.unmodifiable(
        data,
      ),
      final Map data => Map<String, Object?>.unmodifiable(
        Map<String, Object?>.from(data),
      ),
      _ => throw StateError('Invalid field type for teacher'),
    };
    final sectionsRaw = _requiredField(payload, 'sections');
    if (sectionsRaw is! List) {
      throw StateError('Invalid field type for sections');
    }
    final badgesRaw = _optionalField(payload, 'badges');
    final hasBadges = payload is Map && payload.containsKey('badges');
    final window = ProfileWindow(
      userId: _requireString(_requiredField(payload, 'user_id'), 'user_id'),
      state: ProfileWindowState.parse(
        _requiredField(payload, 'state'),
        'state',
      ),
      displayName: _optionalString(
        _requiredField(payload, 'display_name'),
        'display_name',
      ),
      photoUrl: _optionalString(
        _requiredField(payload, 'photo_url'),
        'photo_url',
      ),
      bio: _optionalString(_requiredField(payload, 'bio'), 'bio'),
      teacher: teacher,
      sections: List<String>.unmodifiable(
        sectionsRaw.map((item) => _requireString(item, 'sections')),
      ),
      selfView: _requireBool(_requiredField(payload, 'self_view'), 'self_view'),
      badges: hasBadges
          ? CredentialBadge.listFromResponse(badgesRaw, 'badges')
          : null,
      text: SurfaceTextBundle.parseRequired(
        _optionalField(payload, 'text_bundles'),
        bundleIds: const <String>{ProfileWindowTextIds.bundleId},
      ),
    );
    if (window.isAnonymized &&
        (window.photoUrl != null ||
            window.bio != null ||
            window.teacher != null ||
            hasBadges ||
            !listEquals(window.sections, [ProfileWindowSections.identity]))) {
      throw StateError('Anonymized profile window carries personal sections');
    }
    if (!window.hasRequiredPresentation) {
      throw StateError('Profile window lacks required presentation');
    }
    return window;
  }
}
