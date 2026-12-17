import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/app_router.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/auth_redirect.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/routing/route_session.dart';
import 'package:aveli/domain/models/entry_state.dart';

final _session = StateProvider<RouteSessionSnapshot>(
  (ref) =>
      const RouteSessionSnapshot(entryState: null, isEntryStateLoading: false),
);
final _initial = Provider<String>((ref) => RoutePath.giftCardRedeem);
final _router = Provider<GoRouter>((ref) {
  final notifier = ref.watch(appRouterNotifierProvider);
  late final GoRouter router;
  router = GoRouter(
    initialLocation: ref.watch(_initial),
    refreshListenable: notifier,
    redirect: (_, state) => notifier.handleRedirect(state, router: router),
    routes: [
      for (final (name, path) in [
        (AppRoute.giftCards, RoutePath.giftCards),
        (AppRoute.giftCardRedeem, RoutePath.giftCardRedeem),
        (AppRoute.giftCardPurchase, RoutePath.giftCardPurchase),
        (AppRoute.giftCardOrder, RoutePath.giftCardOrder),
        (AppRoute.login, RoutePath.login),
        (AppRoute.signup, RoutePath.signup),
        (AppRoute.boot, RoutePath.boot),
        (AppRoute.home, RoutePath.home),
        (AppRoute.landingRoot, RoutePath.landingRoot),
        (AppRoute.checkoutMembership, RoutePath.checkoutMembership),
      ])
        GoRoute(path: path, name: name, builder: (_, _) => Text(name)),
    ],
  );
  ref.onDispose(router.dispose);
  return router;
});

class _Harness extends ConsumerWidget {
  const _Harness();
  @override
  Widget build(BuildContext context, WidgetRef ref) =>
      MaterialApp.router(routerConfig: ref.watch(_router));
}

Future<ProviderContainer> _pump(
  WidgetTester tester,
  String initial,
  RouteSessionSnapshot session,
) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'https://api.test',
            subscriptionsEnabled: true,
          ),
        ),
        _initial.overrideWithValue(initial),
        _session.overrideWith((ref) => session),
        routeSessionSnapshotProvider.overrideWith((ref) => ref.watch(_session)),
      ],
      child: const _Harness(),
    ),
  );
  await tester.pumpAndSettle();
  return ProviderScope.containerOf(tester.element(find.byType(_Harness)));
}

void main() {
  for (final loading in [true, false]) {
    testWidgets('guest gift shell survives cold boot loading=$loading', (
      tester,
    ) async {
      final path = Uri(
        path: RoutePath.boot,
        queryParameters: authRedirectParameters(RoutePath.giftCardRedeem),
      ).toString();
      final container = await _pump(
        tester,
        path,
        RouteSessionSnapshot(entryState: null, isEntryStateLoading: loading),
      );
      expect(
        container.read(_router).routeInformationProvider.value.uri.path,
        RoutePath.giftCardRedeem,
      );
      expect(find.text(AppRoute.giftCardRedeem), findsOneWidget);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }
  testWidgets('signup continuation opens redemption before paid membership', (
    tester,
  ) async {
    final signup = Uri(
      path: RoutePath.signup,
      queryParameters: authRedirectParameters(RoutePath.giftCardRedeem),
    ).toString();
    final container = await _pump(
      tester,
      signup,
      const RouteSessionSnapshot(entryState: null, isEntryStateLoading: false),
    );
    expect(
      container.read(_router).routeInformationProvider.value.uri.path,
      RoutePath.signup,
    );
    container.read(_session.notifier).state = RouteSessionSnapshot(
      entryState: EntryState.fromJson({
        'can_enter_app': false,
        'onboarding_state': 'completed',
        'onboarding_completed': true,
        'membership_active': false,
        'needs_onboarding': false,
        'needs_payment': true,
        'needs_tier_election': false,
        'role': 'learner',
        'membership': {'is_active': false, 'lifecycle_state': 'none'},
      }),
      isEntryStateLoading: false,
    );
    await tester.pumpAndSettle();
    expect(
      container.read(_router).routeInformationProvider.value.uri.path,
      RoutePath.giftCardRedeem,
    );
    expect(find.text(AppRoute.checkoutMembership), findsNothing);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
