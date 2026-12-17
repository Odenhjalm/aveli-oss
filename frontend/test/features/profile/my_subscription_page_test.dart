import 'dart:async';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/payments/application/billing_providers.dart';
import 'package:aveli/features/payments/data/billing_api.dart';
import 'package:aveli/features/profile/presentation/my_subscription_page.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';

const _transparentPng = <int>[
  0x89,
  0x50,
  0x4E,
  0x47,
  0x0D,
  0x0A,
  0x1A,
  0x0A,
  0x00,
  0x00,
  0x00,
  0x0D,
  0x49,
  0x48,
  0x44,
  0x52,
  0x00,
  0x00,
  0x00,
  0x01,
  0x00,
  0x00,
  0x00,
  0x01,
  0x08,
  0x06,
  0x00,
  0x00,
  0x00,
  0x1F,
  0x15,
  0xC4,
  0x89,
  0x00,
  0x00,
  0x00,
  0x0A,
  0x49,
  0x44,
  0x41,
  0x54,
  0x78,
  0x9C,
  0x63,
  0x00,
  0x01,
  0x00,
  0x00,
  0x05,
  0x00,
  0x01,
  0x0D,
  0x0A,
  0x2D,
  0xB4,
  0x00,
  0x00,
  0x00,
  0x00,
  0x49,
  0x45,
  0x4E,
  0x44,
  0xAE,
  0x42,
  0x60,
  0x82,
];

final _activeStripeMembership = EntryMembership(
  isActive: true,
  lifecycleState: EntryMembershipLifecycleState.active,
  futureBillingState: EntryMembershipFutureBillingState.renews,
  status: 'active',
  source: 'purchase',
  expiresAt: DateTime.utc(2026, 3, 3),
  lastRenewedAt: DateTime.utc(2026, 2, 3),
  nextBillingAt: DateTime.utc(2026, 3, 3),
  accessEndsAt: DateTime.utc(2026, 3, 3),
  provider: 'stripe',
  providerSubscriptionId: 'sub_active',
  canCancelAtPeriodEnd: true,
);

final _pastDueStripeMembership = EntryMembership(
  isActive: false,
  lifecycleState: EntryMembershipLifecycleState.pastDue,
  futureBillingState: EntryMembershipFutureBillingState.paymentProblem,
  status: 'past_due',
  source: 'purchase',
  expiresAt: DateTime.utc(2026, 3, 3),
  accessEndsAt: DateTime.utc(2026, 3, 3),
  provider: 'stripe',
  providerSubscriptionId: 'sub_past_due',
);

const _providerlessStripeMembership = EntryMembership(
  isActive: true,
  lifecycleState: EntryMembershipLifecycleState.active,
  futureBillingState: EntryMembershipFutureBillingState.renews,
  status: 'active',
  source: 'purchase',
  providerSubscriptionId: 'sub_synthetic0eb6166',
  canCancelAtPeriodEnd: true,
);

const _storeKitMembership = EntryMembership(
  isActive: true,
  lifecycleState: EntryMembershipLifecycleState.active,
  futureBillingState: EntryMembershipFutureBillingState.unknown,
  status: 'active',
  source: 'purchase',
  provider: 'apple_iap',
  providerSubscriptionId: 'apple-subscription',
);

const _googleMembership = EntryMembership(
  isActive: true,
  lifecycleState: EntryMembershipLifecycleState.active,
  futureBillingState: EntryMembershipFutureBillingState.unknown,
  status: 'active',
  source: 'purchase',
  provider: 'google_play_billing',
  providerSubscriptionId: 'google-subscription',
);

final _expiredMembership = EntryMembership(
  isActive: false,
  lifecycleState: EntryMembershipLifecycleState.expired,
  futureBillingState: EntryMembershipFutureBillingState.none,
  status: 'expired',
  source: 'purchase',
  expiresAt: DateTime.utc(2099, 6, 1),
  lastRenewedAt: DateTime.utc(2099, 5, 1),
  provider: 'stripe',
  providerSubscriptionId: 'sub_expired',
  canPurchase: true,
);

const _freeMembership = EntryMembership(
  isActive: true,
  lifecycleState: EntryMembershipLifecycleState.active,
  futureBillingState: EntryMembershipFutureBillingState.none,
  status: 'active',
  source: 'free',
  canPurchase: true,
);

