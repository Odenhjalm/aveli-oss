import 'package:aveli/features/assessments/data/assessment_models.dart';

Map<String, Object?> courseBadgeFixture({
  String achievementId = 'ach-1',
  String courseId = 'c-1',
  String familyId = 'f-1',
  String title = 'Tarot 1',
  String date = '2026-09-20T10:00:00+00:00',
  String label = 'Tarot 1, klarad 20 september 2026',
}) => {
  'kind': 'course',
  'achievement_id': achievementId,
  'course_id': courseId,
  'course_family_id': familyId,
  'title': title,
  'date': date,
  'label': label,
};

Map<String, Object?> diplomaBadgeFixture({
  String number = 'AV-2026-000001',
  int version = 3,
}) => {
  'kind': 'diploma',
  'course_family_id': 'f-1',
  'title': 'Tarot',
  'date': '2026-09-23T10:00:00+00:00',
  'credential_number': number,
  'assessment_version': version,
  'label':
      'Diplomerad Tarot. Diplom utfärdat av Aveli 23 september 2026, provversion $version. Diplomnummer $number.',
};

const badgeFixtureTexts = {
  'credential.badges.section.title': 'Märken',
  'credential.badges.optin.title': 'Vill du visa dina märken på din profil?',
  'credential.badges.optin.body': 'Om du väljer ja ser alla dina märken.',
  'credential.badges.optin.accept': 'Ja, visa',
  'credential.badges.optin.decline': 'Inte nu',
  'credential.badges.toggle': 'Visa mina märken för andra',
  'credential.badges.loading': 'Hämtar dina märken…',
  'credential.badges.load_failed':
      'Dina märken och ditt visningsval kunde inte hämtas. Försök igen.',
  'credential.badges.retry': 'Försök igen',
  'credential.badges.visibility.save_failed':
      'Det gick inte att bekräfta ditt visningsval. Hämta det senaste läget innan du försöker igen.',
  'credential.badges.visibility.refresh': 'Hämta senaste läget',
  'credential.badges.visibility.consent_changed':
      'Informationen om visningsvalet har uppdaterats. Hämta det senaste läget och läs texten innan du väljer.',
};

List<Object?> badgeBundlesFixture({
  Map<String, String> texts = badgeFixtureTexts,
}) => [
  {
    'bundle_id': 'credential.v1',
    'locale': 'sv-SE',
    'version': '1',
    'hash': 'sha256:sl19-badge-fixture',
    'texts': texts,
  },
];

Map<String, Object?> badgeProfileFixture({
  bool lit = true,
  bool? visible,
  List<Object?>? badges,
  int consentVersion = 1,
  bool withTexts = true,
  Map<String, String> texts = badgeFixtureTexts,
}) => {
  'user_id': 'learner-a',
  if (lit) ...{
    'badges': badges ?? [courseBadgeFixture()],
    'badges_visible': visible,
    'badges_consent_text_version': consentVersion,
    if (withTexts) 'text_bundles': badgeBundlesFixture(texts: texts),
  },
};

SurfaceTextBundle badgeNeutralFixture() => SurfaceTextBundle.parseRequired(
  badgeBundlesFixture(
    texts: {
      for (final id in [
        'credential.badges.loading',
        'credential.badges.load_failed',
        'credential.badges.retry',
        'credential.badges.visibility.save_failed',
        'credential.badges.visibility.refresh',
      ])
        id: badgeFixtureTexts[id]!,
    },
  ),
  bundleIds: const {'credential.v1'},
);
