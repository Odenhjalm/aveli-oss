import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/community/data/profile_window_model.dart';


Map<String, Object?> _window({
  String state = 'active',
  bool withBadges = false,
}) => <String, Object?>{
  'user_id': 'u-2',
  'state': state,
  'display_name': state == 'active' ? 'Fabienne' : 'Borttagen medlem',
  'photo_url': state == 'active' ? 'https://cdn/x.jpg' : null,
  'bio': state == 'active' ? 'Healer' : null,
  'teacher': null,
  'sections': <String>['identity', if (withBadges) 'badges'],
  'self_view': false,
  if (withBadges)
    'badges': <Object?>[
      <String, Object?>{
        'kind': 'course',
        'achievement_id': '10000000-0000-4000-8000-000000000001',
        'course_id': 'c-1',
        'course_family_id': 'f-1',
        'title': 'Tarot 1',
        'date': '2026-09-20T10:00:00+00:00',
        'label': 'Tarot 1, klarad 20 september 2026',
      },
    ],
  'text_bundles': <Object?>[
    <String, Object?>{
      'bundle_id': 'profile_window.v1',
      'locale': 'sv-SE',
      'version': '1',
      'hash': 'abc',
      'texts': <String, String>{
        'profile_window.close': 'Stäng',
        'profile_window.badges.title': 'Märken',
      },
    },
  ],
};

void main() {
  group('ProfileWindow', () {
    test('parses identity, sections, self view and the bundle', () {
      final window = ProfileWindow.fromResponse(_window());
      expect(window.userId, 'u-2');
      expect(window.state, ProfileWindowState.active);
      expect(window.displayName, 'Fabienne');
      expect(window.bio, 'Healer');
      expect(window.teacher, isNull);
      expect(window.sections, <String>[ProfileWindowSections.identity]);
      expect(window.selfView, isFalse);
      expect(window.badges, isNull);
      expect(window.showsBadges, isFalse);
      expect(window.text.text(ProfileWindowTextIds.close), 'Stäng');
    });

    test('badges are present only when the payload carries them', () {
      final window = ProfileWindow.fromResponse(_window(withBadges: true));
      expect(window.badges, hasLength(1));
      expect(window.showsBadges, isTrue);
      expect(window.sections, contains(ProfileWindowSections.badges));
    });

    test(
      'an anonymized subject carries the tombstone and nothing personal',
      () {
        final window = ProfileWindow.fromResponse(_window(state: 'anonymized'));
        expect(window.isAnonymized, isTrue);
        expect(window.bio, isNull);
        expect(window.photoUrl, isNull);
        expect(window.badges, isNull);
      },
    );

    test('account state in the payload is refused', () {
      for (final leak in <String>[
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
      ]) {
        expect(
          () => ProfileWindow.fromResponse(_window()..[leak] = 'x'),
          throwsStateError,
          reason: leak,
        );
      }
    });

    test('a missing field or an unknown state throws StateError', () {
      expect(
        () => ProfileWindow.fromResponse(_window()..remove('self_view')),
        throwsStateError,
      );
      expect(
        () => ProfileWindow.fromResponse(_window()..remove('teacher')),
        throwsStateError,
      );
      expect(
        () => ProfileWindow.fromResponse(_window(state: 'ghost')),
        throwsStateError,
      );
    });

    test('a badge in the window carries no key and no provenance', () {
      final window = _window(withBadges: true);
      (window['badges'] as List<Object?>)[0] = <String, Object?>{
        ...((window['badges'] as List<Object?>)[0] as Map<String, Object?>),
        'enrollment_source_provenance': 'x',
      };
      expect(() => ProfileWindow.fromResponse(window), throwsStateError);
    });
  });
}