const _noMembership = EntryMembership(
  isActive: false,
  lifecycleState: EntryMembershipLifecycleState.none,
  futureBillingState: EntryMembershipFutureBillingState.none,
  canPurchase: true,
);

final _canceledStripeMembership = EntryMembership(
  isActive: true,
  lifecycleState: EntryMembershipLifecycleState.canceledActiveUntilExpiry,
  futureBillingState: EntryMembershipFutureBillingState.noMoreBilling,
  status: 'canceled',
  source: 'purchase',
  expiresAt: DateTime.utc(2099, 6, 1),
  accessEndsAt: DateTime.utc(2099, 6, 1),
  canceledAt: DateTime.utc(2099, 5, 1),
  provider: 'stripe',
  providerSubscriptionId: 'sub_canceled',
  canReactivate: true,
);

final _pendingCancelMembership = EntryMembership(
  isActive: true,
  lifecycleState: EntryMembershipLifecycleState.active,
  futureBillingState: EntryMembershipFutureBillingState.noMoreBilling,
  status: 'active',
  source: 'purchase',
  expiresAt: DateTime.utc(2026, 3, 3),
  accessEndsAt: DateTime.utc(2026, 3, 3),
  cancelRequestState:
      EntryMembershipCancelRequestState.pendingProviderConfirmation,
  cancelRequestedAt: DateTime.utc(2026, 2, 10, 12),
  cancelEffectiveAt: DateTime.utc(2026, 3, 3),
  provider: 'stripe',
  providerSubscriptionId: 'sub_active',
  canReactivate: true,
);

EntryState _entryState({EntryMembership? membership}) {
  final membershipActive = membership?.isActive ?? false;
  return EntryState(
    canEnterApp: membershipActive,
    onboardingState: 'completed',
    onboardingCompleted: true,
    membershipActive: membershipActive,
    needsOnboarding: false,
    needsPayment: !membershipActive,
    role: 'learner',
    membership: membership,
  );
}

const _testRenderInputs = AppRenderInputs(
  brand: BrandRenderInputs(
    logo: BrandLogoRenderInput(resolvedUrl: 'https://assets.test/logo.png'),
  ),
  ui: UiRenderInputs(
    backgrounds: UiBackgroundRenderInputs(
      defaultBackground: UiBackgroundRenderInput(
        resolvedUrl: 'https://assets.test/background.jpg',
      ),
      lesson: UiBackgroundRenderInput(
        resolvedUrl: 'https://assets.test/lesson.jpg',
      ),
      observatory: UiBackgroundRenderInput(
        resolvedUrl: 'https://assets.test/observatory.jpg',
      ),
    ),
  ),
);

class _FakeTokenStorage implements TokenStorage {
  @override
  Future<void> clear({int? expectedSessionRevision}) async {}

  @override
  Future<String?> readAccessToken() async => 'access-token';

  @override
  Future<String?> readRefreshToken() async => 'refresh-token';

  @override
  Future<void> saveTokens({
    required String accessToken,
    required String refreshToken,
    bool Function()? shouldAcceptSession,
    int? expectedSessionRevision,
  }) async {}

  @override
  Future<void> updateAccessToken(String accessToken) async {}
}

ApiClient _unusedClient() =>
    ApiClient(baseUrl: 'http://localhost', tokenStorage: _FakeTokenStorage());

class _FakeBillingApi extends BillingApi {
  _FakeBillingApi({
    this.failure,
    this.gate,
    this.cancelResult = const SubscriptionCancelResult(
      message:
          'Avslutningen är mottagen. Du behåller åtkomsten till periodens slut och debiteras inte igen.',
      provider: 'stripe',
      subscriptionId: 'sub_active',
      cancelAtPeriodEnd: true,
    ),
  }) : super(_unusedClient());

  final Object? failure;
  final Completer<void>? gate;
  final SubscriptionCancelResult cancelResult;
  int cancelCalls = 0;
  int storeKitCancelCalls = 0;
  int googlePlayCancelCalls = 0;

