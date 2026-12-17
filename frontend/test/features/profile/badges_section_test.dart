import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/profile/application/badges_providers.dart';
import 'badge_test_fixtures.dart';
import 'package:aveli/features/profile/data/badge_models.dart';
import 'package:aveli/features/profile/data/badges_api.dart';
import 'package:aveli/features/profile/presentation/badges_section.dart';
import 'package:aveli/shared/theme/light_theme.dart';
import 'package:aveli/shared/widgets/glass_card.dart';


Map<String, Object?> _profile({
  bool lit = true,
  bool withBadge = true,
  bool? visible,
  bool withTexts = true,
  int consentVersion = 1,
}) => <String, Object?>{
  'user_id': 'u-1',
  if (lit) ...<String, Object?>{
    'badges': <Object?>[
      if (withBadge)
        <String, Object?>{
          'kind': 'course',
          'achievement_id': 'ach-1',
          'course_id': 'c-1',
          'course_family_id': 'f-1',
          'title': 'Tarot 1',
          'date': '2026-09-20T10:00:00+00:00',
          'label': 'Tarot 1 · 20 september 2026',
        },
    ],
    'badges_visible': visible,
    'badges_consent_text_version': consentVersion,
    if (withTexts)
      'text_bundles': <Object?>[
        <String, Object?>{
          'bundle_id': 'credential.v1',
          'locale': 'sv-SE',
          'version': '1',
          'hash': 'abc',
          'texts': <String, String>{
            'credential.badges.section.title': 'Märken',
            'credential.badges.optin.title':
                'Vill du visa dina märken på din profil?',
            'credential.badges.optin.body':
                'Om du väljer ja ser alla dina märken.',
            'credential.badges.optin.accept': 'Ja, visa',
            'credential.badges.optin.decline': 'Inte nu',
            'credential.badges.toggle': 'Visa mina märken för andra',
          },
        },
      ],
  },
};

class _FakeBadgesApi implements BadgesApi {
  _FakeBadgesApi(this.profile);

  final Map<String, Object?> profile;
  final List<CredentialVisibilityDecisionRequest> decisions = [];

  @override
  Future<CredentialBadgesProjection?> fetch() async =>
      CredentialBadgesProjection.fromProfileResponse(profile);

  @override
  Future<CredentialVisibilityDecisionResult> decide(
    CredentialVisibilityDecisionRequest request,
  ) async {
    decisions.add(request);
    return CredentialVisibilityDecisionResult.fromResponse(<String, Object?>{
      'badges_visible': request.decision == CredentialVisibilityDecision.shown,
      'consent_text_version': request.consentTextVersion,
      'decided_at': '2026-09-23T12:00:00+00:00',
    });
  }
}

Widget _app(_FakeBadgesApi api, {bool contrastHost = false}) => ProviderScope(
  overrides: [
    authSessionScopeProvider.overrideWithValue(
      const AuthSessionScope.authenticated(userId: 'learner-a', generation: 1),
    ),
    badgesApiProvider.overrideWithValue(api),
    assessmentPresentationTextsProvider.overrideWith(
      (ref) async => badgeNeutralFixture(),
    ),
  ],
  child: MaterialApp(
    theme: contrastHost ? buildLightTheme() : null,
    home: Scaffold(
      backgroundColor: contrastHost ? Colors.black : null,
      body: const SingleChildScrollView(child: BadgesSection()),
    ),
  ),
);

