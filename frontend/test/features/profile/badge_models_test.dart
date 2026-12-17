import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/profile/data/badge_models.dart';


Map<String, Object?> _courseBadge() => <String, Object?>{
  'kind': 'course',
  'achievement_id': 'ach-1',
  'course_id': 'c-1',
  'course_family_id': 'f-1',
  'title': 'Tarot 1',
  'date': '2026-09-20T10:00:00+00:00',
  'label': 'Tarot 1, klarad 20 september 2026',
};

Map<String, Object?> _diplomaBadge() => <String, Object?>{
  'kind': 'diploma',
  'course_family_id': 'f-1',
  'title': 'Diplomerad i tarot',
  'date': '2026-09-23T10:00:00+00:00',
  'credential_number': 'AV-2026-000001',
  'assessment_version': 3,
  'label': 'Diplomerad i tarot, 23 september 2026, AV-2026-000001',
};

Map<String, Object?> _profile({bool lit = true, bool? visible}) =>
    <String, Object?>{
      'user_id': 'u-1',
      'email': 'demo-106ab2d@example.invalid',
      'display_name': 'Owner',
      if (lit) 'badges': <Object?>[_diplomaBadge(), _courseBadge()],
      if (lit) 'badges_visible': visible,
      if (lit) 'badges_consent_text_version': 1,
      if (lit)
        'text_bundles': <Object?>[
          <String, Object?>{
            'bundle_id': 'credential.v1',
            'locale': 'sv-SE',
            'version': '1',
            'hash': 'abc',
            'texts': <String, String>{
              'credential.badges.section.title': 'Märken',
              'credential.badges.optin.accept': 'Ja, visa',
            },
          },
        ],
    };

void main() {
  group('CredentialBadgesProjection', () {
    test('is absent when the profile payload carries no badges', () {
      expect(
        CredentialBadgesProjection.fromProfileResponse(_profile(lit: false)),
        isNull,
      );
    });

    test('parses diploma and course badges, the choice and the bundle', () {
      final projection = CredentialBadgesProjection.fromProfileResponse(
        _profile(visible: true),
      )!;
      expect(projection.badges, hasLength(2));
      final diploma = projection.badges.first;
      expect(diploma.kind, CredentialBadgeKind.diploma);
      expect(diploma.credentialNumber, 'AV-2026-000001');
      expect(diploma.assessmentVersion, 3);
      expect(diploma.courseId, isNull);
      final course = projection.badges.last;
      expect(course.kind, CredentialBadgeKind.course);
      expect(course.courseId, 'c-1');
      expect(course.achievementId, 'ach-1');
      expect(course.stableKey, 'course:ach-1');
      expect(diploma.stableKey, 'diploma:AV-2026-000001');
      expect(course.credentialNumber, isNull);
      expect(projection.badgesVisible, isTrue);
      expect(projection.hasChosen, isTrue);
      expect(projection.consentTextVersion, 1);
      expect(
        projection.text.text(CredentialTextIds.badgesSectionTitle),
        'Märken',
      );
    });

    test('no choice yet is null, not false', () {
      final projection = CredentialBadgesProjection.fromProfileResponse(
        _profile(),
      )!;
      expect(projection.badgesVisible, isNull);
      expect(projection.hasChosen, isFalse);
    });

    test('a diploma badge without number or version throws StateError', () {
      for (final missing in <String>[
        'credential_number',
        'assessment_version',
        'date',
        'label',
      ]) {
        final profile = _profile();
        (profile['badges'] as List<Object?>)[0] = _diplomaBadge()
          ..remove(missing);
        expect(
          () => CredentialBadgesProjection.fromProfileResponse(profile),
          throwsStateError,
          reason: missing,
        );
      }
    });

    test('a badge that carries provenance or an unknown kind is refused', () {
      final leaked = _profile();
      (leaked['badges'] as List<Object?>)[1] = _courseBadge()
        ..['enrollment_source_provenance'] = 'course_id=x;';
      expect(
        () => CredentialBadgesProjection.fromProfileResponse(leaked),
        throwsStateError,
      );
      final unknown = _profile();
      (unknown['badges'] as List<Object?>)[1] = _courseBadge()
        ..['kind'] = 'gold';
      expect(
        () => CredentialBadgesProjection.fromProfileResponse(unknown),
        throwsStateError,
      );
    });

    test('badges without the visibility key throw StateError', () {
      final profile = _profile()..remove('badges_visible');
      expect(
        () => CredentialBadgesProjection.fromProfileResponse(profile),
        throwsStateError,
      );
    });
  });

  group('CredentialVisibilityDecision', () {
    test('the request carries the choice and the consent text version', () {
      expect(
        const CredentialVisibilityDecisionRequest(
          decision: CredentialVisibilityDecision.shown,
          consentTextVersion: 1,
        ).toJson(),
        <String, Object?>{'decision': 'shown', 'consent_text_version': 1},
      );
      expect(
        const CredentialVisibilityDecisionRequest(
          decision: CredentialVisibilityDecision.hidden,
          consentTextVersion: 1,
        ).toJson()['decision'],
        'hidden',
      );
    });

    test('the result parses the flag, the version and the time', () {
      final result =
          CredentialVisibilityDecisionResult.fromResponse(<String, Object?>{
            'badges_visible': true,
            'consent_text_version': 1,
            'decided_at': '2026-09-23T12:00:00+00:00',
          });
      expect(result.badgesVisible, isTrue);
      expect(result.consentTextVersion, 1);
      expect(result.decidedAt.toUtc().hour, 12);
      expect(result.text.isEmpty, isTrue);
    });

    test('a missing field throws StateError', () {
      expect(
        () => CredentialVisibilityDecisionResult.fromResponse(<String, Object?>{
          'badges_visible': true,
          'consent_text_version': 1,
        }),
        throwsStateError,
      );
    });
  });

  test('credential numbers follow AV-<year>-<six digits>', () {
    expect(isCredentialNumber('AV-2026-000001'), isTrue);
    expect(isCredentialNumber('AV-26-1'), isFalse);
    expect(isCredentialNumber(null), isFalse);
  });
}
