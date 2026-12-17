import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:mocktail/mocktail.dart';
import 'package:webview_flutter_platform_interface/webview_flutter_platform_interface.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/config/beta_flags.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/env/env_state.dart';
import 'package:aveli/core/routing/app_router.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/acquisition/data/acquisition_repository.dart';
import 'package:aveli/features/payments/presentation/embedded_membership_checkout_surface.dart';
import 'package:aveli/features/payments/presentation/subscribe_screen.dart';
import 'package:aveli/features/paywall/application/checkout_flow.dart';
import 'package:aveli/features/paywall/application/membership_upgrade_offers.dart';
import 'package:aveli/features/paywall/data/checkout_api.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';

import '../features/widget_screenshots/iphone_widget_screenshot_test_helpers.dart'
    show TestWebViewPlatform, TestPlatformWebViewController;

class _Repository extends Mock implements AuthRepository {}

class _Checkout extends Mock implements CheckoutApi {}

class _Acquisition extends Mock implements AcquisitionRepository {}

class _Auth extends AuthController {
  _Auth(this.observer, EntryState entry) : super(_Repository(), observer) {
    state = AuthState(entryState: entry, hasStoredToken: true);
  }
  final AuthHttpObserver observer;
  final List<Completer<EntryState?>> reads = [];

  @override
  Future<EntryState?> refreshEntryState() {
    final read = Completer<EntryState?>();
    reads.add(read);
    return read.future;
  }

  @override
  void dispose() {
    observer.dispose();
    super.dispose();
  }
}

class _WebView extends TestWebViewPlatform {
  @override
  PlatformWebViewController createPlatformWebViewController(
    PlatformWebViewControllerCreationParams params,
  ) => _Controller(params);
}

class _Controller extends TestPlatformWebViewController {
  _Controller(super.params);
  @override
  Future<void> setBackgroundColor(Color color) async {}
  @override
  Future<void> loadHtmlString(String html, {String? baseUrl}) async {}
}

class _Gm6ElectionApi extends Mock implements ApiClient {}

final _gm6Unpaid = EntryState.fromJson({
  'can_enter_app': false,
  'onboarding_state': 'completed',
  'onboarding_completed': true,
  'membership_active': false,
  'needs_onboarding': false,
  'needs_payment': true,
  'needs_tier_election': false,
  'role': 'learner',
  'membership': {'is_active': false, 'lifecycle_state': 'none'},
});

EntryState _gm6Active(String source) => EntryState.fromJson({
  ..._gm6Unpaid.toJson(),
  'can_enter_app': true,
  'membership_active': true,
  'needs_payment': false,
  'membership': {
    'is_active': true,
    'lifecycle_state': 'active',
    'status': 'active',
    'source': source,
    'can_purchase': source == 'free',
  },
});

class _Gm6PublishingAuth extends AuthController {
  _Gm6PublishingAuth(this.observer, {EntryState? initialEntry})
    : super(_Repository(), observer) {
    state = AuthState(
      entryState: initialEntry ?? _gm6Unpaid,
      hasStoredToken: true,
    );
  }

  final AuthHttpObserver observer;
  final List<Completer<EntryState?>> reads = [];
  final List<Completer<EntryState?>> sessionLoads = [];
  final List<EntryState> published = [];

  @override
  Future<EntryState?> refreshEntryState() async {
    final read = Completer<EntryState?>();
    reads.add(read);
    final entry = await read.future;
    if (!mounted) return null;
    if (entry != null) {
      state = state.copyWith(entryState: entry, error: null);
      published.add(entry);
    }
    return entry;
  }

  @override
  Future<void> loadSession({bool hydrateProfile = true}) async {
    final read = Completer<EntryState?>();
    sessionLoads.add(read);
    final entry = await read.future;
    if (!mounted || entry == null) return;
    state = state.copyWith(entryState: entry, error: null);
    published.add(entry);
  }

  @override
  void dispose() {
    observer.dispose();
    super.dispose();
  }
}

class _Gm6Harness {
  _Gm6Harness({required this.tester, required this.router, required this.auth});

  final WidgetTester tester;
  final GoRouter router;
  final _Gm6PublishingAuth auth;
  final List<Completer<Map<String, dynamic>>> elections = [];
  final List<Completer<CheckoutResolution>> resolutions = [];
  final List<({String sessionId, String? orderId})> resolutionIdentities = [];
  final List<String> recoveryIntervals = [];
  final List<Completer<MembershipCheckoutRecovery>> recoveryReads = [];
  final List<String> checkoutCreationIntervals = [];
  late ProviderContainer container;
  late VoidCallback initialStart;
  late ValueChanged<Uri> checkoutRedirect;