  @override
  Future<SubscriptionCancelResult> cancelSubscription() async {
    cancelCalls += 1;
    if (gate != null) {
      await gate!.future;
    }
    final failure = this.failure;
    if (failure != null) {
      throw failure;
    }
    return cancelResult;
  }

  @override
  Future<SubscriptionCancelResult> submitStoreKitCancelIntent() async {
    storeKitCancelCalls += 1;
    return const SubscriptionCancelResult(message: 'App Store-vägledning.');
  }

  @override
  Future<SubscriptionCancelResult> submitGooglePlayCancelIntent() async {
    googlePlayCancelCalls += 1;
    return const SubscriptionCancelResult(message: 'Google Play-vägledning.');
  }
}

class _FakeAuthController extends AuthController {
  _FakeAuthController({
    this.refreshFailure,
    EntryState? entryState,
    List<EntryState>? refreshEntryStates,
  }) : _entryStateValue =
           entryState ?? _entryState(membership: _activeStripeMembership),
       _refreshEntryStates = [...?refreshEntryStates],
       super(
         AuthRepository(_unusedClient(), _FakeTokenStorage()),
         AuthHttpObserver(),
       ) {
    state = AuthState(entryState: _entryStateValue, hasStoredToken: true);
  }

  final Object? refreshFailure;
  final EntryState _entryStateValue;
  final List<EntryState> _refreshEntryStates;
  int refreshEntryStateCalls = 0;

  @override
  Future<void> loadSession({bool hydrateProfile = true}) async {}

  @override
  Future<EntryState?> refreshEntryState() async {
    refreshEntryStateCalls += 1;
    final refreshFailure = this.refreshFailure;
    if (refreshFailure != null) {
      throw refreshFailure;
    }
    final nextState = _refreshEntryStates.isNotEmpty
        ? _refreshEntryStates.removeAt(0)
        : _entryStateValue;
    state = AuthState(entryState: nextState, hasStoredToken: true);
    return nextState;
  }
}

Future<void> _pumpSubscriptionPage(
  WidgetTester tester, {
  required _FakeBillingApi billingApi,
  required _FakeAuthController authController,
  Size size = const Size(390, 844),
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);

  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'http://localhost',
            subscriptionsEnabled: false,
          ),
        ),
        billingApiProvider.overrideWithValue(billingApi),
        authControllerProvider.overrideWith((ref) => authController),
        appRenderInputsProvider.overrideWith((ref) async => _testRenderInputs),
      ],
      child: const MaterialApp(home: MySubscriptionPage()),
    ),
  );
  await tester.pump();
}

Future<void> _confirmCancellation(WidgetTester tester) async {
  final pageButton = find.text('Avsluta vid periodens slut').last;
  await tester.ensureVisible(pageButton);
  await tester.tap(pageButton);
  await tester.pumpAndSettle();

  await tester.tap(find.text('Avsluta vid periodens slut').last);
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 300));
}

Future<void> _confirmGuidance(WidgetTester tester, String cta) async {
  final pageButton = find.text(cta).last;
  await tester.ensureVisible(pageButton);
  await tester.tap(pageButton);
  await tester.pumpAndSettle();

  await tester.tap(find.text('Visa vägledning').last);
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 300));
  await tester.pumpAndSettle();
}

