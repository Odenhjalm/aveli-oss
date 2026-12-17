import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:mocktail/mocktail.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/account_deletion/data/account_deletion_repository.dart';
import 'package:aveli/features/account_deletion/presentation/account_deletion_entry.dart';

void main() {
  testWidgets(
    'public deletion requires an obscured password as well as confirmation',
    (tester) async {
      _setView(tester, const Size(390, 844));
      final repository = _FakeAccountDeletionRepository(
        preflight: _preflight(
          status: AccountDeletionPreflightStatus.eligible,
          canExecute: true,
          requiresReauthentication: true,
        ),
      );
      await tester.pumpWidget(_testApp(repository: repository));
      await tester.tap(find.text('Ta bort konto'));
      await tester.pumpAndSettle();
      await tester.tap(
        find.text(
          'Jag förstår att raderingen är bindande och inte kan ångras.',
        ),
      );
      await tester.enterText(
        find.widgetWithText(TextField, 'Skriv RADERA MITT KONTO'),
        'RADERA MITT KONTO',
      );
      await tester.pumpAndSettle();
      FilledButton button() => tester.widget<FilledButton>(
        find.ancestor(
          of: find.text('Bekräfta radering'),
          matching: find.byWidgetPredicate((widget) => widget is FilledButton),
        ),
      );
      expect(button().onPressed, isNull);
      final password = find.widgetWithText(TextField, 'Ditt lösenord');
      expect(tester.widget<TextField>(password).obscureText, isTrue);
      await tester.enterText(password, 'local-test-password');
      await tester.pumpAndSettle();
      expect(button().onPressed, isNotNull);
      expect(repository.executeCalls, 0);
      expect(tester.takeException(), isNull);
    },
  );

  test('user-facing deletion copy avoids technical governance terms', () {
    final source = File(
      'lib/features/account_deletion/presentation/account_deletion_entry.dart',
    ).readAsStringSync().toLowerCase();

    const forbiddenCopyTerms = [
      'backendens',
      'backendbekräftelse',
      'livscykelstatus',
      'projection',
      'allowlist',
      'operator',
      'request status',
    ];

    for (final term in forbiddenCopyTerms) {
      expect(source, isNot(contains(term)));
    }
  });

  testWidgets('entry is hidden when frontend flag is disabled', (tester) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'http://127.0.0.1:8080',
              subscriptionsEnabled: false,
              accountDeletionFrontendEnabled: false,
            ),
          ),
        ],
        child: const MaterialApp(home: Scaffold(body: AccountDeletionEntry())),
      ),
    );

    expect(find.text('Ta bort konto'), findsNothing);
  });

  testWidgets('entry is visible only when frontend flag is enabled', (
    tester,
  ) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'http://127.0.0.1:8080',
              subscriptionsEnabled: false,
              accountDeletionFrontendEnabled: true,
            ),
          ),
        ],
        child: const MaterialApp(home: Scaffold(body: AccountDeletionEntry())),
      ),
    );

    expect(find.text('Ta bort konto'), findsOneWidget);
  });

  testWidgets('iPhone portrait dialog scrolls long blocker copy safely', (
    tester,
  ) async {
    _setView(tester, const Size(390, 844));
    final repository = _FakeAccountDeletionRepository(
      preflight: _preflight(
        status: AccountDeletionPreflightStatus.blocked,
        canExecute: false,
        blockers: const [
          AccountDeletionBlocker(
            code: 'teacher_content_ownership_requires_transfer',
            surface: 'course lesson course_bundle course_family',
            severity: 'blocking',
            authority: 'ownership_guard',
            resolution:
                'owned content requires transfer or archive before deletion can continue',
            message:
                'Kontot äger innehåll som behöver flyttas eller arkiveras först.',
          ),
        ],
      ),
    );
    final router = GoRouter(
      initialLocation: RoutePath.home,
      routes: [
        GoRoute(
          path: RoutePath.home,
          builder: (_, _) => const Scaffold(body: AccountDeletionEntry()),
        ),
        GoRoute(
          path: RoutePath.landing,
          name: AppRoute.landing,
          builder: (_, _) => const Scaffold(body: Text('Startsida')),
        ),
      ],
    );
    addTearDown(router.dispose);

    await tester.pumpWidget(_testApp(repository: repository, router: router));
    await tester.tap(find.text('Ta bort konto'));
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(find.byType(SingleChildScrollView), findsOneWidget);
    expect(find.text('Kontot kan inte raderas automatiskt'), findsOneWidget);
    expect(
      find.text('Vi hittade något som behöver lösas innan radering.'),
      findsOneWidget,
    );
    expect(
      find.text(
        'Kontot äger innehåll som behöver flyttas eller arkiveras först.',
      ),
      findsOneWidget,
    );
  });

  testWidgets('blocked dialog renders hard blockers and archival notices', (
    tester,
  ) async {
    _setView(tester, const Size(390, 844));
    final repository = _FakeAccountDeletionRepository(
      preflight: _preflight(
        status: AccountDeletionPreflightStatus.blocked,
        canExecute: false,
        hardBlockers: const [
          AccountDeletionBlocker(
            code: 'dependency_requires_governed_handling:app_memberships',
            surface: 'app.memberships',
            severity: 'blocking',
            authority: 'commerce_membership_contract',
            resolution: 'operator_resolution_required',
            message:
                'Du har ett aktivt medlemskap. Avsluta medlemskapet först.',
          ),
        ],
        archivalNotices: const [
          AccountDeletionBlocker(
            code: 'legal_retention_notice:app_payments',
            surface: 'app.payments',
            severity: 'notice',
            authority: 'commerce_membership_contract',
            resolution: 'retained_as_legal_accounting_evidence',
            message:
                'Kvitton och betalningshistorik sparas enligt lag och blockerar inte raderingen.',
          ),
        ],
      ),
    );
    final router = GoRouter(
      initialLocation: RoutePath.home,
      routes: [
        GoRoute(
          path: RoutePath.home,
          builder: (_, _) => const Scaffold(body: AccountDeletionEntry()),
        ),
        GoRoute(
          path: RoutePath.landing,
          name: AppRoute.landing,
          builder: (_, _) => const Scaffold(body: Text('Startsida')),
        ),
      ],
    );
    addTearDown(router.dispose);

    await tester.pumpWidget(_testApp(repository: repository, router: router));
    await tester.tap(find.text('Ta bort konto'));
    await tester.pumpAndSettle();

    expect(
      find.text('Du har ett aktivt medlemskap. Avsluta medlemskapet först.'),
      findsOneWidget,
    );
    expect(
      find.text(
        'Kvitton och betalningshistorik sparas enligt lag och blockerar inte raderingen.',
      ),
      findsOneWidget,
    );
  });

  testWidgets('iPhone landscape confirmation stays bounded and scrollable', (
    tester,
  ) async {
    _setView(tester, const Size(844, 390));
    final repository = _FakeAccountDeletionRepository(
      preflight: _preflight(
        status: AccountDeletionPreflightStatus.eligible,
        canExecute: true,
      ),
    );

    await tester.pumpWidget(_testApp(repository: repository));
    await tester.tap(find.text('Ta bort konto'));
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(find.byType(SingleChildScrollView), findsOneWidget);
    expect(
      find.text('Jag förstår att raderingen är bindande och inte kan ångras.'),
      findsOneWidget,
    );
    expect(find.textContaining('resterande premiumåtkomst'), findsNothing);
    expect(find.text('Bekräfta radering'), findsOneWidget);
  });

  testWidgets('past due billing notice is non-blocking in confirmation flow', (
    tester,
  ) async {
    _setView(tester, const Size(390, 844));
    final repository = _FakeAccountDeletionRepository(
      preflight: _preflight(
        status: AccountDeletionPreflightStatus.eligible,
        canExecute: true,
        archivalNotices: const [
          AccountDeletionBlocker(
            code: 'membership_past_due_billing_retention_notice',
            surface: 'app.memberships',
            severity: 'notice',
            authority: 'commerce_membership_contract',
            resolution:
                'retained_billing_evidence_does_not_block_account_deletion',
            message:
                'Det finns en tidigare obetald debitering kopplad till medlemskapet. Kontot kan fortfarande raderas.',
          ),
        ],
      ),
      executeResult: const AccountDeletionExecuteResult(
        status: AccountDeletionResultStatus.completed,
        requestId: 'request-1',
        targetUserId: 'user-1',
        clearAuth: false,
        route: 'landing',
        replay: false,
      ),
    );
    final router = GoRouter(
      initialLocation: RoutePath.home,
      routes: [
        GoRoute(
          path: RoutePath.home,
          builder: (_, _) => const Scaffold(body: AccountDeletionEntry()),
        ),
        GoRoute(
          path: RoutePath.landing,
          name: AppRoute.landing,
          builder: (_, _) => const Scaffold(body: Text('Startsida')),
        ),
      ],
    );
    addTearDown(router.dispose);

    await tester.pumpWidget(_testApp(repository: repository, router: router));
    await tester.tap(find.text('Ta bort konto'));
    await tester.pumpAndSettle();

    expect(
      find.text(
        'Det finns en tidigare obetald debitering kopplad till medlemskapet. Kontot kan fortfarande raderas.',
      ),
      findsOneWidget,
    );
    expect(find.textContaining('resterande premiumåtkomst'), findsNothing);

    await tester.tap(
      find.text('Jag förstår att raderingen är bindande och inte kan ångras.'),
    );
    await tester.enterText(find.byType(TextField), 'RADERA MITT KONTO');
    await tester.pumpAndSettle();
    await tester.tap(find.text('Bekräfta radering'));
    await tester.pumpAndSettle();

    expect(repository.executeCalls, 1);
    expect(repository.lastPremiumAccessRelinquishAcknowledged, isFalse);
  });

  testWidgets('confirmation requires premium relinquish acknowledgement', (
    tester,
  ) async {
    _setView(tester, const Size(390, 844));
    final repository = _FakeAccountDeletionRepository(
      preflight: _preflight(
        status: AccountDeletionPreflightStatus.eligible,
        canExecute: true,
        requiresPremiumAccessRelinquishAcknowledgement: true,
        temporaryBlockers: const [
          AccountDeletionBlocker(
            code: 'premium_access_relinquish_acknowledgement_required',
            surface: 'app.memberships',
            severity: 'action_required',
            authority: 'commerce_membership_contract',
            resolution: 'acknowledge_immediate_premium_access_relinquish',
            message:
                'Medlemskapet är avslutat men åtkomsten gäller fortfarande. Du kan avstå resterande åtkomst nu.',
          ),
        ],
      ),
      executeResult: const AccountDeletionExecuteResult(
        status: AccountDeletionResultStatus.completed,
        requestId: 'request-1',
        targetUserId: 'user-1',
        clearAuth: false,
        route: 'landing',
        replay: false,
      ),
    );
    final router = GoRouter(
      initialLocation: RoutePath.home,
      routes: [
        GoRoute(
          path: RoutePath.home,
          builder: (_, _) => const Scaffold(body: AccountDeletionEntry()),
        ),
        GoRoute(
          path: RoutePath.landing,
          name: AppRoute.landing,
          builder: (_, _) => const Scaffold(body: Text('Startsida')),
        ),
      ],
    );
    addTearDown(router.dispose);

    await tester.pumpWidget(_testApp(repository: repository, router: router));
    await tester.tap(find.text('Ta bort konto'));
    await tester.pumpAndSettle();
    await tester.tap(
      find.text('Jag förstår att raderingen är bindande och inte kan ångras.'),
    );
    await tester.enterText(find.byType(TextField), 'RADERA MITT KONTO');
    await tester.pumpAndSettle();

    await tester.tap(find.text('Bekräfta radering'));
    await tester.pumpAndSettle();
    expect(repository.executeCalls, 0);

    await tester.tap(
      find.text(
        'Jag förstår att resterande premiumåtkomst avslutas direkt, att raderingen är bindande och att köpt, beviljad, kupongbaserad eller manuell åtkomst som är kopplad till kontot kanske inte kan återställas.',
      ),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('Bekräfta radering'));
    await tester.pumpAndSettle();

    expect(repository.executeCalls, 1);
    expect(repository.lastPremiumAccessRelinquishAcknowledged, isTrue);
  });

  testWidgets('an active membership is explained as closed by the deletion itself', (
    tester,
  ) async {
    _setView(tester, const Size(390, 844));
    const stripeNotice =
        'Din prenumeration avslutas hos betalleverantören som en del av raderingen. Du debiteras inte igen, redan betald tid återbetalas inte och åtkomsten upphör direkt när kontot raderas.';
    final repository = _FakeAccountDeletionRepository(
      preflight: _preflight(
        status: AccountDeletionPreflightStatus.eligible,
        canExecute: true,
        requiresPremiumAccessRelinquishAcknowledgement: true,
        temporaryBlockers: const [
          AccountDeletionBlocker(
            code: 'premium_access_relinquish_acknowledgement_required',
            surface: 'app.memberships',
            severity: 'action_required',
            authority: 'commerce_membership_contract',
            resolution:
                'stop_stripe_renewal_and_acknowledge_immediate_access_relinquish',
            message: stripeNotice,
          ),
        ],
        archivalNotices: const [
          AccountDeletionBlocker(
            code: 'bookkeeping_archive_retention_notice',
            surface: 'commerce_retention',
            severity: 'notice',
            authority: 'commerce_membership_contract',
            resolution: 'retained_in_bookkeeping_archive_keyed_to_tombstone_id',
            message:
                'Det här sparas i bokföringsarkivet enligt bokföringslagen: order, betalningar, fakturaunderlag och betalningslogg. De kopplas till ett anonymt konto-id, inte till ditt namn eller din e-postadress.',
          ),
        ],
        informationalNotices: const [
          AccountDeletionBlocker(
            code: 'personal_data_erasure_notice',
            surface: 'account',
            severity: 'info',
            authority: 'account_deletion_deactivation_contract',
            resolution: 'erased_or_anonymized_by_the_deletion_executor',
            message:
                'Det här tas bort: profil, profilbild, e-postadress, notisinställningar, enheter, inloggningar och marknadsföringssamtycken. Inloggningen stängs och verifieras innan raderingen räknas som klar.',
          ),
        ],
      ),
    );

    await tester.pumpWidget(_testApp(repository: repository));
    await tester.tap(find.text('Ta bort konto'));
    await tester.pumpAndSettle();

    expect(find.text(stripeNotice), findsOneWidget);
    expect(find.textContaining('bokföringsarkivet'), findsOneWidget);
    expect(find.textContaining('Det här tas bort'), findsOneWidget);
    expect(find.text('Avsluta medlemskapet först.'), findsNothing);
    expect(find.text('Bekräfta radering'), findsOneWidget);
  });

  testWidgets(
    'a refused execute shows the backend explanation and keeps the account',
    (tester) async {
      _setView(tester, const Size(390, 844));
      const explanation =
          'Prenumerationen kunde inte avslutas hos betalleverantören, så kontot är oförändrat. Försök igen om en stund eller avsluta prenumerationen under Medlemskap först.';
      final repository = _FakeAccountDeletionRepository(
        preflight: _preflight(
          status: AccountDeletionPreflightStatus.eligible,
          canExecute: true,
        ),
        executeError: ValidationFailure(
          message: explanation,
          code: 'stripe_subscription_cancellation_failed',
        ),
      );
      final router = GoRouter(
        initialLocation: RoutePath.home,
        routes: [
          GoRoute(
            path: RoutePath.home,
            builder: (_, _) => const Scaffold(body: AccountDeletionEntry()),
          ),
          GoRoute(
            path: RoutePath.landing,
            name: AppRoute.landing,
            builder: (_, _) => const Scaffold(body: Text('Startsida')),
          ),
        ],
      );
      addTearDown(router.dispose);

      await tester.pumpWidget(_testApp(repository: repository, router: router));
      await tester.tap(find.text('Ta bort konto'));
      await tester.pumpAndSettle();
      await tester.tap(
        find.text(
          'Jag förstår att raderingen är bindande och inte kan ångras.',
        ),
      );
      await tester.enterText(find.byType(TextField), 'RADERA MITT KONTO');
      await tester.pumpAndSettle();
      await tester.tap(find.text('Bekräfta radering'));
      await tester.pumpAndSettle();

      expect(repository.executeCalls, 1);
      expect(find.text(explanation), findsOneWidget);
      expect(find.text('Raderingen kunde inte förberedas'), findsOneWidget);
      expect(find.text('Startsida'), findsNothing);
    },
  );

  testWidgets(
    'relinquish-required temporary blocker renders actionable confirmation flow',
    (tester) async {
      _setView(tester, const Size(390, 844));
      final repository = _FakeAccountDeletionRepository(
        preflight: _preflight(
          status: AccountDeletionPreflightStatus.blocked,
          canExecute: true,
          requiresPremiumAccessRelinquishAcknowledgement: true,
          temporaryBlockers: const [
            AccountDeletionBlocker(
              code: 'premium_access_relinquish_acknowledgement_required',
              surface: 'app.memberships',
              severity: 'action_required',
              authority: 'commerce_membership_contract',
              resolution: 'acknowledge_immediate_premium_access_relinquish',
              message:
                  'Medlemskapet är avslutat men åtkomsten gäller fortfarande. Du kan avstå resterande åtkomst nu.',
            ),
          ],
          archivalNotices: const [
            AccountDeletionBlocker(
              code: 'billing_history_retained_legal_notice',
              surface: 'commerce_retention',
              severity: 'notice',
              authority: 'commerce_membership_contract',
              resolution: 'retained_as_legal_accounting_evidence',
              message:
                  'Kvitton och betalningshistorik sparas enligt lag och blockerar inte raderingen.',
            ),
          ],
        ),
        executeResult: const AccountDeletionExecuteResult(
          status: AccountDeletionResultStatus.completed,
          requestId: 'request-1',
          targetUserId: 'user-1',
          clearAuth: false,
          route: 'landing',
          replay: false,
        ),
      );
      final router = GoRouter(
        initialLocation: RoutePath.home,
        routes: [
          GoRoute(
            path: RoutePath.home,
            builder: (_, _) => const Scaffold(body: AccountDeletionEntry()),
          ),
          GoRoute(
            path: RoutePath.landing,
            name: AppRoute.landing,
            builder: (_, _) => const Scaffold(body: Text('Startsida')),
          ),
        ],
      );
      addTearDown(router.dispose);
      final irreversibleAcknowledgement =
          'Jag förstår att raderingen är bindande och inte kan ångras.';
      final relinquishAcknowledgement =
          'Jag förstår att resterande premiumåtkomst avslutas direkt, att raderingen är bindande och att köpt, beviljad, kupongbaserad eller manuell åtkomst som är kopplad till kontot kanske inte kan återställas.';

      await tester.pumpWidget(_testApp(repository: repository, router: router));
      await tester.tap(find.text('Ta bort konto'));
      await tester.pumpAndSettle();

      expect(find.text('Kontot kan inte raderas automatiskt'), findsNothing);
      expect(find.text('Bekräfta radering'), findsOneWidget);
      expect(
        find.text(
          'Medlemskapet är avslutat men åtkomsten gäller fortfarande. Du kan avstå resterande åtkomst nu.',
        ),
        findsOneWidget,
      );
      expect(
        find.text(
          'Kvitton och betalningshistorik sparas enligt lag och blockerar inte raderingen.',
        ),
        findsOneWidget,
      );
      expect(find.text(relinquishAcknowledgement), findsOneWidget);

      await tester.ensureVisible(find.text(irreversibleAcknowledgement));
      await tester.pumpAndSettle();
      await tester.tap(find.text(irreversibleAcknowledgement));
      await tester.enterText(find.byType(TextField), 'RADERA MITT KONTO');
      await tester.pumpAndSettle();
      await tester.tap(find.text('Bekräfta radering'));
      await tester.pumpAndSettle();
      expect(repository.executeCalls, 0);

      await tester.ensureVisible(find.text(relinquishAcknowledgement));
      await tester.pumpAndSettle();
      await tester.tap(find.text(relinquishAcknowledgement));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Bekräfta radering'));
      await tester.pumpAndSettle();

      expect(repository.executeCalls, 1);
      expect(repository.lastPremiumAccessRelinquishAcknowledged, isTrue);
    },
  );

  testWidgets('completed execution clears auth and redirects to landing', (
    tester,
  ) async {
    _setView(tester, const Size(390, 844));
    final authRepository = _MockAuthRepository();
    when(() => authRepository.logout()).thenAnswer((_) async {});

    final authObserver = AuthHttpObserver();
    addTearDown(authObserver.dispose);
    final authController = AuthController(authRepository, authObserver)
      ..state = const AuthState(hasStoredToken: true);

    final repository = _FakeAccountDeletionRepository(
      preflight: _preflight(
        status: AccountDeletionPreflightStatus.eligible,
        canExecute: true,
      ),
      executeResult: const AccountDeletionExecuteResult(
        status: AccountDeletionResultStatus.completed,
        requestId: 'request-1',
        targetUserId: 'user-1',
        clearAuth: true,
        route: 'landing',
        replay: false,
      ),
    );

    final router = GoRouter(
      initialLocation: RoutePath.home,
      routes: [
        GoRoute(
          path: RoutePath.home,
          builder: (_, _) => const Scaffold(body: AccountDeletionEntry()),
        ),
        GoRoute(
          path: RoutePath.landing,
          name: AppRoute.landing,
          builder: (_, _) => const Scaffold(body: Text('Startsida')),
        ),
      ],
    );
    addTearDown(router.dispose);

    await tester.pumpWidget(
      _testApp(
        repository: repository,
        authController: authController,
        router: router,
      ),
    );
    await tester.tap(find.text('Ta bort konto'));
    await tester.pumpAndSettle();
    await tester.tap(
      find.text('Jag förstår att raderingen är bindande och inte kan ångras.'),
    );
    await tester.enterText(find.byType(TextField), 'RADERA MITT KONTO');
    await tester.pumpAndSettle();
    await tester.tap(find.text('Bekräfta radering'));
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(router.routeInformationProvider.value.uri.path, RoutePath.landing);
    expect(authController.state, const AuthState());
    verify(() => authRepository.logout()).called(1);
  });
}