  Future<void> showCheckout() async {
    await tester.tap(find.text('Månadsmedlemskap'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    checkoutRedirect = tester
        .widget<EmbeddedMembershipCheckoutSurface>(
          find.byType(EmbeddedMembershipCheckoutSurface),
        )
        .onCheckoutRedirect;
  }

  VoidCallback retryCallback() => tester
      .widget<FilledButton>(
        find.widgetWithText(FilledButton, 'Kontrollera igen'),
      )
      .onPressed!;

  Future<void> retryRecovery() async {
    final retry = find.text('Kontrollera igen');
    await tester.ensureVisible(retry);
    await tester.tap(retry);
    await tester.pump();
  }

  Future<void> completeRecovery(
    int index,
    MembershipCheckoutRecovery recovery,
  ) async {
    expect(recoveryReads, hasLength(index + 1));
    recoveryReads[index].complete(recovery);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
  }

  Future<void> expectRetryIdle() async {
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.text('Kontrollera igen'), findsOneWidget);
    expect(find.byType(CircularProgressIndicator), findsNothing);
    expect(find.byType(EmbeddedMembershipCheckoutSurface), findsNothing);
    expect(checkoutCreationIntervals, isEmpty);
    expectAtCheckout();
  }

  int get accountReadCount => auth.reads.length + auth.sessionLoads.length;

  Future<void> completeCancelAccountRead(EntryState entry) async {
    expect(accountReadCount, 1);
    final read = auth.sessionLoads.isNotEmpty
        ? auth.sessionLoads.single
        : auth.reads.single;
    read.complete(entry);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
  }

  Future<void> beginPaidConfirmation() async {
    await tester.tap(find.text('Månadsmedlemskap'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    final embedded = tester.widget<EmbeddedMembershipCheckoutSurface>(
      find.byType(EmbeddedMembershipCheckoutSurface),
    );
    checkoutRedirect = embedded.onCheckoutRedirect;
    checkoutRedirect(
      Uri.parse('aveliapp://success?session_id=gm6-session&order_id=gm6-order'),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    expect(resolutions, hasLength(1));
    expect(find.text('Bekräftar medlemskapet'), findsOneWidget);
  }

  Future<void> chooseFree() async {
    final choice = find.text('Fortsätt utan kostnad');
    await tester.ensureVisible(choice);
    await tester.tap(choice);
    await tester.pump();
    expect(elections, hasLength(1));
  }

  Future<void> failElection() async {
    elections.single.completeError(
      StateError('GM6 synthetic transport failure'),
    );
    await tester.pump();
  }

  Future<void> completeEntry(int index, EntryState entry) async {
    expect(auth.reads, hasLength(index + 1));
    auth.reads[index].complete(entry);
    await tester.pump();
  }

  Future<void> resolveCheckout(int index) async {
    expect(resolutions, hasLength(index + 1));
    resolutions[index].complete(
      CheckoutResolution(
        status: CheckoutResolutionStatus.resolved,
        sessionId: 'gm6-session',
        orderId: 'gm6-order',
        entryStateRefreshRequired: true,
      ),
    );
    await tester.pump();
  }

  void expectAtCheckout() {
    expect(
      router.routeInformationProvider.value.uri.path,
      RoutePath.checkoutMembership,
    );
  }

  Future<void> expectAtHome() async {
    await tester.pumpAndSettle();
    await tester.pump(const Duration(milliseconds: 1500));
    expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
    expect(find.text('GM6 backend-confirmed entry'), findsOneWidget);
  }
}

Future<_Gm6Harness> _pumpGm6Checkout(
  WidgetTester tester, {
  bool entryStatePolling = false,
  bool contactSupport = false,
  bool controlledRecovery = false,
  EntryState? initialEntry,
  bool Function()? platformSupport,
}) async {
  final previousPlatform = WebViewPlatform.instance;
  WebViewPlatform.instance = _WebView();
  tester.view.physicalSize = const Size(1400, 1800);
  tester.view.devicePixelRatio = 1;
  final auth = _Gm6PublishingAuth(
    AuthHttpObserver(),
    initialEntry: initialEntry,
  );
  final checkout = _Checkout();
  final electionApi = _Gm6ElectionApi();
  final acquisition = _Acquisition();
  final router = GoRouter(
    initialLocation: RoutePath.checkoutMembership,
    routes: [
      GoRoute(
        path: RoutePath.checkoutMembership,
        builder: (_, _) => const MembershipCheckoutScreen(),
      ),
      GoRoute(
        path: RoutePath.home,
        builder: (_, _) => const Text('GM6 backend-confirmed entry'),
      ),
      GoRoute(
        path: '/gm6-exit',
        builder: (_, _) => const Text('GM6 disposed checkout'),
      ),
      GoRoute(
        path: RoutePath.checkoutCancel,
        builder: (_, _) => const Text('GM7 canceled checkout'),
      ),
    ],
  );
  final harness = _Gm6Harness(tester: tester, router: router, auth: auth);
  addTearDown(() async {
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump(const Duration(milliseconds: 1500));
    router.dispose();
    tester.view.resetPhysicalSize();
    tester.view.resetDevicePixelRatio();
    if (previousPlatform != null) WebViewPlatform.instance = previousPlatform;
  });
  when(
    acquisition.resolveNext,
  ).thenAnswer((_) async => const AcquisitionContinuation(status: 'none'));
  when(
    () => checkout.getOnboardingCheckoutState(interval: any(named: 'interval')),
  ).thenAnswer((invocation) {
    harness.recoveryIntervals.add(
      invocation.namedArguments[#interval] as String,
    );
    if (controlledRecovery) {
      final result = Completer<MembershipCheckoutRecovery>();
      harness.recoveryReads.add(result);
      return result.future;
    }
    return Future.value(
      contactSupport
          ? MembershipCheckoutRecovery(
              action: MembershipCheckoutRecoveryAction.contactSupport,
            )
          : entryStatePolling
          ? MembershipCheckoutRecovery(
              action: MembershipCheckoutRecoveryAction.waitForSettlement,
              retryAfterMs: 0,
            )
          : MembershipCheckoutRecovery(
              action: MembershipCheckoutRecoveryAction.resumeCheckout,
              launch: MembershipCheckoutLaunch(
                clientSecret: '',
                sessionId: 'gm6-session',
                orderId: 'gm6-order',
              ),
            ),
    );
  });
  when(
    () => checkout.createMembershipCheckout(
      interval: any(named: 'interval'),
      acquisitionIntentId: any(named: 'acquisitionIntentId'),
      acquisitionIntentToken: any(named: 'acquisitionIntentToken'),
    ),
  ).thenAnswer((invocation) async {
    harness.checkoutCreationIntervals.add(
      invocation.namedArguments[#interval] as String,
    );
    return MembershipCheckoutLaunch(
      clientSecret: '',
      sessionId: 'gm7-unexpected-created-session',
      orderId: 'gm7-unexpected-created-order',
    );
  });
  when(
    () => checkout.resolveMembershipCheckout(
      sessionId: any(named: 'sessionId'),
      orderId: any(named: 'orderId'),
    ),
  ).thenAnswer((invocation) {
    harness.resolutionIdentities.add((
      sessionId: invocation.namedArguments[#sessionId] as String,
      orderId: invocation.namedArguments[#orderId] as String?,
    ));
    final result = Completer<CheckoutResolution>();
    harness.resolutions.add(result);
    return result.future;
  });
  when(
    () => electionApi.post<Map<String, dynamic>>(
      '/membership-tier-election',
      body: {'elected_tier': 'free'},
    ),
  ).thenAnswer((_) {
    final result = Completer<Map<String, dynamic>>();
    harness.elections.add(result);
    return result.future;
  });
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        membershipCheckoutPlatformSupportProvider.overrideWith(
          (ref) => platformSupport?.call() ?? true,
        ),
        authControllerProvider.overrideWith((ref) => auth),
        appRouterProvider.overrideWithValue(router),
        apiClientProvider.overrideWithValue(electionApi),
        checkoutApiProvider.overrideWithValue(checkout),
        acquisitionRepositoryProvider.overrideWithValue(acquisition),
        envInfoProvider.overrideWith((ref) => envInfoOk),
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'http://127.0.0.1',
            subscriptionsEnabled: true,
            stripePublishableKey: 'unused-test-placeholder',
            betaFlags: AveliBetaFlags(
              buildChannel: '',
              iosBeta: false,
              purchasesEnabled: true,
              premiumContentEnabled: false,
              teacherToolsEnabled: false,
              adminToolsEnabled: false,
            ),
          ),
        ),
        membershipUpgradeOffersProvider.overrideWith(
          (ref) async => [
            if (initialEntry?.isFreeMembership == true)
              const MembershipUpgradePrice(
                name: 'GM7 månadsmedlemskap',
                price: '130 SEK / månad',
                checkoutInterval: 'month',
              ),
          ],
        ),
        brandLogoRenderInputProvider.overrideWith(
          (ref) => Completer<BrandLogoRenderInput>().future,
        ),
        uiBackgroundRenderInputProvider.overrideWith(
          (ref, key) => Completer<UiBackgroundRenderInput>().future,
        ),
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  await tester.pump();
  harness.container = ProviderScope.containerOf(
    tester.element(find.byType(MembershipCheckoutScreen)),
    listen: false,
  );
  return harness;
}

MembershipCheckoutRecovery _gm7Recovery(
  MembershipCheckoutRecoveryAction action, {
  bool refreshRequired = false,
}) => MembershipCheckoutRecovery(
  action: action,
  entryStateRefreshRequired: refreshRequired,
  retryAfterMs: 0,
  launch: action == MembershipCheckoutRecoveryAction.resumeCheckout
      ? MembershipCheckoutLaunch(
          clientSecret: 'gm7-approved-client-secret',
          sessionId: 'gm7-approved-session',
          orderId: 'gm7-approved-order',
        )
      : null,
);

Future<_Gm6Harness> _pumpGm7Support(
  WidgetTester tester, {
  EntryState? initialEntry,
}) async {
  final h = await _pumpGm6Checkout(
    tester,
    controlledRecovery: true,
    initialEntry: initialEntry,
  );
  final label = initialEntry?.isFreeMembership == true
      ? 'GM7 månadsmedlemskap · 130 SEK / månad'
      : 'Månadsmedlemskap';
  h.initialStart = tester
      .widget<FilledButton>(find.widgetWithText(FilledButton, label))
      .onPressed!;
  await tester.tap(find.text(label));
  await tester.pump();
  await h.completeRecovery(
    0,
    _gm7Recovery(MembershipCheckoutRecoveryAction.contactSupport),
  );
  expect(h.recoveryIntervals, ['month']);
  expect(h.auth.reads, isEmpty);
  await h.expectRetryIdle();
  return h;
}

void _gm6LifecycleTests() {
  testWidgets('ordinary paid confirmation publishes backend membership', (
    tester,
  ) async {
    final h = await _pumpGm6Checkout(tester);
    await h.beginPaidConfirmation();
    await h.resolveCheckout(0);
    await h.completeEntry(0, _gm6Active('purchase'));
    await h.expectAtHome();
    expect(h.elections, isEmpty);
    expect(h.auth.published.single.isFreeMembership, isFalse);
  });

  testWidgets(
    'failed free election reconciles and resumes the same paid checkout',
    (tester) async {
      final h = await _pumpGm6Checkout(tester);
      await h.beginPaidConfirmation();
      await h.chooseFree();
      await h.failElection();
      expect(
        h.auth.reads,
        hasLength(1),
        reason:
            'A transport exception must reconcile backend state before resuming.',
      );
      await h.completeEntry(0, _gm6Unpaid);
      expect(
        h.resolutions,
        hasLength(2),
        reason: 'The interrupted confirmation must regain a live owner.',
      );
      expect(
        h.resolutionIdentities,
        everyElement((sessionId: 'gm6-session', orderId: 'gm6-order')),
      );
      await h.resolveCheckout(1);
      await h.completeEntry(1, _gm6Active('purchase'));
      await h.expectAtHome();
      expect(h.elections, hasLength(1));
    },
  );

  testWidgets(
    'lost free response follows confirmed free membership without paid restart',
    (tester) async {
      final h = await _pumpGm6Checkout(tester);
      await h.beginPaidConfirmation();
      await h.chooseFree();
      await h.failElection();
      expect(
        h.auth.reads,
        hasLength(1),
        reason: 'A lost transport response does not prove the election failed.',
      );
      await h.completeEntry(0, _gm6Active('free'));
      await h.expectAtHome();
      expect(h.resolutions, hasLength(1));
      expect(h.auth.published.single.isFreeMembership, isTrue);
    },
  );

  for (final resolutionStatus in [
    CheckoutResolutionStatus.pending,
    CheckoutResolutionStatus.resolved,
  ]) {
    testWidgets(
      'delayed free settlement completes resumed ${resolutionStatus.name} checkout',
      (tester) async {
        final h = await _pumpGm6Checkout(tester);
        await h.beginPaidConfirmation();
        await h.chooseFree();
        await h.failElection();
        await h.completeEntry(0, _gm6Unpaid);
        expect(h.resolutions, hasLength(2));
        h.resolutions[1].complete(
          CheckoutResolution(
            status: resolutionStatus,
            sessionId: 'gm6-session',
            orderId: 'gm6-order',
            entryStateRefreshRequired:
                resolutionStatus == CheckoutResolutionStatus.resolved,
          ),
        );
        await tester.pump();
        expect(
          h.auth.reads,
          hasLength(2),
          reason:
              'After an uncertain election, even pending Stripe resolution must '
              'observe whether the backend completed that free election.',
        );
        await h.completeEntry(1, _gm6Active('free'));
        await h.expectAtHome();
        expect(h.elections, hasLength(1));
        expect(h.resolutions, hasLength(2));
        expect(h.auth.published.last.isFreeMembership, isTrue);
        h.resolutions[0].complete(
          CheckoutResolution(
            status: CheckoutResolutionStatus.resolved,
            sessionId: 'gm6-session',
            orderId: 'gm6-order',
          ),
        );
        await tester.pump();
        expect(h.auth.reads, hasLength(2));
        expect(
          h.router.routeInformationProvider.value.uri.path,
          RoutePath.home,
        );
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets('successful free election invalidates a late paid resolution', (
    tester,
  ) async {
    final h = await _pumpGm6Checkout(tester);
    await h.beginPaidConfirmation();
    await h.chooseFree();
    h.elections.single.complete({});
    await tester.pump();
    expect(h.auth.reads, hasLength(1));
    await h.resolveCheckout(0);
    expect(
      h.auth.reads,
      hasLength(1),
      reason:
          'A superseded resolution must not start another mutating auth refresh.',
    );
    h.expectAtCheckout();
    await h.completeEntry(0, _gm6Active('free'));
    await h.expectAtHome();
    expect(h.resolutions, hasLength(1));
    expect(h.auth.published, hasLength(1));
  });

  testWidgets(
    'concurrent paid activation wins after an uncertain free election',
    (tester) async {
      final h = await _pumpGm6Checkout(tester);
      await h.beginPaidConfirmation();
      await h.chooseFree();
      await h.failElection();
      await h.completeEntry(0, _gm6Active('purchase'));
      await h.expectAtHome();
      await h.resolveCheckout(0);
      expect(h.auth.reads, hasLength(1));
      expect(h.auth.published.single.membership?.source, 'purchase');
      expect(h.resolutions, hasLength(1));
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'repeated saved free callback issues one election and one reconciliation',
    (tester) async {
      final h = await _pumpGm6Checkout(tester);
      await h.beginPaidConfirmation();
      final button = tester.widget<OutlinedButton>(
        find.widgetWithText(OutlinedButton, 'Fortsätt utan kostnad'),
      );
      final invoke = button.onPressed!;
      invoke();
      invoke();
      await tester.pump();
      expect(h.elections, hasLength(1));
      h.elections.single.complete({});
      await tester.pump();
      invoke();
      await tester.pump();
      expect(h.elections, hasLength(1));
      expect(h.auth.reads, hasLength(1));
      await h.completeEntry(0, _gm6Active('free'));
      await h.expectAtHome();
    },
  );

  testWidgets(
    'disposal while election is pending starts no reconciliation or navigation',
    (tester) async {
      final h = await _pumpGm6Checkout(tester);
      await h.beginPaidConfirmation();
      await h.chooseFree();
      await tester.pumpWidget(const SizedBox.shrink());
      h.elections.single.complete({});
      h.resolutions.single.complete(
        CheckoutResolution(
          status: CheckoutResolutionStatus.resolved,
          sessionId: 'gm6-session',
          orderId: 'gm6-order',
        ),
      );
      await tester.pump();
      expect(h.auth.reads, isEmpty);
      expect(h.auth.published, isEmpty);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'saved checkout redirect cannot supersede pending free reconciliation',
    (tester) async {
      final h = await _pumpGm6Checkout(tester);
      await h.beginPaidConfirmation();
      await h.chooseFree();
      h.elections.single.complete({});
      await tester.pump();
      expect(h.auth.reads, hasLength(1));
      h.checkoutRedirect(
        Uri.parse(
          'aveliapp://success?session_id=gm6-session&order_id=gm6-order',
        ),
      );
      await tester.pump();
      expect(
        h.resolutions,
        hasLength(1),
        reason:
            'A saved callback from the interrupted checkout cannot take ownership.',
      );
      await h.completeEntry(0, _gm6Active('free'));
      await h.expectAtHome();
    },
  );

  testWidgets(
    'disposed checkout cannot navigate when its auth reconciliation completes',
    (tester) async {
      final h = await _pumpGm6Checkout(tester);
      await h.beginPaidConfirmation();
      await h.chooseFree();
      h.elections.single.complete({});
      await tester.pump();
      expect(h.auth.reads, hasLength(1));
      h.router.go('/gm6-exit');
      await tester.pumpAndSettle();
      expect(h.auth.mounted, isTrue);
      await h.completeEntry(0, _gm6Active('free'));
      await tester.pump();
      expect(h.router.routeInformationProvider.value.uri.path, '/gm6-exit');
      expect(h.auth.published.single.isFreeMembership, isTrue);
      expect(h.resolutions, hasLength(1));
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'reconciliation timeout ends loading and retry reconciles before paid resume',
    (tester) async {
      final h = await _pumpGm6Checkout(tester);
      await h.beginPaidConfirmation();
      await h.chooseFree();
      await h.failElection();
      expect(h.auth.reads, hasLength(1));
      h.auth.reads.single.completeError(
        TimeoutException('GM6 entry unavailable'),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 200));
      expect(find.text('Bekräftar medlemskapet'), findsNothing);
      expect(find.byType(CircularProgressIndicator), findsNothing);
      final retry = find.text('Kontrollera igen');
      expect(retry, findsOneWidget);
      await tester.ensureVisible(retry);
      await tester.tap(retry);
      await tester.pump();
      expect(
        h.auth.reads,
        hasLength(2),
        reason: 'Recovery must re-read the uncertain election outcome first.',
      );
      expect(h.resolutions, hasLength(1));
      expect(h.elections, hasLength(1));
      await h.completeEntry(1, _gm6Unpaid);
      expect(h.resolutions, hasLength(2));
      await h.resolveCheckout(1);
      await h.completeEntry(2, _gm6Active('purchase'));
      await h.expectAtHome();
      expect(h.elections, hasLength(1));
    },
  );

  testWidgets('free handoff waits for an already mutating auth refresh', (
    tester,
  ) async {
    final h = await _pumpGm6Checkout(tester);
    await h.beginPaidConfirmation();
    final savedFree = tester
        .widget<OutlinedButton>(
          find.widgetWithText(OutlinedButton, 'Fortsätt utan kostnad'),
        )
        .onPressed!;
    await h.resolveCheckout(0);
    expect(h.auth.reads, hasLength(1));
    expect(
      tester
          .widget<OutlinedButton>(
            find.widgetWithText(OutlinedButton, 'Fortsätt utan kostnad'),
          )
          .onPressed,
      isNull,
    );
    savedFree();
    await tester.pump();
    expect(
      h.elections,
      isEmpty,
      reason:
          'A saved callback must obey the same mutating-refresh handoff guard.',
    );
    await h.completeEntry(0, _gm6Unpaid);
    expect(h.auth.published, [_gm6Unpaid]);
    await h.chooseFree();
    h.elections.single.complete({});
    await tester.pump();
    await h.completeEntry(1, _gm6Active('free'));
    await h.expectAtHome();
    expect(h.auth.published.last.isFreeMembership, isTrue);
  });

  testWidgets(
    'interrupted entry-state polling resumes without inventing checkout identity',
    (tester) async {
      final h = await _pumpGm6Checkout(tester, entryStatePolling: true);
      await tester.tap(find.text('Månadsmedlemskap'));
      await tester.pump();
      await h.completeEntry(0, _gm6Unpaid);
      await tester.pump(const Duration(milliseconds: 200));
      await h.chooseFree();
      await h.failElection();
      expect(h.auth.reads, hasLength(2));
      await h.completeEntry(1, _gm6Unpaid);
      expect(h.auth.reads, hasLength(3));
      expect(h.resolutions, isEmpty);
      await h.completeEntry(2, _gm6Active('purchase'));
      await h.expectAtHome();
      expect(h.resolutions, isEmpty);
      expect(h.elections, hasLength(1));
    },
  );
}

void _gm7RecoveryTests() {
  for (final action in [
    MembershipCheckoutRecoveryAction.waitForSettlement,
    MembershipCheckoutRecoveryAction.none,
  ]) {
    testWidgets(
      'initial ${action.name} polling timeout retains recovery GET context',
      (tester) async {
        final h = await _pumpGm6Checkout(tester, controlledRecovery: true);
        await tester.tap(find.text('Månadsmedlemskap'));
        await tester.pump();
        await h.completeRecovery(
          0,
          _gm7Recovery(action, refreshRequired: true),
        );
        for (var index = 0; index < 10; index += 1) {
          await h.completeEntry(index, _gm6Unpaid);
          await tester.pump(const Duration(milliseconds: 1500));
        }
        await h.expectRetryIdle();
        expect(h.auth.reads, hasLength(10));
        expect(h.recoveryIntervals, ['month']);

        await h.retryRecovery();
        expect(h.recoveryIntervals, ['month', 'month']);
        expect(h.auth.reads, hasLength(10));
        expect(h.checkoutCreationIntervals, isEmpty);
        await h.completeRecovery(
          1,
          _gm7Recovery(MembershipCheckoutRecoveryAction.restartCheckout),
        );
        await h.completeEntry(10, _gm6Unpaid);
        await tester.pump(const Duration(milliseconds: 200));
        expect(find.text('Månadsmedlemskap'), findsOneWidget);
        expect(find.byType(CircularProgressIndicator), findsNothing);
        expect(h.checkoutCreationIntervals, isEmpty);
      },
    );
  }

  testWidgets('support recovery preserves the blocked checkout surface', (
    tester,
  ) async {
    final h = await _pumpGm6Checkout(tester, contactSupport: true);
    await tester.tap(find.text('Månadsmedlemskap'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));

    expect(h.recoveryIntervals, ['month']);
    expect(h.checkoutCreationIntervals, isEmpty);
    expect(h.auth.reads, isEmpty);
    expect(find.text('Kontrollera igen'), findsOneWidget);
    expect(find.byType(EmbeddedMembershipCheckoutSurface), findsNothing);
    h.expectAtCheckout();
  });

  testWidgets('support retry performs one fresh recovery GET and no POST', (
    tester,
  ) async {
    final h = await _pumpGm6Checkout(tester, contactSupport: true);
    await tester.tap(find.text('Månadsmedlemskap'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    expect(h.recoveryIntervals, ['month']);
    expect(h.checkoutCreationIntervals, isEmpty);

    final retry = find.text('Kontrollera igen');
    await tester.ensureVisible(retry);
    await tester.tap(retry);
    await tester.pump();

    expect(h.checkoutCreationIntervals, isEmpty);
    expect(h.recoveryIntervals, ['month', 'month']);
  });

  testWidgets(
    'retry mounts only the approved launch after entry reconciliation',
    (tester) async {
      final h = await _pumpGm7Support(tester);
      await h.retryRecovery();
      expect(h.recoveryIntervals, ['month', 'month']);
      expect(h.auth.reads, isEmpty);
      await h.completeRecovery(
        1,
        _gm7Recovery(MembershipCheckoutRecoveryAction.resumeCheckout),
      );
      expect(h.auth.reads, hasLength(1));
      expect(find.byType(EmbeddedMembershipCheckoutSurface), findsNothing);
      expect(h.container.read(checkoutContextProvider), isNull);
      expect(h.checkoutCreationIntervals, isEmpty);

      await h.completeEntry(0, _gm6Unpaid);
      await tester.pump(const Duration(milliseconds: 200));
      final embedded = tester.widget<EmbeddedMembershipCheckoutSurface>(
        find.byType(EmbeddedMembershipCheckoutSurface),
      );
      expect(embedded.clientSecret, 'gm7-approved-client-secret');
      expect(embedded.sessionId, 'gm7-approved-session');
      expect(embedded.orderId, 'gm7-approved-order');
      final context = h.container.read(checkoutContextProvider)!;
      expect(context.type, CheckoutItemType.membership);
      expect(context.returnPath, RoutePath.checkoutMembership);
      final redirect = h.container.read(checkoutRedirectStateProvider);
      expect(redirect.status, CheckoutRedirectStatus.processing);
      expect(redirect.sessionId, 'gm7-approved-session');
      expect(redirect.orderId, 'gm7-approved-order');
      expect(h.checkoutCreationIntervals, isEmpty);
      h.expectAtCheckout();
    },
  );

  for (final action in [
    MembershipCheckoutRecoveryAction.restartCheckout,
    MembershipCheckoutRecoveryAction.none,
  ]) {
    for (final refreshRequired in [false, true]) {
      testWidgets(
        'retry ${action.name} refresh $refreshRequired restores selection without POST',
        (tester) async {
          final h = await _pumpGm7Support(tester);
          await h.retryRecovery();
          await h.completeRecovery(
            1,
            _gm7Recovery(action, refreshRequired: refreshRequired),
          );
          expect(h.auth.reads, hasLength(1));
          expect(find.text('Månadsmedlemskap'), findsNothing);
          await h.completeEntry(0, _gm6Unpaid);
          await tester.pump(const Duration(milliseconds: 200));
          expect(find.text('Månadsmedlemskap'), findsOneWidget);
          expect(find.text('Årsmedlemskap'), findsOneWidget);
          expect(find.byType(EmbeddedMembershipCheckoutSurface), findsNothing);
          expect(find.byType(CircularProgressIndicator), findsNothing);
          expect(h.recoveryIntervals, ['month', 'month']);
          expect(h.checkoutCreationIntervals, isEmpty);
          h.expectAtCheckout();
        },
      );
    }
  }

  testWidgets(
    'restart requires a separate start gesture and another admission GET',
    (tester) async {
      final h = await _pumpGm7Support(tester);
      await h.retryRecovery();
      await h.completeRecovery(
        1,
        _gm7Recovery(MembershipCheckoutRecoveryAction.restartCheckout),
      );
      await h.completeEntry(0, _gm6Unpaid);
      await tester.pump(const Duration(milliseconds: 200));
      expect(h.checkoutCreationIntervals, isEmpty);

      await tester.tap(find.text('Månadsmedlemskap'));
      await tester.pump();
      expect(h.recoveryIntervals, ['month', 'month', 'month']);
      expect(h.checkoutCreationIntervals, isEmpty);
      await h.completeRecovery(
        2,
        _gm7Recovery(MembershipCheckoutRecoveryAction.restartCheckout),
      );
      expect(h.checkoutCreationIntervals, ['month']);
      expect(find.byType(EmbeddedMembershipCheckoutSurface), findsOneWidget);
    },
  );

  for (final action in [
    MembershipCheckoutRecoveryAction.contactSupport,
    MembershipCheckoutRecoveryAction.waitForSettlement,
  ]) {
    testWidgets(
      'retry ${action.name} releases loading and permits another recheck',
      (tester) async {
        final h = await _pumpGm7Support(tester);
        await h.retryRecovery();
        await h.completeRecovery(1, _gm7Recovery(action));
        await h.completeEntry(0, _gm6Unpaid);
        await h.expectRetryIdle();
        await tester.pump(const Duration(milliseconds: 1500));
        expect(h.auth.reads, hasLength(1));
        expect(h.recoveryIntervals, ['month', 'month']);
        await h.retryRecovery();
        expect(h.recoveryIntervals, ['month', 'month', 'month']);
        expect(h.checkoutCreationIntervals, isEmpty);
      },
    );
  }

  for (final failure in [
    'recovery-timeout',
    'entry-timeout',
    'missing-entry',
  ]) {
    testWidgets('retry $failure releases ownership for another GET', (
      tester,
    ) async {
      final h = await _pumpGm7Support(tester);
      await h.retryRecovery();
      expect(h.recoveryReads, hasLength(2));
      if (failure == 'recovery-timeout') {
        h.recoveryReads[1].completeError(
          TimeoutException('GM7 recovery unavailable'),
        );
        await tester.pump();
        if (h.auth.reads.isNotEmpty) {
          await h.completeEntry(0, _gm6Unpaid);
        }
      } else {
        await h.completeRecovery(
          1,
          _gm7Recovery(MembershipCheckoutRecoveryAction.resumeCheckout),
        );
        expect(h.auth.reads, hasLength(1));
        if (failure == 'entry-timeout') {
          h.auth.reads.single.completeError(
            TimeoutException('GM7 entry unavailable'),
          );
        } else {
          h.auth.reads.single.complete(null);
        }
        await tester.pump();
      }
      await h.expectRetryIdle();
      expect(h.container.read(checkoutContextProvider), isNull);
      await h.retryRecovery();
      expect(h.recoveryIntervals, ['month', 'month', 'month']);
      expect(h.checkoutCreationIntervals, isEmpty);
    });
  }

  testWidgets('retry never mounts a resume response with no launch', (
    tester,
  ) async {
    final h = await _pumpGm7Support(tester);
    await h.retryRecovery();
    await h.completeRecovery(
      1,
      MembershipCheckoutRecovery(
        action: MembershipCheckoutRecoveryAction.resumeCheckout,
      ),
    );
    if (h.auth.reads.isNotEmpty) {
      await h.completeEntry(0, _gm6Unpaid);
    }
    await h.expectRetryIdle();
    expect(h.container.read(checkoutContextProvider), isNull);
  });

  testWidgets(
    'retry serializes repeated taps and rejects a completed callback owner',
    (tester) async {
      final h = await _pumpGm7Support(tester);
      final oldRetry = h.retryCallback();
      oldRetry();
      oldRetry();
      h.initialStart();
      await tester.pump();
      expect(h.recoveryIntervals, ['month', 'month']);
      expect(h.auth.reads, isEmpty);
      expect(find.byType(CircularProgressIndicator), findsOneWidget);
      await h.completeRecovery(
        1,
        _gm7Recovery(MembershipCheckoutRecoveryAction.contactSupport),
      );
      oldRetry();
      h.initialStart();
      await tester.pump();
      expect(h.auth.reads, hasLength(1));
      expect(h.recoveryIntervals, ['month', 'month']);
      await h.completeEntry(0, _gm6Unpaid);
      await h.expectRetryIdle();
      oldRetry();
      h.initialStart();
      await tester.pump();
      expect(h.recoveryIntervals, ['month', 'month']);
      expect(h.auth.reads, hasLength(1));
      await h.retryRecovery();
      expect(h.recoveryIntervals, ['month', 'month', 'month']);
      expect(h.checkoutCreationIntervals, isEmpty);
    },
  );

  testWidgets(
    'paid entry wins over a previously approved recovery launch',
    (tester) async {
      final h = await _pumpGm7Support(tester);
      final oldRetry = h.retryCallback();
      await h.retryRecovery();
      await h.completeRecovery(
        1,
        _gm7Recovery(MembershipCheckoutRecoveryAction.resumeCheckout),
      );
      await h.completeEntry(0, _gm6Active('purchase'));
      await h.expectAtHome();
      oldRetry();
      h.initialStart();
      await tester.pump();
      expect(find.byType(EmbeddedMembershipCheckoutSurface), findsNothing);
      expect(h.container.read(checkoutContextProvider), isNull);
      expect(h.recoveryIntervals, ['month', 'month']);
      expect(h.checkoutCreationIntervals, isEmpty);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'equivalent refreshed free entry keeps the approved upgrade launch',
    (tester) async {
      final initial = _gm6Active('free');
      final h = await _pumpGm7Support(tester, initialEntry: initial);
      await h.retryRecovery();
      await h.completeRecovery(
        1,
        _gm7Recovery(MembershipCheckoutRecoveryAction.resumeCheckout),
      );
      final refreshed = _gm6Active('free');
      expect(identical(initial, refreshed), isFalse);
      await h.completeEntry(0, refreshed);
      await tester.pump(const Duration(milliseconds: 200));
      h.expectAtCheckout();
      expect(
        tester
            .widget<EmbeddedMembershipCheckoutSurface>(
              find.byType(EmbeddedMembershipCheckoutSurface),
            )
            .sessionId,
        'gm7-approved-session',
      );
      expect(h.auth.published.single.isFreeMembership, isTrue);
      expect(h.checkoutCreationIntervals, isEmpty);
      expect(h.elections, isEmpty);
    },
  );

  testWidgets(
    'free election supersedes a pending recovery before it can refresh auth',
    (tester) async {
      final h = await _pumpGm7Support(tester);
      await h.retryRecovery();
      await h.chooseFree();
      await h.completeRecovery(
        1,
        _gm7Recovery(MembershipCheckoutRecoveryAction.resumeCheckout),
      );
      expect(h.auth.reads, isEmpty);
      expect(h.container.read(checkoutContextProvider), isNull);
      expect(find.byType(EmbeddedMembershipCheckoutSurface), findsNothing);
      h.elections.single.complete({});
      await tester.pump();
      await h.completeEntry(0, _gm6Active('free'));
      await h.expectAtHome();
      expect(h.recoveryIntervals, ['month', 'month']);
      expect(h.checkoutCreationIntervals, isEmpty);
    },
  );

  testWidgets('free choice waits while recovery auth is already mutating', (
    tester,
  ) async {
    final h = await _pumpGm7Support(tester);
    final oldFree = tester
        .widget<OutlinedButton>(
          find.widgetWithText(OutlinedButton, 'Fortsätt utan kostnad'),
        )
        .onPressed!;
    await h.retryRecovery();
    await h.completeRecovery(
      1,
      _gm7Recovery(MembershipCheckoutRecoveryAction.contactSupport),
    );
    expect(h.auth.reads, hasLength(1));
    expect(
      tester
          .widget<OutlinedButton>(
            find.widgetWithText(OutlinedButton, 'Fortsätt utan kostnad'),
          )
          .onPressed,
      isNull,
    );
    oldFree();
    await tester.pump();
    expect(h.elections, isEmpty);
    await h.completeEntry(0, _gm6Unpaid);
    await h.expectRetryIdle();
    await h.chooseFree();
    h.elections.single.complete({});
    await tester.pump();
    await h.completeEntry(1, _gm6Active('free'));
    await h.expectAtHome();
    expect(h.recoveryIntervals, ['month', 'month']);
  });

  testWidgets(
    'uncertain free election retains priority over ordinary support recovery',
    (tester) async {
      final h = await _pumpGm7Support(tester);
      await h.chooseFree();
      await h.failElection();
      expect(h.auth.reads, hasLength(1));
      h.auth.reads.single.completeError(
        TimeoutException('GM7 election reconciliation unavailable'),
      );
      await tester.pump();
      await h.expectRetryIdle();
      await h.retryRecovery();
      expect(h.recoveryIntervals, ['month']);
      expect(h.auth.reads, hasLength(2));
      expect(h.elections, hasLength(1));
      await h.completeEntry(1, _gm6Active('free'));
      await h.expectAtHome();
      expect(h.checkoutCreationIntervals, isEmpty);
    },
  );

  for (final phase in ['recovery', 'entry']) {
    testWidgets(
      'disposal during retry $phase prevents navigation and context writes',
      (tester) async {
        final h = await _pumpGm7Support(tester);
        final oldRetry = h.retryCallback();
        await h.retryRecovery();
        if (phase == 'entry') {
          await h.completeRecovery(
            1,
            _gm7Recovery(MembershipCheckoutRecoveryAction.resumeCheckout),
          );
          expect(h.auth.reads, hasLength(1));
        }
        final previousRedirect = h.container.read(
          checkoutRedirectStateProvider,
        );
        h.router.go('/gm6-exit');
        await tester.pumpAndSettle();
        if (phase == 'entry') {
          await h.completeEntry(0, _gm6Active('purchase'));
          expect(h.auth.published, hasLength(1));
        } else {
          await h.completeRecovery(
            1,
            _gm7Recovery(MembershipCheckoutRecoveryAction.resumeCheckout),
          );
          expect(h.auth.reads, isEmpty);
        }
        oldRetry();
        h.initialStart();
        await tester.pump();
        expect(h.router.routeInformationProvider.value.uri.path, '/gm6-exit');
        expect(h.container.read(checkoutContextProvider), isNull);
        expect(
          identical(
            h.container.read(checkoutRedirectStateProvider),
            previousRedirect,
          ),
          isTrue,
        );
        expect(h.recoveryIntervals, ['month', 'month']);
        expect(h.checkoutCreationIntervals, isEmpty);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets(
    'disposal during initial recovery prevents checkout context writes',
    (tester) async {
      final h = await _pumpGm6Checkout(tester, controlledRecovery: true);
      await tester.tap(find.text('Månadsmedlemskap'));
      await tester.pump();
      final previousRedirect = h.container.read(checkoutRedirectStateProvider);
      h.router.go('/gm6-exit');
      await tester.pumpAndSettle();
      await h.completeRecovery(
        0,
        _gm7Recovery(MembershipCheckoutRecoveryAction.resumeCheckout),
      );
      expect(h.router.routeInformationProvider.value.uri.path, '/gm6-exit');
      expect(h.container.read(checkoutContextProvider), isNull);
      expect(
        identical(
          h.container.read(checkoutRedirectStateProvider),
          previousRedirect,
        ),
        isTrue,
      );
      expect(h.auth.reads, isEmpty);
      expect(h.checkoutCreationIntervals, isEmpty);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'ordinary embedded cancel serializes callbacks and preserves its result',
    (tester) async {
      final h = await _pumpGm6Checkout(tester);
      await h.showCheckout();
      final cancel = Uri.parse(
        'aveliapp://cancel?session_id=gm6-session&order_id=gm6-order',
      );
      h.checkoutRedirect(cancel);
      h.checkoutRedirect(cancel);
      await tester.pump();
      expect(h.accountReadCount, 1);
      h.checkoutRedirect(
        Uri.parse(
          'aveliapp://success?session_id=gm6-session&order_id=gm6-order',
        ),
      );
      await tester.pump();
      expect(h.resolutions, isEmpty);
      await h.completeCancelAccountRead(_gm6Unpaid);
      await tester.pumpAndSettle();
      expect(
        h.router.routeInformationProvider.value.uri.path,
        RoutePath.checkoutCancel,
      );
      expect(find.text('GM7 canceled checkout'), findsOneWidget);
      final redirect = h.container.read(checkoutRedirectStateProvider);
      expect(redirect.status, CheckoutRedirectStatus.canceled);
      expect(redirect.sessionId, 'gm6-session');
      expect(redirect.orderId, 'gm6-order');
      h.checkoutRedirect(cancel);
      await tester.pump();
      expect(h.accountReadCount, 1);
      expect(h.recoveryIntervals, ['month']);
      expect(h.checkoutCreationIntervals, isEmpty);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'disposed ordinary cancel cannot write redirect state or navigate',
    (tester) async {
      final h = await _pumpGm6Checkout(tester);
      await h.showCheckout();
      h.checkoutRedirect(
        Uri.parse(
          'aveliapp://cancel?session_id=gm6-session&order_id=gm6-order',
        ),
      );
      await tester.pump();
      expect(h.accountReadCount, 1);
      final previousContext = h.container.read(checkoutContextProvider);
      final previousRedirect = h.container.read(checkoutRedirectStateProvider);
      h.router.go('/gm6-exit');
      await tester.pumpAndSettle();
      await h.completeCancelAccountRead(_gm6Unpaid);
      expect(h.auth.published, hasLength(1));
      h.checkoutRedirect(
        Uri.parse(
          'aveliapp://success?session_id=gm6-session&order_id=gm6-order',
        ),
      );
      await tester.pump();
      expect(h.router.routeInformationProvider.value.uri.path, '/gm6-exit');
      expect(
        identical(h.container.read(checkoutContextProvider), previousContext),
        isTrue,
      );
      expect(
        identical(
          h.container.read(checkoutRedirectStateProvider),
          previousRedirect,
        ),
        isTrue,
      );
      expect(h.resolutions, isEmpty);
      expect(h.accountReadCount, 1);
      expect(tester.takeException(), isNull);
    },
  );
}

void main() {
  test('checkout platform support defaults to the runtime capability', () {
    final container = ProviderContainer();
    addTearDown(container.dispose);

    expect(
      container.read(membershipCheckoutPlatformSupportProvider),
      supportsEmbeddedMembershipCheckout,
    );
  });

  testWidgets('unsupported checkout disables paid actions without API calls', (
    tester,
  ) async {
    final h = await _pumpGm6Checkout(tester, platformSupport: () => false);
    await tester.pump(const Duration(milliseconds: 200));

    for (final label in ['Månadsmedlemskap', 'Årsmedlemskap']) {
      expect(
        tester
            .widget<FilledButton>(find.widgetWithText(FilledButton, label))
            .onPressed,
        isNull,
      );
      await tester.tap(find.text(label));
    }
    await tester.pump();

    expect(find.byType(EmbeddedMembershipCheckoutSurface), findsNothing);
    expect(h.checkoutCreationIntervals, isEmpty);
    expect(h.recoveryIntervals, isEmpty);
    expect(h.recoveryReads, isEmpty);
    expect(h.resolutions, isEmpty);
    expect(h.resolutionIdentities, isEmpty);
    expect(h.elections, isEmpty);
    expect(h.accountReadCount, 0);
    h.expectAtCheckout();
    expect(tester.takeException(), isNull);
  });

  testWidgets('saved checkout action rechecks revoked platform support', (
    tester,
  ) async {
    var supported = true;
    final h = await _pumpGm6Checkout(
      tester,
      platformSupport: () => supported,
    );
    await tester.pump(const Duration(milliseconds: 200));
    final savedStart = tester
        .widget<FilledButton>(
          find.widgetWithText(FilledButton, 'Månadsmedlemskap'),
        )
        .onPressed!;

    supported = false;
    h.container.invalidate(membershipCheckoutPlatformSupportProvider);
    expect(
      h.container.read(membershipCheckoutPlatformSupportProvider),
      isFalse,
    );
    savedStart();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));

    expect(find.byType(EmbeddedMembershipCheckoutSurface), findsNothing);
    expect(h.checkoutCreationIntervals, isEmpty);
    expect(h.recoveryIntervals, isEmpty);
    expect(h.recoveryReads, isEmpty);
    expect(h.resolutions, isEmpty);
    expect(h.resolutionIdentities, isEmpty);
    expect(h.elections, isEmpty);
    expect(h.accountReadCount, 0);
    h.expectAtCheckout();
    expect(tester.takeException(), isNull);
  });

  testWidgets('ordinary initial signup explains direct payment without trial', (tester) async {
    final entry = EntryState.fromJson({
      ..._gm6Unpaid.toJson(),
      'onboarding_state': 'incomplete', 'onboarding_completed': false,
      'needs_onboarding': true,
      'membership': {'is_active': false, 'lifecycle_state': 'none', 'can_purchase': true},
    });
    await _pumpGm6Checkout(tester, initialEntry: entry);
    expect(find.textContaining('Kortuppgifter krävs'), findsWidgets);
    expect(find.textContaining('betalningen sker vid köpet'), findsWidgets);
    expect(find.textContaining('30 dagar provperiod'), findsNothing);
    expect(find.textContaining('Du får 30 dagar att testa appen'), findsNothing);
  });

  _gm6LifecycleTests();
  _gm7RecoveryTests();
  testWidgets(
    'Native checkout waits for paid server status after a payment success signal',
    (tester) async {
      final previousPlatform = WebViewPlatform.instance;
      WebViewPlatform.instance = _WebView();
      if (previousPlatform != null) {
        addTearDown(() => WebViewPlatform.instance = previousPlatform);
      }
      tester.view.physicalSize = const Size(1400, 1200);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      const completed = EntryState(
        canEnterApp: true,
        onboardingState: EntryOnboardingState.completed,
        onboardingCompleted: true,
        membershipActive: true,
        needsOnboarding: false,
        needsPayment: false,
        role: 'learner',
      );
      final paid = EntryState.fromJson({
        ...completed.toJson(),
        'membership': {
          'is_active': true,
          'lifecycle_state': 'active',
          'source': 'purchase',
          'can_purchase': false,
        },
      });
      final free = EntryState.fromJson({
        ...paid.toJson(),
        'membership': {
          'is_active': true,
          'lifecycle_state': 'active',
          'source': 'free',
          'can_purchase': true,
        },
      });
      final auth = _Auth(AuthHttpObserver(), free);
      final api = _Checkout();
      final acquisition = _Acquisition();
      when(
        acquisition.resolveNext,
      ).thenAnswer((_) async => const AcquisitionContinuation(status: 'none'));
      when(() => api.getOnboardingCheckoutState(interval: 'month')).thenAnswer(
        (_) async => MembershipCheckoutRecovery(
          action: MembershipCheckoutRecoveryAction.resumeCheckout,
          launch: MembershipCheckoutLaunch(
            clientSecret: '',
            sessionId: 'fixture-session',
            orderId: 'fixture-order',
          ),
        ),
      );
      when(
        () => api.resolveMembershipCheckout(
          sessionId: 'fixture-session',
          orderId: 'fixture-order',
        ),
      ).thenAnswer(
        (_) async => CheckoutResolution(
          status: CheckoutResolutionStatus.resolved,
          sessionId: 'fixture-session',
          orderId: 'fixture-order',
          entryStateRefreshRequired: true,
        ),
      );
      final router = GoRouter(
        initialLocation: RoutePath.checkoutMembership,
        routes: [
          GoRoute(
            path: RoutePath.checkoutMembership,
            builder: (_, _) => const MembershipCheckoutScreen(),
          ),
          GoRoute(
            path: RoutePath.home,
            builder: (_, _) => const Text('bekräftat'),
          ),
        ],
      );
      addTearDown(router.dispose);
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            membershipCheckoutPlatformSupportProvider.overrideWithValue(true),
            authControllerProvider.overrideWith((ref) => auth),
            checkoutApiProvider.overrideWithValue(api),
            acquisitionRepositoryProvider.overrideWithValue(acquisition),
            envInfoProvider.overrideWith((ref) => envInfoOk),
            appConfigProvider.overrideWithValue(
              const AppConfig(
                apiBaseUrl: 'http://127.0.0.1',
                subscriptionsEnabled: true,
                stripePublishableKey: 'unused-test-placeholder',
                betaFlags: AveliBetaFlags(
                  buildChannel: '',
                  iosBeta: false,
                  purchasesEnabled: true,
                  premiumContentEnabled: false,
                  teacherToolsEnabled: false,
                  adminToolsEnabled: false,
                ),
              ),
            ),
            membershipUpgradeOffersProvider.overrideWith(
              (ref) async => [
                const MembershipUpgradePrice(
                  name: 'Fixtur',
                  price: 'Fixturpris',
                  checkoutInterval: 'month',
                ),
              ],
            ),
            brandLogoRenderInputProvider.overrideWith(
              (ref) => Completer<BrandLogoRenderInput>().future,
            ),
            uiBackgroundRenderInputProvider.overrideWith(
              (ref, key) => Completer<UiBackgroundRenderInput>().future,
            ),
          ],
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await tester.pump();
      await tester.tap(find.text('Fixtur · Fixturpris'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 200));
      final embedded = tester.widget<EmbeddedMembershipCheckoutSurface>(
        find.byType(EmbeddedMembershipCheckoutSurface),
      );
      embedded.onCheckoutRedirect(
        Uri.parse(
          'aveliapp://success?session_id=fixture-session&order_id=fixture-order',
        ),
      );
      await tester.pump();
      expect(auth.reads, hasLength(1));
      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.checkoutMembership,
      );
      auth.reads.single.complete(free);
      await tester.pump();
      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.checkoutMembership,
      );
      await tester.pump(const Duration(milliseconds: 1500));
      expect(auth.reads, hasLength(2));
      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.checkoutMembership,
      );
      auth.reads.last.complete(paid);
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
      expect(find.text('bekräftat'), findsOneWidget);
      verify(
        () => api.resolveMembershipCheckout(
          sessionId: 'fixture-session',
          orderId: 'fixture-order',
        ),
      ).called(2);
    },
  );
}