void main() {
  testWidgets(
    'badge information stays black and readable over a dark fallback',
    (tester) async {
      await tester.pumpWidget(
        _app(_FakeBadgesApi(_profile()), contrastHost: true),
      );
      await tester.pumpAndSettle();
      final card = tester.widget<GlassCard>(
        find.byKey(const ValueKey<String>('profile-badges')),
      );
      final background = Color.alphaBlend(
        Colors.white.withValues(alpha: card.opacity),
        Colors.black,
      );
      for (final message in [
        'Märken',
        'Tarot 1 · 20 september 2026',
        'Vill du visa dina märken på din profil?',
        'Om du väljer ja ser alla dina märken.',
      ]) {
        final text = tester.widget<Text>(find.text(message));
        expect(text.style!.color, Colors.black);
        expect(
          (background.computeLuminance() + 0.05) /
              (text.style!.color!.computeLuminance() + 0.05),
          greaterThanOrEqualTo(4.5),
        );
      }
      expect(card.opacity, 1);
    },
  );

  testWidgets(
    'unlit section is absent; missing authenticated catalog has recovery',
    (tester) async {
      await tester.pumpWidget(_app(_FakeBadgesApi(_profile(lit: false))));
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey<String>('profile-badges-absent')),
        findsOneWidget,
      );
      expect(find.text('Märken'), findsNothing);

      await tester.pumpWidget(_app(_FakeBadgesApi(_profile(withTexts: false))));
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey<String>('profile-badges-recovery')),
        findsOneWidget,
      );
    },
  );

  testWidgets('the question shows only at the first badge with no choice '
      'recorded, and Ja, visa sends exactly one POST with the version', (
    tester,
  ) async {
    final api = _FakeBadgesApi(_profile(visible: null, consentVersion: 17));
    await tester.pumpWidget(_app(api));
    await tester.pumpAndSettle();
    expect(find.text('Märken'), findsOneWidget);
    expect(find.text('Tarot 1 · 20 september 2026'), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('profile-badges-optin-title')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('profile-badges-toggle')),
      findsNothing,
    );

    final accept = find.byKey(
      const ValueKey<String>('profile-badges-optin-accept'),
    );
    expect(tester.widget<FilledButton>(accept).onPressed, isNull);
    expect(
      tester
          .widget<CheckboxListTile>(
            find.byKey(const ValueKey<String>('profile-badges-optin-check')),
          )
          .value,
      isFalse,
    );
    await tester.tap(
      find.byKey(const ValueKey<String>('profile-badges-optin-check')),
    );
    await tester.pump();
    await tester.tap(accept);
    await tester.pumpAndSettle();
    expect(api.decisions, hasLength(1));
    expect(api.decisions.single.decision, CredentialVisibilityDecision.shown);
    expect(api.decisions.single.consentTextVersion, 17);
    expect(
      find.byKey(const ValueKey<String>('profile-badges-optin-title')),
      findsNothing,
    );
    expect(
      tester
          .widget<SwitchListTile>(
            find.byKey(const ValueKey<String>('profile-badges-toggle')),
          )
          .value,
      isTrue,
    );
  });

  testWidgets('no question without a badge, and none once a choice exists', (
    tester,
  ) async {
    await tester.pumpWidget(
      _app(_FakeBadgesApi(_profile(withBadge: false, visible: null))),
    );
    await tester.pumpAndSettle();
    expect(
      find.byKey(const ValueKey<String>('profile-badges-optin-title')),
      findsNothing,
    );
    expect(
      find.byKey(const ValueKey<String>('profile-badges-toggle')),
      findsNothing,
    );

    final api = _FakeBadgesApi(_profile(visible: false));
    await tester.pumpWidget(_app(api));
    await tester.pumpAndSettle();
    expect(
      find.byKey(const ValueKey<String>('profile-badges-optin-title')),
      findsNothing,
    );
    final toggle = find.byKey(const ValueKey<String>('profile-badges-toggle'));
    expect(tester.widget<SwitchListTile>(toggle).value, isFalse);
    await tester.tap(toggle);
    await tester.pumpAndSettle();
    expect(api.decisions.single.decision, CredentialVisibilityDecision.shown);
  });

  testWidgets(
    'decline and later revocation record hidden with the shown version',
    (tester) async {
      final first = _FakeBadgesApi(_profile(visible: null, consentVersion: 23));
      await tester.pumpWidget(_app(first));
      await tester.pumpAndSettle();
      await tester.tap(
        find.byKey(const ValueKey<String>('profile-badges-optin-decline')),
      );
      await tester.pumpAndSettle();
      expect(first.decisions, hasLength(1));
      expect(
        first.decisions.single.decision,
        CredentialVisibilityDecision.hidden,
      );
      expect(first.decisions.single.consentTextVersion, 23);
      expect(
        find.byKey(const ValueKey<String>('profile-badges-optin-title')),
        findsNothing,
      );

      final existing = _FakeBadgesApi(
        _profile(visible: true, consentVersion: 24),
      );
      await tester.pumpWidget(_app(existing));
      await tester.pumpAndSettle();
      final toggle = find.byKey(
        const ValueKey<String>('profile-badges-toggle'),
      );
      expect(tester.widget<SwitchListTile>(toggle).value, isTrue);
      await tester.tap(toggle);
      await tester.pumpAndSettle();
      expect(existing.decisions, hasLength(1));
      expect(
        existing.decisions.single.decision,
        CredentialVisibilityDecision.hidden,
      );
      expect(existing.decisions.single.consentTextVersion, 24);
      expect(tester.widget<SwitchListTile>(toggle).value, isFalse);
      expect(
        find.byKey(const ValueKey<String>('profile-badges-optin-title')),
        findsNothing,
      );
    },
  );
}
