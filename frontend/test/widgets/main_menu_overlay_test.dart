import 'dart:ui' show SemanticsRole;

import 'package:aveli/config/beta_flags.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/routing/route_session.dart';
import 'package:aveli/features/gift_cards/presentation/gift_purchase_button.dart';
import 'package:aveli/shared/navigation/main_menu_destination.dart';
import 'package:aveli/shared/widgets/brand_header.dart';
import 'package:aveli/shared/widgets/main_menu_button.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

final _trigger = find.byKey(const ValueKey('aveli-main-menu-button'));
Finder _row(MainMenuDestination item) =>
    find.byKey(ValueKey('aveli-main-menu-${item.name}'));

AppConfig _config({required bool purchases}) => AppConfig(
  apiBaseUrl: 'https://api.test',
  frontendBaseUrl: 'https://app.test',
  subscriptionsEnabled: purchases,
  betaFlags: const AveliBetaFlags(
    buildChannel: '',
    iosBeta: false,
    purchasesEnabled: true,
    premiumContentEnabled: true,
    teacherToolsEnabled: false,
    adminToolsEnabled: false,
  ),
);

Future<GoRouter> _launch(
  WidgetTester tester, {
  Size size = const Size(390, 780),
  double textScale = 1,
  bool restricted = false,
  List<Override> overrides = const [],
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);

  Widget build(BuildContext context, GoRouterState state) => Scaffold(
    body: Column(
      children: [
        BrandHeader(
          title: 'Hem',
          leading: const BackButton(),
          actions: [
            for (final label in ['Hem', 'Profil', 'Studio'])
              IconButton(
                tooltip: label,
                onPressed: () {},
                icon: const Icon(Icons.person),
              ),
          ],
          mainMenu: MainMenuButton.forRoute(context),
        ),
        Text(state.uri.toString()),
      ],
    ),
  );
  final router = GoRouter(
    initialLocation: RoutePath.home,
    routes: [
      GoRoute(path: RoutePath.home, name: AppRoute.home, builder: build),
      GoRoute(path: RoutePath.booking, name: AppRoute.booking, builder: build),
      GoRoute(path: RoutePath.login, name: AppRoute.login, builder: build),
      GoRoute(
        path: RoutePath.qualityAssurance,
        name: AppRoute.qualityAssurance,
        builder: build,
      ),
      GoRoute(
        path: RoutePath.checkoutMembership,
        name: AppRoute.checkoutMembership,
        builder: build,
      ),
      GoRoute(path: RoutePath.journey, name: AppRoute.journey, builder: build),
      GoRoute(
        path: RoutePath.giftPackages,
        name: AppRoute.giftPackages,
        builder: build,
      ),
    ],
  );
  addTearDown(router.dispose);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        learnerReleaseUiPolicyProvider.overrideWithValue(
          LearnerReleaseUiPolicy(freeLearnerIosRelease: restricted),
        ),
        ...overrides,
      ],
      child: MaterialApp.router(
        routerConfig: router,
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(
            context,
          ).copyWith(textScaler: TextScaler.linear(textScale)),
          child: child!,
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
  return router;
}

