import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/env/env_state.dart';
import 'package:aveli/core/routing/app_router.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/discovery/application/discovery_providers.dart';
import 'package:aveli/main.dart';
import 'package:aveli/shared/utils/backend_assets.dart';

import '../helpers/app_shell_test_overrides.dart';
import '../helpers/backend_asset_resolver_stub.dart';
import '../helpers/test_asset_bundle.dart';

const _offerId = 'offer-1';

void main() {
  setUpAll(installTestAssetBundle);

  testWidgets(
    'An expired session reloads the offer page silently',
    (tester) async {
      final observer = AuthHttpObserver();
      var reads = 0;
      final router = await _pumpApp(
        tester,
        initialLocation: '/offers/$_offerId?offer_link=opaque',
        observer: observer,
        onPackageViewRead: () => reads += 1,
      );
      await tester.pump(const Duration(milliseconds: 50));
      expect(reads, 1);

      observer.emit(AuthHttpEvent.sessionExpired);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      expect(find.byType(SnackBar), findsNothing);
      expect(find.textContaining('Sessionen'), findsNothing);
      final location = router.routeInformationProvider.value.uri;
      expect(location.path, '/offers/$_offerId');
      expect(location.queryParameters['offer_link'], 'opaque');
      expect(reads, 2);
    },
  );

  testWidgets(
    'A protected page still shows the message and sign-in',
    (tester) async {
      final observer = AuthHttpObserver();
      final router = await _pumpApp(
        tester,
        initialLocation: RoutePath.home,
        observer: observer,
      );

      observer.emit(AuthHttpEvent.sessionExpired);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      expect(
        find.text('Sessionen har gått ut. Logga in igen.'),
        findsOneWidget,
      );
      expect(router.routeInformationProvider.value.uri.path, RoutePath.login);
    },
  );

  test('Only the offer page allows silent recovery', () {
    bool silent(String location) =>
        isPublicOfferLocationForSessionExpiry(Uri.parse(location));

    expect(silent('/offers/$_offerId'), isTrue);
    expect(silent('/offers/$_offerId?offer_link=opaque'), isTrue);
    expect(silent('/boot?redirect=%2Foffers%2F$_offerId'), isTrue);

    expect(silent('/offers'), isFalse);
    expect(silent('/home'), isFalse);
    expect(silent('/login?redirect=%2Foffers%2F$_offerId'), isFalse);
    expect(silent('/boot?redirect=%2Fhome'), isFalse);
    expect(silent(RoutePath.checkoutSpecialOfferAcquisition), isFalse);
  });

  test('The offer video appears only on the sales page', () {
    final users = Directory('lib')
        .listSync(recursive: true)
        .whereType<File>()
        .where((file) => file.path.endsWith('.dart'))
        .where(
          (file) => file.readAsStringSync().contains('SpecialOfferVideoHero('),
        )
        .map((file) => file.path.split(Platform.pathSeparator).last)
        .toSet();

    expect(users, {
      'special_offer_package_page.dart',
      'special_offer_video_hero.dart',
    });
  });
}

Future<GoRouter> _pumpApp(
  WidgetTester tester, {
  required String initialLocation,
  required AuthHttpObserver observer,
  VoidCallback? onPackageViewRead,
}) async {
  final router = GoRouter(
    initialLocation: initialLocation,
    routes: [
      GoRoute(
        path: RoutePath.home,
        name: AppRoute.home,
        builder: (context, state) => const Scaffold(body: Text('home')),
      ),
      GoRoute(
        path: RoutePath.login,
        name: AppRoute.login,
        builder: (context, state) => const Scaffold(body: Text('login')),
      ),
      GoRoute(
        path: RoutePath.specialOffer,
        name: AppRoute.specialOffer,
        builder: (context, state) => Scaffold(
          body: Consumer(
            builder: (context, ref, _) {
              ref.watch(specialOfferPackageViewProvider(_offerId));
              return const Text('offer');
            },
          ),
        ),
      ),
    ],
  );
  addTearDown(router.dispose);

  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        ...appShellRenderInputOverrides(),
        envInfoProvider.overrideWith((ref) => envInfoOk),
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'http://localhost',
            subscriptionsEnabled: false,
          ),
        ),
        backendAssetResolverProvider.overrideWith(
          (ref) => TestBackendAssetResolver(),
        ),
        authHttpObserverProvider.overrideWithValue(observer),
        appRouterProvider.overrideWithValue(router),
        specialOfferPackageViewProvider.overrideWith((ref, id) {
          onPackageViewRead?.call();
          throw StateError('Package view is not under test');
        }),
      ],
      child: const AveliApp(),
    ),
  );

  await tester.pump();
  await tester.pump(const Duration(milliseconds: 50));
  return router;
}