void main() {
  late HttpOverrides? previousHttpOverrides;

  setUpAll(() {
    previousHttpOverrides = HttpOverrides.current;
    HttpOverrides.global = _TestImageHttpOverrides();
  });

  tearDownAll(() {
    HttpOverrides.global = previousHttpOverrides;
  });

  testWidgets('active membership renders backend renewal and expiry dates', (
    tester,
  ) async {
    final billingApi = _FakeBillingApi();
    final authController = _FakeAuthController(
      entryState: _entryState(membership: _activeStripeMembership),
    );

    await _pumpSubscriptionPage(
      tester,
      billingApi: billingApi,
      authController: authController,
    );

    expect(find.text('Aktivt medlemskap'), findsOneWidget);
    expect(
      find.text('Ditt medlemskap är aktivt och förnyas automatiskt.'),
      findsOneWidget,
    );
    expect(find.text('Senast förnyad 2026-02-03'), findsOneWidget);
    expect(find.text('Aktiv till 2026-03-03'), findsOneWidget);
    expect(find.text('Nästa debitering 2026-03-03'), findsOneWidget);
    expect(find.text('Avsluta vid periodens slut'), findsWidgets);
    expect(find.text('Återaktivera medlemskap'), findsNothing);
    expect(find.text('Teckna medlemskap'), findsNothing);
  });

  testWidgets('shows the same Stockholm billing date as the receipt', (
    tester,
  ) async {
    final membership = EntryMembership.fromJson({
      ..._activeStripeMembership.toJson(),
      'next_billing_at': '2028-01-10T23:30:00Z',
      'next_billing_display': '11 januari 2028',
    });
    await _pumpSubscriptionPage(
      tester,
      billingApi: _FakeBillingApi(),
      authController: _FakeAuthController(
        entryState: _entryState(membership: membership),
      ),
    );

    expect(find.text('Nästa debitering 11 januari 2028'), findsOneWidget);
    expect(membership.toJson()['next_billing_display'], '11 januari 2028');
  });

  testWidgets('confirmed cancellation calls backend then refreshes entry state', (
    tester,
  ) async {
    final billingApi = _FakeBillingApi();
    final authController = _FakeAuthController();

    await _pumpSubscriptionPage(
      tester,
      billingApi: billingApi,
      authController: authController,
    );
    await _confirmCancellation(tester);

    expect(billingApi.cancelCalls, 1);
    expect(authController.refreshEntryStateCalls, 2);
    expect(
      find.text(
        'Avslutningen är mottagen. Du behåller åtkomsten till periodens slut och debiteras inte igen.',
      ),
      findsOneWidget,
    );
  });

  testWidgets(
    'verified pending Stripe cancellation shows reactivation without cancel action',
    (tester) async {
      final billingApi = _FakeBillingApi();
      final authController = _FakeAuthController(
        refreshEntryStates: [
          _entryState(membership: _activeStripeMembership),
          _entryState(membership: _pendingCancelMembership),
        ],
      );

      await _pumpSubscriptionPage(
        tester,
        billingApi: billingApi,
        authController: authController,
      );
      await _confirmCancellation(tester);
      await tester.pumpAndSettle();

      expect(billingApi.cancelCalls, 1);
      expect(authController.refreshEntryStateCalls, 2);
      expect(find.text('Avslutning skickad'), findsOneWidget);
      expect(
        find.text(
          'Avslutningen är mottagen. Ingen ytterligare debitering kommer att ske. Du har fortsatt åtkomst till medlemsperiodens slut. Statusen uppdateras automatiskt.',
        ),
        findsOneWidget,
      );
      expect(
        find.textContaining('Ingen ytterligare debitering kommer att ske'),
        findsOneWidget,
      );
      expect(
        find.textContaining('Statusen uppdateras automatiskt'),
        findsOneWidget,
      );
      expect(find.text('Medlemsperiod till 2026-03-03'), findsOneWidget);
      expect(find.text('Återaktivera medlemskap'), findsOneWidget);
      expect(find.text('Avsluta vid periodens slut'), findsNothing);
    },
  );

  testWidgets('cancellation failure keeps auth stable and skips refresh', (
    tester,
  ) async {
    final billingApi = _FakeBillingApi(
      failure: UnexpectedFailure(message: 'Kunde inte avsluta abonnemanget.'),
    );
    final authController = _FakeAuthController();

    await _pumpSubscriptionPage(
      tester,
      billingApi: billingApi,
      authController: authController,
    );
    await _confirmCancellation(tester);

    expect(billingApi.cancelCalls, 1);
    expect(authController.refreshEntryStateCalls, 1);
    expect(find.text('Kunde inte avsluta abonnemanget.'), findsOneWidget);
  });

  testWidgets(
    'refresh failure after submitted cancellation does not infer state',
    (tester) async {
      final billingApi = _FakeBillingApi();
      final authController = _FakeAuthController(
        refreshFailure: UnexpectedFailure(message: 'Kunde inte uppdatera.'),
      );

      await _pumpSubscriptionPage(
        tester,
        billingApi: billingApi,
        authController: authController,
      );
      await _confirmCancellation(tester);

      expect(billingApi.cancelCalls, 1);
      expect(authController.refreshEntryStateCalls, 2);
      expect(
        find.text(
          'Avslutningen skickades, men medlemsstatusen kunde inte hämtas. Försök igen om en stund.',
        ),
        findsOneWidget,
      );
    },
  );

  testWidgets('in-flight cancellation blocks duplicate actions', (
    tester,
  ) async {
    final gate = Completer<void>();
    final billingApi = _FakeBillingApi(gate: gate);
    final authController = _FakeAuthController();

    await _pumpSubscriptionPage(
      tester,
      billingApi: billingApi,
      authController: authController,
    );

    final pageButton = find.text('Avsluta vid periodens slut').last;
    await tester.ensureVisible(pageButton);
    await tester.tap(pageButton);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Avsluta vid periodens slut').last);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(billingApi.cancelCalls, 1);

    await tester.tap(find.text('Avsluta vid periodens slut').last);
    await tester.pump();
    expect(billingApi.cancelCalls, 1);

    gate.complete();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(authController.refreshEntryStateCalls, 2);
  });

  testWidgets('subscription page is safe on narrow iPhone layouts', (
    tester,
  ) async {
    for (final size in const [Size(390, 844), Size(375, 667)]) {
      final billingApi = _FakeBillingApi();
      final authController = _FakeAuthController();

      await _pumpSubscriptionPage(
        tester,
        billingApi: billingApi,
        authController: authController,
        size: size,
      );

      expect(find.text('Avsluta vid periodens slut'), findsWidgets);
      expect(tester.takeException(), isNull);
    }
  });

  testWidgets(
    'past due Stripe membership shows payment action without cancel CTA',
    (tester) async {
      final billingApi = _FakeBillingApi();
      final authController = _FakeAuthController(
        entryState: _entryState(membership: _pastDueStripeMembership),
      );

      await _pumpSubscriptionPage(
        tester,
        billingApi: billingApi,
        authController: authController,
      );

      expect(find.text('Avsluta vid periodens slut'), findsNothing);
      expect(find.text('Problem med betalningen'), findsOneWidget);
      expect(
        find.text(
          'Vi kunde inte genomföra den senaste betalningen. Uppdatera betalningen för att behålla åtkomsten.',
        ),
        findsOneWidget,
      );
      expect(find.text('Aktiv till 2026-03-03'), findsOneWidget);
      expect(find.text('Åtgärda betalning'), findsOneWidget);

      expect(billingApi.cancelCalls, 0);
    },
  );

  testWidgets('canonical Stripe subscription id avoids support-only fallback', (
    tester,
  ) async {
    final billingApi = _FakeBillingApi(
      cancelResult: const SubscriptionCancelResult(
        message: 'Begäran registrerades.',
        provider: 'stripe',
        subscriptionId: 'sub_synthetic0eb6166',
        cancelAtPeriodEnd: true,
      ),
    );
    final authController = _FakeAuthController(
      entryState: _entryState(membership: _providerlessStripeMembership),
    );

    await _pumpSubscriptionPage(
      tester,
      billingApi: billingApi,
      authController: authController,
    );

    expect(find.text('Avsluta vid periodens slut'), findsWidgets);
    expect(find.text('Medlemskapet kräver support'), findsNothing);
    await _confirmCancellation(tester);

    expect(billingApi.cancelCalls, 1);
  });

  testWidgets(
    'canceled current-period membership renders terminal state without cancel action',
    (tester) async {
      final billingApi = _FakeBillingApi();
      final authController = _FakeAuthController(
        entryState: _entryState(membership: _canceledStripeMembership),
      );

      await _pumpSubscriptionPage(
        tester,
        billingApi: billingApi,
        authController: authController,
      );

      expect(find.text('Medlemskapet avslutas'), findsWidgets);
      expect(
        find.textContaining('Du har fortsatt åtkomst till 2099-06-01'),
        findsWidgets,
      );
      expect(
        find.textContaining('Ingen ytterligare debitering kommer att ske'),
        findsOneWidget,
      );
      expect(find.text('Återaktivera medlemskap'), findsOneWidget);
      expect(find.text('Avsluta vid periodens slut'), findsNothing);
      expect(find.text('Teckna medlemskap'), findsNothing);
      expect(billingApi.cancelCalls, 0);
    },
  );

  testWidgets('expired membership does not expose cancel action', (
    tester,
  ) async {
    final billingApi = _FakeBillingApi();
    final authController = _FakeAuthController(
      entryState: _entryState(membership: _expiredMembership),
    );

    await _pumpSubscriptionPage(
      tester,
      billingApi: billingApi,
      authController: authController,
    );

    expect(find.text('Medlemskapet har avslutats'), findsOneWidget);
    expect(find.text('Teckna medlemskap'), findsOneWidget);
    expect(find.textContaining('Aktiv till'), findsNothing);
    expect(find.textContaining('Löper ut'), findsNothing);
    expect(find.textContaining('2099-06-01'), findsNothing);
    expect(find.text('Avsluta vid periodens slut'), findsNothing);
    expect(find.text('Återaktivera medlemskap'), findsNothing);
    expect(billingApi.cancelCalls, 0);
  });

  testWidgets('no membership renders acquisition state without cancel action', (
    tester,
  ) async {
    final billingApi = _FakeBillingApi();
    final authController = _FakeAuthController(
      entryState: _entryState(membership: _noMembership),
    );

    await _pumpSubscriptionPage(
      tester,
      billingApi: billingApi,
      authController: authController,
    );

    expect(find.text('Inget medlemskap'), findsOneWidget);
    expect(
      find.text(
        'Du har inget aktivt medlemskap. Teckna medlemskap för att få åtkomst till appen.',
      ),
      findsOneWidget,
    );
    expect(find.text('Teckna medlemskap'), findsOneWidget);
    expect(find.text('Avsluta vid periodens slut'), findsNothing);
    expect(find.text('Återaktivera medlemskap'), findsNothing);
    expect(billingApi.cancelCalls, 0);
  });

  testWidgets(
    'A Nyfiken account without a subscription has no cancellation option',
    (tester) async {
      final billingApi = _FakeBillingApi();
      final authController = _FakeAuthController(
        entryState: _entryState(membership: _freeMembership),
      );

      await _pumpSubscriptionPage(
        tester,
        billingApi: billingApi,
        authController: authController,
      );

      expect(find.text('Medlemskap utan kostnad'), findsOneWidget);
      expect(
        find.text(
          'Medlemskapet kostar inget, har inget slutdatum och debiteras aldrig. Det finns ingen prenumeration att avsluta.',
        ),
        findsOneWidget,
      );
      expect(find.text('Uppgradera medlemskapet'), findsOneWidget);
      expect(find.text('Aktivt medlemskap'), findsNothing);
      expect(find.text('Avsluta vid periodens slut'), findsNothing);
      expect(find.text('Teckna medlemskap'), findsNothing);
      expect(
        find.textContaining('kan inte avslutas automatiskt'),
        findsNothing,
      );
      expect(billingApi.cancelCalls, 0);
    },
  );

  testWidgets(
    'The cancellation dialog explains the period end and Nyfiken before confirmation',
    (tester) async {
      final billingApi = _FakeBillingApi();
      final authController = _FakeAuthController(
        entryState: _entryState(membership: _activeStripeMembership),
      );

      await _pumpSubscriptionPage(
        tester,
        billingApi: billingApi,
        authController: authController,
      );

      final pageButton = find.text('Avsluta vid periodens slut').last;
      await tester.ensureVisible(pageButton);
      await tester.tap(pageButton);
      await tester.pumpAndSettle();

      expect(find.text('Avsluta medlemskapet?'), findsOneWidget);
      expect(
        find.text(
          'Du behåller åtkomsten till 2026-03-03. Efter det förnyas medlemskapet inte igen och du debiteras inte mer. När den betalda perioden är slut får du välja att fortsätta som Nyfiken utan kostnad.',
        ),
        findsOneWidget,
      );

      await tester.tap(find.text('Avbryt'));
      await tester.pumpAndSettle();

      expect(billingApi.cancelCalls, 0);
      expect(authController.refreshEntryStateCalls, 1);
    },
  );

  testWidgets(
    'A cancelled membership explains what happens at the end of the period',
    (tester) async {
      final billingApi = _FakeBillingApi();
      await _pumpSubscriptionPage(
        tester,
        billingApi: billingApi,
        authController: _FakeAuthController(
          entryState: _entryState(membership: _canceledStripeMembership),
        ),
      );

      expect(
        find.textContaining(
          'När den betalda perioden är slut får du välja att fortsätta som Nyfiken utan kostnad.',
        ),
        findsOneWidget,
      );
      expect(billingApi.cancelCalls, 0);
    },
  );

  testWidgets('StoreKit guidance intent remains guidance-only', (tester) async {
    final billingApi = _FakeBillingApi();
    await _pumpSubscriptionPage(
      tester,
      billingApi: billingApi,
      authController: _FakeAuthController(
        entryState: _entryState(membership: _storeKitMembership),
      ),
    );

    await _confirmGuidance(tester, 'Visa App Store-vägledning');

    expect(billingApi.storeKitCancelCalls, 1);
    expect(billingApi.cancelCalls, 0);
  });

  testWidgets('Google Play guidance intent remains guidance-only', (
    tester,
  ) async {
    final billingApi = _FakeBillingApi();
    await _pumpSubscriptionPage(
      tester,
      billingApi: billingApi,
      authController: _FakeAuthController(
        entryState: _entryState(membership: _googleMembership),
      ),
    );

    await _confirmGuidance(tester, 'Visa Google Play-vägledning');

    expect(billingApi.googlePlayCancelCalls, 1);
    expect(billingApi.cancelCalls, 0);
  });

  test('subscription page has no local non-authoritative cancel state', () {
    final source = File(
      'lib/features/profile/presentation/my_subscription_page.dart',
    ).readAsStringSync();

    expect(source, isNot(contains('_submittedStripeCancelResult')));
    expect(source, isNot(contains('_submittedStripeIntentApplies')));
    expect(source, isNot(contains('Uppdatera medlemskap')));
    expect(source, isNot(contains('DateTime.now')));
    expect(source, isNot(contains('isAfter(')));
    expect(source, isNot(contains('isBefore(')));
    expect(source, isNot(contains('backend-projektion')));
    expect(source, isNot(contains('backend-auktoritet')));
    expect(source, isNot(contains('provider-bekräftelse')));
    expect(source, isNot(contains('serverstyrd')));
    expect(source.toLowerCase(), isNot(contains('webhook')));
    expect(source.toLowerCase(), isNot(contains('reconciliation')));
  });
}

