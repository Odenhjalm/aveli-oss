import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:mocktail/mocktail.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/env/env_state.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/routing/route_session.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/payments/presentation/subscribe_screen.dart';
import 'package:aveli/features/paywall/application/membership_upgrade_offers.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';

class _Repository extends Mock implements AuthRepository {}

class _Api extends Mock implements ApiClient {}

final _unpaid = EntryState.fromJson({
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

EntryState _active(String source) => EntryState.fromJson({
  ..._unpaid.toJson(),
  'can_enter_app': true,
  'membership_active': true,
  'needs_payment': false,
  'membership': {
    'is_active': true,
    'lifecycle_state': 'active',
    'status': 'active',
    'source': source,
    'expires_at': null,
  },
});

class _Auth extends AuthController {
  _Auth(this.observer) : super(_Repository(), observer) {
    show(_unpaid);
  }

  final AuthHttpObserver observer;
  final refreshed = Completer<EntryState?>();
  int refreshes = 0;

  void show(EntryState? entry) {
    state = AuthState(entryState: entry, hasStoredToken: true);
  }

  @override
  Future<EntryState?> refreshEntryState() async {
    refreshes += 1;
    final entry = await refreshed.future;
    show(entry);
    return entry;
  }

  @override
  void dispose() {
    observer.dispose();
    super.dispose();
  }
}

Future<GoRouter> _pumpCheckout(
  WidgetTester tester,
  _Auth auth,
  _Api api, {
  LearnerReleaseUiPolicy policy = LearnerReleaseUiPolicy.inactive,
  String? redirect,
}) async {
  tester.view.physicalSize = const Size(1400, 1600);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final router = GoRouter(
    initialLocation: redirect == null
        ? RoutePath.checkoutMembership
        : Uri(
            path: RoutePath.checkoutMembership,
            queryParameters: {'redirect': redirect},
          ).toString(),
    routes: [
      GoRoute(
        path: RoutePath.checkoutMembership,
        builder: (_, _) => const MembershipCheckoutScreen(),
      ),
      GoRoute(
        path: RoutePath.home,
        builder: (_, _) => const Text('Inne i Aveli'),
      ),
    ],
  );
  addTearDown(router.dispose);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        authControllerProvider.overrideWith((ref) => auth),
        apiClientProvider.overrideWithValue(api),
        envInfoProvider.overrideWith((ref) => envInfoOk),
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'http://127.0.0.1',
            subscriptionsEnabled: false,
          ),
        ),
        learnerReleaseUiPolicyProvider.overrideWithValue(policy),
        membershipUpgradeOffersProvider.overrideWith((ref) async => []),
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
  return router;
}

void main() {
  for (final source in ['free', 'purchase']) {
    testWidgets(
      'uncertain free election reconciles active $source before navigation',
      (tester) async {
        final auth = _Auth(AuthHttpObserver());
        final api = _Api();
        final saved = Completer<Map<String, dynamic>>();
        when(
          () => api.post<Map<String, dynamic>>(
            '/membership-tier-election',
            body: {'elected_tier': 'free'},
          ),
        ).thenAnswer((_) => saved.future);
        final redirect = source == 'free' ? '/home?section=my-courses' : null;
        final router = await _pumpCheckout(
          tester,
          auth,
          api,
          redirect: redirect,
        );
        final choice = find.text('Fortsätt utan kostnad');
        await tester.ensureVisible(choice);
        await tester.tap(choice);
        await tester.pump();
        saved.completeError(StateError('Transport response lost'));
        await tester.pump();
        expect(
          auth.refreshes,
          1,
          reason: 'A transport error does not establish the election outcome',
        );
        expect(
          router.routeInformationProvider.value.uri.path,
          RoutePath.checkoutMembership,
        );
        auth.refreshed.complete(_active(source));
        await tester.pumpAndSettle();
        expect(
          router.routeInformationProvider.value.uri.toString(),
          redirect ?? RoutePath.home,
        );
        verify(
          () => api.post<Map<String, dynamic>>(
            '/membership-tier-election',
            body: {'elected_tier': 'free'},
          ),
        ).called(1);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets('Checkout offers the free option without an active membership', (
    tester,
  ) async {
    final auth = _Auth(AuthHttpObserver());
    final api = _Api();
    await _pumpCheckout(tester, auth, api);
    expect(find.text('Fortsätt utan kostnad'), findsOneWidget);
    expect(entryStateRouteTarget(_unpaid), RoutePath.checkoutMembership);
    expect(
      entryStateRouteTarget(
        EntryState.fromJson({..._unpaid.toJson(), 'needs_tier_election': true}),
      ),
      RoutePath.tierElection,
    );
    auth.show(null);
    await tester.pump();
    expect(find.text('Fortsätt utan kostnad'), findsNothing);
    await tester.pumpWidget(const SizedBox.shrink());
    await _pumpCheckout(
      tester,
      _Auth(AuthHttpObserver()),
      api,
      policy: const LearnerReleaseUiPolicy(freeLearnerIosRelease: true),
    );
    expect(find.text('Fortsätt utan kostnad'), findsNothing);
    verifyNever(
      () => api.post<Map<String, dynamic>>(
        '/membership-tier-election',
        body: {'elected_tier': 'free'},
      ),
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'Free entry requires a completed write and an active server projection',
    (tester) async {
      final auth = _Auth(AuthHttpObserver());
      final api = _Api();
      final saved = Completer<Map<String, dynamic>>();
      when(
        () => api.post<Map<String, dynamic>>(
          '/membership-tier-election',
          body: {'elected_tier': 'free'},
        ),
      ).thenAnswer((_) => saved.future);
      final router = await _pumpCheckout(tester, auth, api);
      final choice = find.text('Fortsätt utan kostnad');
      expect(choice, findsOneWidget);
      await tester.ensureVisible(choice);
      await tester.tap(choice);
      await tester.pump();
      expect(auth.refreshes, 0);
      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.checkoutMembership,
      );
      saved.complete({});
      await tester.pump();
      expect(auth.refreshes, 1);
      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.checkoutMembership,
      );
      auth.refreshed.complete(_active('free'));
      await tester.pumpAndSettle();
      expect(auth.state.entryState!.membershipActive, isTrue);
      expect(auth.state.entryState!.isFreeMembership, isTrue);
      expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
      expect(find.text('Inne i Aveli'), findsOneWidget);
      verify(
        () => api.post<Map<String, dynamic>>(
          '/membership-tier-election',
          body: {'elected_tier': 'free'},
        ),
      ).called(1);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'The free option appears only for inactive accounts and stays hidden for paying members',
    (tester) async {
      final auth = _Auth(AuthHttpObserver());
      final api = _Api();
      await _pumpCheckout(tester, auth, api);
      expect(find.text('Fortsätt utan kostnad'), findsOneWidget);
      auth.show(_active('purchase'));
      await tester.pump();
      expect(find.text('Fortsätt utan kostnad'), findsNothing);
      expect(entryStateRouteTarget(auth.state.entryState!), RoutePath.home);
      auth.show(_active('free'));
      await tester.pump();
      expect(find.text('Fortsätt utan kostnad'), findsNothing);
      expect(entryStateRouteTarget(auth.state.entryState!), RoutePath.home);
      verifyNever(
        () => api.post<Map<String, dynamic>>(
          '/membership-tier-election',
          body: {'elected_tier': 'free'},
        ),
      );
      expect(tester.takeException(), isNull);
    },
  );
}