Future<void> _open(WidgetTester tester) async {
  await tester.tap(_trigger);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets(
    'all destinations fit, and the anchored menu closes on outside tap or Back',
    (tester) async {
      await _launch(tester);
      await _open(tester);
      expect(
        tester
            .getSemantics(find.bySemanticsLabel('Huvudmeny'))
            .getSemanticsData()
            .role,
        SemanticsRole.menu,
      );
      for (final item in MainMenuDestination.values) {
        expect(_row(item).hitTestable(), findsOneWidget);
        expect(tester.getSize(_row(item)).height, greaterThanOrEqualTo(48));
        expect(
          tester.getSemantics(_row(item)).getSemanticsData().role,
          SemanticsRole.menuItem,
        );
      }
      expect(
        tester.getTopRight(_row(MainMenuDestination.intro)).dy,
        greaterThan(tester.getBottomRight(_trigger).dy),
      );
      await tester.tapAt(const Offset(4, 180));
      await tester.pumpAndSettle();
      expect(_row(MainMenuDestination.intro), findsNothing);
      await _open(tester);
      await tester.binding.handlePopRoute();
      await tester.pumpAndSettle();
      expect(_row(MainMenuDestination.contact), findsNothing);
      expect(find.text(RoutePath.home), findsOneWidget);
    },
  );

  testWidgets('Session booking appears directly in the menu', (tester) async {
    await _launch(
      tester,
      overrides: [
        routeSessionSnapshotProvider.overrideWithValue(
          const RouteSessionSnapshot(
            entryState: null,
            isEntryStateLoading: false,
          ),
        ),
      ],
    );
    await _open(tester);
    expect(find.text('Boka Session'), findsOneWidget);
    await tester.tap(_row(MainMenuDestination.booking));
    await tester.pumpAndSettle();
    final destination = identical(0, 0.0)
        ? '/booking?vy=bolag'
        : Uri(
            path: RoutePath.login,
            queryParameters: {'redirect': '/booking?vy=bolag'},
          ).toString();
    expect(find.text(destination), findsOneWidget);
  });

  testWidgets('keyboard moves row focus, Escape returns to Meny', (
    tester,
  ) async {
    await _launch(tester);
    await _open(tester);
    await tester.sendKeyEvent(LogicalKeyboardKey.arrowDown);
    await tester.pumpAndSettle();
    final focused = FocusManager.instance.primaryFocus!.context!;
    expect(
      focused.findAncestorWidgetOfExactType<TextButton>()?.key,
      const ValueKey('aveli-main-menu-education'),
    );
    await tester.sendKeyEvent(LogicalKeyboardKey.escape);
    await tester.pumpAndSettle();
    expect(_row(MainMenuDestination.intro), findsNothing);
    expect(tester.widget<TextButton>(_trigger).focusNode!.hasFocus, isTrue);
  });

  testWidgets(
    'resizing while navigation removes a closing menu source is safe',
    (tester) async {
      final router = await _launch(tester);
      await _open(tester);
      await tester.tap(_row(MainMenuDestination.quality));
      router.go(RoutePath.checkoutMembership);
      tester.view.physicalSize = const Size(440, 720);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 80));
      expect(tester.takeException(), isNull);
      await tester.pumpAndSettle();
      expect(find.text(RoutePath.checkoutMembership), findsOneWidget);
      expect(_row(MainMenuDestination.quality), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'large text on a small viewport can scroll to every row and open a destination',
    (tester) async {
      await _launch(tester, size: const Size(320, 470), textScale: 2.4);
      expect(tester.getSize(_trigger).height, greaterThanOrEqualTo(48));
      await _open(tester);
      for (final item in MainMenuDestination.values) {
        await tester.ensureVisible(_row(item));
        await tester.pumpAndSettle();
        expect(_row(item).hitTestable(), findsOneWidget);
      }
      await tester.ensureVisible(_row(MainMenuDestination.quality));
      await tester.tap(_row(MainMenuDestination.quality));
      await tester.pumpAndSettle();
      expect(find.text(RoutePath.qualityAssurance), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  for (final (name, now, purchases, expected) in [
    (
      "December's list during the Advent campaign",
      DateTime.utc(2026, 12, 4),
      true,
      RoutePath.giftPackages,
    ),
    (
      'its own page after the campaign',
      DateTime.utc(2027, 1, 2),
      true,
      '${RoutePath.journey}?section=offers',
    ),
    (
      'its own page in December where purchases are off',
      DateTime.utc(2026, 12, 4),
      false,
      '${RoutePath.journey}?section=offers',
    ),
  ]) {
    testWidgets('the offers entry opens $name', (tester) async {
      await _launch(
        tester,
        overrides: [
          appConfigProvider.overrideWithValue(_config(purchases: purchases)),
          giftClockProvider.overrideWithValue(() => now),
        ],
      );
      await _open(tester);
      await tester.tap(_row(MainMenuDestination.offers));
      await tester.pumpAndSettle();
      expect(find.text(expected), findsOneWidget);
      expect(_row(MainMenuDestination.offers), findsNothing);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('restricted review hides offers, and checkout owns its header', (
    tester,
  ) async {
    final router = await _launch(tester, restricted: true);
    await _open(tester);
    expect(_row(MainMenuDestination.offers), findsNothing);
    expect(_row(MainMenuDestination.contact), findsOneWidget);
    await tester.binding.handlePopRoute();
    router.go(RoutePath.checkoutMembership);
    await tester.pumpAndSettle();
    expect(_trigger, findsNothing);
  });
}
