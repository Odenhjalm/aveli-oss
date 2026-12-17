import 'dart:io';
import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/data/models/profile.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/community/presentation/profile_page.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/profile/application/badges_providers.dart';
import 'package:aveli/features/profile/application/notification_preferences_providers.dart';
import 'package:aveli/features/profile/data/badge_models.dart';
import 'package:aveli/features/profile/data/badges_api.dart';
import 'package:aveli/features/profile/data/notification_preferences_api.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/features/profile/presentation/badges_section.dart';
import '../features/profile/badge_test_fixtures.dart';

class _UnusedAuth implements AuthRepository {
  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw StateError('No authentication transport in this profile render');
}

class _ProfileAuth extends AuthController {
  _ProfileAuth(String role) : super(_UnusedAuth(), AuthHttpObserver()) {
    state = AuthState(
      profile: Profile(
        id: 'synthetic-profile',
        email: 'demo-37733ca@example.invalid',
        displayName: 'Synthetic Profile',
        createdAt: DateTime.utc(2026),
        updatedAt: DateTime.utc(2026),
      ),
      sessionUserId: 'synthetic-profile',
      entryState: EntryState(
        canEnterApp: true,
        onboardingState: 'completed',
        onboardingCompleted: true,
        membershipActive: true,
        needsOnboarding: false,
        needsPayment: false,
        role: role,
      ),
    );
  }
}

class _NoBadges implements BadgesApi {
  _NoBadges([this.projection]);
  final CredentialBadgesProjection? projection;
  @override
  Future<CredentialBadgesProjection?> fetch() async => projection;
  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw StateError('No badge mutation');
}

class _NoPreferences implements NotificationPreferencesApi {
  @override
  Future<NotificationPreferencesSurface> fetch() async =>
      const NotificationPreferencesSurface(items: [], textBundles: []);
  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw StateError('No preference mutation');
}

void main() {
  testWidgets(
    'badge section without an own-profile navigation callback remains display only',
    (tester) async {
      final projection = CredentialBadgesProjection.fromProfileResponse(
        badgeProfileFixture(visible: false, badges: [diplomaBadgeFixture()]),
      );
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authSessionScopeProvider.overrideWithValue(
              const AuthSessionScope.authenticated(
                userId: 'learner-a',
                generation: 1,
              ),
            ),
            badgesApiProvider.overrideWithValue(_NoBadges(projection)),
            assessmentPresentationTextsProvider.overrideWith(
              (ref) async => badgeNeutralFixture(),
            ),
          ],
          child: const MaterialApp(home: Scaffold(body: BadgesSection())),
        ),
      );
      await tester.pumpAndSettle();
      final label = projection!.badges.single.label;
      expect(find.text(label), findsOneWidget);
      expect(find.widgetWithText(TextButton, label), findsNothing);
    },
  );
  for (final role in ['learner', 'teacher']) {
    testWidgets(
      'web $role profile has no Pro assertion and preserves only teacher Studio navigation',
      (tester) async {
        final router = GoRouter(
          initialLocation: '/profile',
          routes: [
            GoRoute(path: '/profile', builder: (_, _) => const ProfilePage()),
            GoRoute(
              path: '/studio',
              name: AppRoute.studio,
              builder: (_, _) =>
                  const Scaffold(body: Text('Studio destination')),
            ),
            GoRoute(
              path: '/diploma/families/:familyId',
              builder: (_, state) => Scaffold(
                body: Text('Own diploma ${state.pathParameters['familyId']}'),
              ),
            ),
          ],
        );
        addTearDown(router.dispose);
        addTearDown(() async => tester.pumpWidget(const SizedBox.shrink()));
        await tester.pumpWidget(
          ProviderScope(
            overrides: [
              authControllerProvider.overrideWith((ref) => _ProfileAuth(role)),
              appConfigProvider.overrideWithValue(
                const AppConfig(
                  apiBaseUrl: 'https://synthetic.invalid',
                  subscriptionsEnabled: false,
                ),
              ),
              appRenderInputsProvider.overrideWith(
                (ref) => Completer<AppRenderInputs>().future,
              ),
              badgesApiProvider.overrideWithValue(
                _NoBadges(
                  CredentialBadgesProjection.fromProfileResponse(
                    badgeProfileFixture(
                      visible: false,
                      badges: [diplomaBadgeFixture()],
                    ),
                  ),
                ),
              ),
              notificationPreferencesApiProvider.overrideWithValue(
                _NoPreferences(),
              ),
              assessmentPresentationTextsProvider.overrideWith(
                (ref) async => SurfaceTextBundle.empty,
              ),
            ],
            child: MaterialApp.router(routerConfig: router),
          ),
        );
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 500));
        expect(find.textContaining('certifierad Pro'), findsNothing);
        expect(find.textContaining('Pro-kursen'), findsNothing);
        expect(
          find.textContaining('så snart certifieringen är klar'),
          findsNothing,
        );
        expect(
          find.text('Hantera i Studio'),
          role == 'teacher' ? findsOneWidget : findsNothing,
        );
        if (role == 'teacher') {
          await tester.ensureVisible(find.text('Hantera i Studio'));
          await tester.pump();
          await tester.tap(find.text('Hantera i Studio'));
          await tester.pump();
          await tester.pump(const Duration(milliseconds: 400));
          expect(find.text('Studio destination'), findsOneWidget);
        } else {
          final label = diplomaBadgeFixture()['label'] as String;
          await tester.ensureVisible(find.text(label));
          await tester.pump();
          await tester.tap(find.text(label));
          await tester.pump();
          await tester.pump(const Duration(milliseconds: 400));
          expect(find.text('Own diploma f-1'), findsOneWidget);
        }
      },
    );
  }
  test(
    'catalog contains no dead Pro recruitment control or private rollout dialog',
    () {
      final source = File(
        'lib/features/courses/presentation/course_catalog_page.dart',
      ).readAsStringSync();
      for (final forbidden in [
        '_ActAveliProSection',
        '_showAveliProDialog',
        'Ansök om Aveli-Pro',
      ]) {
        expect(source, isNot(contains(forbidden)));
      }
    },
  );
  test(
    'profile keeps teacher Studio access without claiming student/teacher Pro authority',
    () {
      final source = File(
        'lib/features/community/presentation/profile_page.dart',
      ).readAsStringSync();
      expect(source, contains('access.isTeacher &&'));
      expect(source, contains('hideTeacherStudioAdminEconomy'));
      expect(source, contains('Hantera i Studio'));
      expect(source, isNot(contains('Du är certifierad Pro')));
      expect(source, isNot(contains('Pro-kursen')));
      expect(source, isNot(contains('så snart certifieringen är klar')));
    },
  );
  test('orphan legacy Connect repository is absent', () {
    expect(
      File('lib/features/studio/data/connect_repository.dart').existsSync(),
      isFalse,
    );
  });
}