Widget _testApp({
  required AccountDeletionRepository repository,
  AuthController? authController,
  GoRouter? router,
}) {
  final child = router == null
      ? const MaterialApp(home: Scaffold(body: AccountDeletionEntry()))
      : MaterialApp.router(routerConfig: router);

  return ProviderScope(
    overrides: [
      appConfigProvider.overrideWithValue(
        const AppConfig(
          apiBaseUrl: 'http://127.0.0.1:8080',
          subscriptionsEnabled: false,
          accountDeletionFrontendEnabled: true,
        ),
      ),
      accountDeletionRepositoryProvider.overrideWithValue(repository),
      if (authController != null)
        authControllerProvider.overrideWith((ref) => authController),
    ],
    child: child,
  );
}

void _setView(WidgetTester tester, Size size) {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(() {
    tester.view.resetPhysicalSize();
    tester.view.resetDevicePixelRatio();
  });
}

const _digest =
    'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';

AccountDeletionPreflight _preflight({
  required AccountDeletionPreflightStatus status,
  required bool canExecute,
  List<AccountDeletionBlocker> blockers = const [],
  List<AccountDeletionBlocker> hardBlockers = const [],
  List<AccountDeletionBlocker> temporaryBlockers = const [],
  List<AccountDeletionBlocker> archivalNotices = const [],
  List<AccountDeletionBlocker> informationalNotices = const [],
  bool requiresPremiumAccessRelinquishAcknowledgement = false,
  bool requiresReauthentication = false,
}) {
  final canonicalHardBlockers = hardBlockers.isEmpty ? blockers : hardBlockers;
  return AccountDeletionPreflight(
    status: status,
    canExecute: canExecute,
    preflightDigest: _digest,
    generatedAt: DateTime.utc(2026, 5, 19, 8),
    subjectState: 'active',
    blockers: canonicalHardBlockers,
    hardBlockers: canonicalHardBlockers,
    temporaryBlockers: temporaryBlockers,
    archivalNotices: archivalNotices,
    informationalNotices: informationalNotices,
    requiresPremiumAccessRelinquishAcknowledgement:
        requiresPremiumAccessRelinquishAcknowledgement,
    executionEnabled: canExecute,
    requiresReauthentication: requiresReauthentication,
    executionBlockers: canExecute ? const [] : const ['executor_disabled'],
  );
}

class _FakeAccountDeletionRepository implements AccountDeletionRepository {
  _FakeAccountDeletionRepository({
    required AccountDeletionPreflight preflight,
    this.executeResult,
    this.executeError,
  }) : _preflight = preflight;

  final AccountDeletionPreflight _preflight;
  final AccountDeletionExecuteResult? executeResult;
  final Object? executeError;
  int executeCalls = 0;
  bool? lastPremiumAccessRelinquishAcknowledged;

  @override
  Future<AccountDeletionPreflight> preflight() async => _preflight;

  @override
  Future<AccountDeletionExecuteResult> execute({
    required String preflightDigest,
    required bool premiumAccessRelinquishAcknowledged,
    String? password,
  }) async {
    executeCalls += 1;
    lastPremiumAccessRelinquishAcknowledged =
        premiumAccessRelinquishAcknowledged;
    final error = executeError;
    if (error != null) {
      throw error;
    }
    final result = executeResult;
    if (result == null) {
      throw StateError('No execute result configured for test');
    }
    return result;
  }
}

class _MockAuthRepository extends Mock implements AuthRepository {}
