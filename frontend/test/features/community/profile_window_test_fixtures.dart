import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/community/data/profile_window_model.dart';
import '../assessments/assessment_test_fixtures.dart';

const windowViewer = AuthSessionScope.authenticated(
  userId: 'viewer-a',
  generation: 1,
);

List<Override> windowReadOverrides() => [
  authSessionScopeProvider.overrideWithValue(windowViewer),
  assessmentPresentationTextsProvider.overrideWith(
    (ref) async => neutralAssessmentBundle(),
  ),
];

Map<String, Object?> profileWindowFixture({
  String name = 'Historisk elev',
  String userId = 'subject-1',
  bool self = false,
  bool anonymized = false,
  bool badges = true,
}) => {
  'user_id': userId,
  'state': anonymized ? 'anonymized' : 'active',
  'display_name': anonymized ? 'Borttagen medlem' : name,
  'photo_url': null,
  'bio': anonymized ? null : 'Elevens presentation från backend.',
  'teacher': null,
  'sections': ['identity', if (badges && !anonymized) 'badges'],
  'self_view': self,
  if (badges && !anonymized)
    'badges': [
      for (final n in [1, 2])
        {
          'kind': 'course',
          'achievement_id': '10000000-0000-4000-8000-00000000000$n',
          'course_id': 'course-1',
          'course_family_id': 'historical-family-$n',
          'title': 'Historisk kurs $n',
          'date': '2026-09-2${n}T10:00:00Z',
          'label': 'Historisk kurs $n, klarad 2$n september 2026',
        },
      {
        'kind': 'diploma',
        'course_family_id': 'historical-family-1',
        'title': 'Änglahealer',
        'date': '2026-09-20T10:00:00Z',
        'credential_number': 'AV-2026-000041',
        'assessment_version': 3,
        'label':
            'Diplomerad Änglahealer · Aveli · 20 september 2026 · '
            'provversion 3 · AV-2026-000041',
      },
    ],
  'text_bundles': [
    {
      'bundle_id': ProfileWindowTextIds.bundleId,
      'locale': 'sv-SE',
      'version': '1',
      'hash': 'profile-window-fixture',
      'texts': {
        ProfileWindowTextIds.close: 'Stäng',
        ProfileWindowTextIds.badgesTitle: 'Märken',
        ProfileWindowTextIds.teacherTitle: 'Lärare på Aveli',
        ProfileWindowTextIds.selfHint: 'Så här ser andra dig.',
      },
    },
  ],
};