final Uint8List _transparentImageBytes = Uint8List.fromList(_transparentPng);

class _TestImageHttpOverrides extends HttpOverrides {
  @override
  HttpClient createHttpClient(SecurityContext? context) => _TestHttpClient();
}

class _TestHttpClient implements HttpClient {
  @override
  bool autoUncompress = true;

  @override
  Duration idleTimeout = const Duration(seconds: 15);

  @override
  Duration? connectionTimeout;

  @override
  int? maxConnectionsPerHost;

  @override
  String? userAgent;

  @override
  Future<HttpClientRequest> getUrl(Uri url) async => _TestHttpClientRequest();

  @override
  void close({bool force = false}) {}

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _TestHttpClientRequest implements HttpClientRequest {
  @override
  Future<HttpClientResponse> close() async => _TestHttpClientResponse();

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _TestHttpClientResponse extends Stream<List<int>>
    implements HttpClientResponse {
  @override
  int get statusCode => HttpStatus.ok;

  @override
  int get contentLength => _transparentImageBytes.length;

  @override
  bool get persistentConnection => false;

  @override
  String get reasonPhrase => 'OK';

  @override
  HttpHeaders get headers => _TestHttpHeaders();

  @override
  X509Certificate? get certificate => null;

  @override
  HttpClientResponseCompressionState get compressionState =>
      HttpClientResponseCompressionState.notCompressed;

  @override
  List<Cookie> get cookies => const [];

  @override
  Future<Socket> detachSocket() => throw UnimplementedError();

  @override
  StreamSubscription<List<int>> listen(
    void Function(List<int> event)? onData, {
    Function? onError,
    void Function()? onDone,
    bool? cancelOnError,
  }) {
    return Stream<List<int>>.value(_transparentImageBytes).listen(
      onData,
      onError: onError,
      onDone: onDone,
      cancelOnError: cancelOnError,
    );
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _TestHttpHeaders implements HttpHeaders {
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}
