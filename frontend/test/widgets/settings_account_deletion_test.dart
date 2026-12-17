import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:mocktail/mocktail.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/data/models/profile.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/account_deletion/data/account_deletion_repository.dart';
import 'package:aveli/features/account_deletion/presentation/account_deletion_entry.dart';
import 'package:aveli/features/auth/presentation/settings_page.dart';
import 'package:aveli/l10n/app_localizations.dart';

import '../helpers/app_shell_test_overrides.dart';

const _freeLearnerIosReleaseConfig = AppConfig(
  apiBaseUrl: 'https://studio.example.invalid',
  subscriptionsEnabled: false,
  releasePosture: 'free_learner',
  iosRuntime: true,
  accountDeletionFrontendEnabled: true,
);

const _entryState = EntryState(
  canEnterApp: true,
  onboardingState: EntryOnboardingState.completed,
  onboardingCompleted: true,
  membershipActive: true,
  needsOnboarding: false,
  needsPayment: false,
  role: 'learner',
);

Profile _profile() {
  return Profile(
    id: 'learner-1',
    email: 'demo-2d985f6@example.invalid',
    displayName: 'Aveli Learner',
    createdAt: DateTime.utc(2026, 1, 1),
    updatedAt: DateTime.utc(2026, 1, 1),
  );
}

void main() {
  testWidgets(
    'signed-in free learner iOS settings exposes and starts account deletion',
    (tester) async {
      final repository = _PendingAccountDeletionRepository();

      await _pumpSettings(
        tester,
        authState: AuthState(
          profile: _profile(),
          entryState: _entryState,
          hasStoredToken: true,
        ),
        accountDeletionRepository: repository,
      );

      expect(find.byType(SettingsPage), findsOneWidget);
      expect(find.byType(AccountDeletionEntry), findsOneWidget);
      expect(find.text('Ta bort konto'), findsOneWidget);

      await tester.tap(find.text('Ta bort konto'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      expect(repository.preflightCalls, 1);
      expect(find.byType(AlertDialog), findsOneWidget);
      expect(find.text('Kontrollerar konto'), findsOneWidget);
      expect(
        find.text('Vi kontrollerar om kontot kan raderas innan du fortsätter.'),
        findsOneWidget,
      );
    },
  );

  testWidgets('signed-out settings does not expose account deletion', (
    tester,
  ) async {
    await _pumpSettings(
      tester,
      authState: const AuthState(),
      accountDeletionRepository: _PendingAccountDeletionRepository(),
    );

    expect(find.byType(SettingsPage), findsOneWidget);
    expect(find.byType(AccountDeletionEntry), findsNothing);
    expect(find.text('Ta bort konto'), findsNothing);
  });

  testWidgets('settings ends with privacy and terms, with no developer note', (
    tester,
  ) async {
    await _pumpSettings(
      tester,
      authState: const AuthState(),
      accountDeletionRepository: _PendingAccountDeletionRepository(),
    );

    expect(find.text('Integritetspolicy'), findsOneWidget);
    expect(find.text('Villkor'), findsOneWidget);
    expect(find.textContaining('backend'), findsNothing);
    expect(find.textContaining('iteration'), findsNothing);
  });
}

Future<void> _pumpSettings(
  WidgetTester tester, {
  required AuthState authState,
  required AccountDeletionRepository accountDeletionRepository,
}) async {
  final router = GoRouter(
    initialLocation: RoutePath.settings,
    routes: [
      GoRoute(
        path: RoutePath.settings,
        name: AppRoute.settings,
        builder: (context, _) => const SettingsPage(),
      ),
      GoRoute(
        path: RoutePath.profile,
        name: AppRoute.profile,
        builder: (context, _) => const Scaffold(body: Text('Profil')),
      ),
      GoRoute(
        path: RoutePath.home,
        name: AppRoute.home,
        builder: (context, _) => const Scaffold(body: Text('Hem')),
      ),
      GoRoute(
        path: RoutePath.landingRoot,
        name: AppRoute.landingRoot,
        builder: (context, _) => const Scaffold(body: Text('Start')),
      ),
      GoRoute(
        path: RoutePath.landing,
        name: AppRoute.landing,
        builder: (context, _) => const Scaffold(body: Text('Start')),
      ),
      GoRoute(
        path: RoutePath.login,
        name: AppRoute.login,
        builder: (context, _) => const Scaffold(body: Text('Logga in')),
      ),
      GoRoute(
        path: RoutePath.privacy,
        name: AppRoute.privacy,
        builder: (context, _) => const Scaffold(body: Text('Integritet')),
      ),
      GoRoute(
        path: RoutePath.terms,
        name: AppRoute.terms,
        builder: (context, _) => const Scaffold(body: Text('Villkor')),
      ),
    ],
  );
  addTearDown(router.dispose);

  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        ...appShellRenderInputOverrides(),
        appConfigProvider.overrideWithValue(_freeLearnerIosReleaseConfig),
        authControllerProvider.overrideWith((ref) {
          return _FakeAuthController(authState);
        }),
        accountDeletionRepositoryProvider.overrideWithValue(
          accountDeletionRepository,
        ),
      ],
      child: MaterialApp.router(
        routerConfig: router,
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        supportedLocales: AppLocalizations.supportedLocales,
      ),
    ),
  );
  await tester.pump();
}

class _FakeAuthController extends AuthController {
  _FakeAuthController(AuthState initialState)
    : super(_MockAuthRepository(), AuthHttpObserver()) {
    state = initialState;
  }

  @override
  Future<void> loadSession({bool hydrateProfile = true}) async {}
}

class _MockAuthRepository extends Mock implements AuthRepository {}

class _PendingAccountDeletionRepository implements AccountDeletionRepository {
  int preflightCalls = 0;

  @override
  Future<AccountDeletionPreflight> preflight() {
    preflightCalls += 1;
    return Completer<AccountDeletionPreflight>().future;
  }

  @override
  Future<AccountDeletionExecuteResult> execute({
    required String preflightDigest,
    required bool premiumAccessRelinquishAcknowledged,
    String? password,
  }) {
    throw UnsupportedError('execute is not used by this settings test');
  }
}
