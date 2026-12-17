import 'dart:async';

import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/media/runtime/ambient_media_runtime_controller.dart';
import 'package:aveli/shared/media/runtime/ambient_media_shell_host.dart';
import 'package:aveli/shared/navigation/learner_room_navigation.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/brand_header.dart';
import 'package:aveli/shared/widgets/learner_room_container.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

const _bodyKey = ValueKey<String>('learner-room-test-body');
const _ambientKey = ValueKey<String>('learner-room-test-ambient');

void main() {
  group('LearnerRoomContainerGate', () {
    testWidgets('authenticated home renders exactly one container', (
      tester,
    ) async {
      await _pumpHarness(
        tester,
        initialLocation: RoutePath.home,
        canEnterApp: true,
      );

      expect(find.byType(LearnerRoomContainer), findsOneWidget);
      expect(find.byKey(learnerRoomContainerKey), findsOneWidget);
      final container = tester.widget<LearnerRoomContainer>(
        find.byType(LearnerRoomContainer),
      );
      expect(container.routeName, AppRoute.home);
    });

    testWidgets('course catalog and journey require app-entry context', (
      tester,
    ) async {
      await _pumpHarness(
        tester,
        initialLocation: RoutePath.courseCatalog,
        canEnterApp: false,
      );
      expect(find.byType(LearnerRoomContainer), findsNothing);

      await _pumpHarness(
        tester,
        initialLocation: RoutePath.courseCatalog,
        canEnterApp: true,
      );
      expect(find.byType(LearnerRoomContainer), findsOneWidget);
      expect(
        tester
            .widget<LearnerRoomContainer>(find.byType(LearnerRoomContainer))
            .routeName,
        AppRoute.courseCatalog,
      );

      await _pumpHarness(
        tester,
        initialLocation: RoutePath.journey,
        canEnterApp: false,
      );
      expect(find.byType(LearnerRoomContainer), findsNothing);

      await _pumpHarness(
        tester,
        initialLocation: RoutePath.journey,
        canEnterApp: true,
      );
      expect(find.byType(LearnerRoomContainer), findsOneWidget);
      expect(
        tester
            .widget<LearnerRoomContainer>(find.byType(LearnerRoomContainer))
            .routeName,
        AppRoute.journey,
      );
    });

    testWidgets('excluded hybrid and public routes bypass the container', (
      tester,
    ) async {
      for (final location in [
        RoutePath.lessonWithId('lesson-1'),
        RoutePath.teacherEditor,
        RoutePath.courseWithSlug('example-course'),
        RoutePath.landingRoot,
      ]) {
        await _pumpHarness(
          tester,
          initialLocation: location,
          canEnterApp: true,
        );
        expect(
          find.byType(LearnerRoomContainer),
          findsNothing,
          reason: '$location must bypass the transparent room container.',
        );
      }
    });

    testWidgets('wraps only page body below ambient media shell', (
      tester,
    ) async {
      await _pumpHarness(
        tester,
        initialLocation: RoutePath.home,
        canEnterApp: true,
      );

      final containerFinder = find.byType(LearnerRoomContainer);
      expect(containerFinder, findsOneWidget);
      expect(
        find.descendant(
          of: containerFinder,
          matching: find.byType(BrandHeader),
        ),
        findsNothing,
      );
      expect(
        find.descendant(of: containerFinder, matching: find.byKey(_ambientKey)),
        findsNothing,
      );
      expect(
        find.descendant(of: containerFinder, matching: find.byKey(_bodyKey)),
        findsOneWidget,
      );
    });

    testWidgets('does not add semantic widgets around the body', (
      tester,
    ) async {
      final semanticsHandle = tester.ensureSemantics();
      try {
        await _pumpHarness(
          tester,
          initialLocation: RoutePath.home,
          canEnterApp: true,
        );

        final containerFinder = find.byType(LearnerRoomContainer);
        expect(containerFinder, findsOneWidget);
        expect(
          find.descendant(
            of: containerFinder,
            matching: find.byType(Semantics),
          ),
          findsNothing,
        );
        expect(tester.getSemantics(find.byKey(_bodyKey)).label, AppRoute.home);
      } finally {
        semanticsHandle.dispose();
      }
    });

    testWidgets('body header and ambient geometry are stable', (tester) async {
      await _pumpHarness(
        tester,
        initialLocation: RoutePath.home,
        canEnterApp: false,
      );
      final withoutContainer = _geometrySnapshot(tester);
      expect(find.byType(LearnerRoomContainer), findsNothing);

      await _pumpHarness(
        tester,
        initialLocation: RoutePath.home,
        canEnterApp: true,
      );
      final withContainer = _geometrySnapshot(tester);
      expect(find.byType(LearnerRoomContainer), findsOneWidget);

      expect(withContainer.header, withoutContainer.header);
      expect(withContainer.ambient, withoutContainer.ambient);
      expect(withContainer.body, withoutContainer.body);
    });

    testWidgets('missing GoRouterState returns the child directly', (
      tester,
    ) async {
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            learnerRoomContainerCanEnterAppProvider.overrideWithValue(true),
          ],
          child: const MaterialApp(
            home: LearnerRoomContainerGate(
              child: Text('body-without-router', key: _bodyKey),
            ),
          ),
        ),
      );

      expect(find.byType(LearnerRoomContainer), findsNothing);
      expect(find.byKey(_bodyKey), findsOneWidget);
    });
  });
}

Future<void> _pumpHarness(
  WidgetTester tester, {
  required String initialLocation,
  required bool canEnterApp,
}) async {
  final pendingLogo = Completer<BrandLogoRenderInput>();
  final router = GoRouter(initialLocation: initialLocation, routes: _routes);
  addTearDown(router.dispose);

  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        brandLogoRenderInputProvider.overrideWith((_) => pendingLogo.future),
        learnerRoomContainerCanEnterAppProvider.overrideWithValue(canEnterApp),
        learnerRoomSwipeNavigationEnabledProvider.overrideWithValue(false),
        ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
        ambientMediaShellRenderBuilderProvider.overrideWithValue(
          (context, state) => const SizedBox(
            key: _ambientKey,
            height: 32,
            child: Text('ambient'),
          ),
        ),
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 50));
}

final List<RouteBase> _routes = [
  GoRoute(
    path: RoutePath.landingRoot,
    name: AppRoute.landingRoot,
    builder: (context, state) =>
        const _HarnessPage(routeName: AppRoute.landingRoot),
  ),
  GoRoute(
    path: RoutePath.home,
    name: AppRoute.home,
    builder: (context, state) => const _HarnessPage(routeName: AppRoute.home),
  ),
  GoRoute(
    path: RoutePath.courseCatalog,
    name: AppRoute.courseCatalog,
    builder: (context, state) =>
        const _HarnessPage(routeName: AppRoute.courseCatalog),
  ),
  GoRoute(
    path: RoutePath.journey,
    name: AppRoute.journey,
    builder: (context, state) =>
        const _HarnessPage(routeName: AppRoute.journey),
  ),
  GoRoute(
    path: RoutePath.lesson,
    name: AppRoute.lesson,
    builder: (context, state) => const _HarnessPage(routeName: AppRoute.lesson),
  ),
  GoRoute(
    path: RoutePath.teacherEditor,
    name: AppRoute.teacherEditor,
    builder: (context, state) =>
        const _HarnessPage(routeName: AppRoute.teacherEditor),
  ),
  GoRoute(
    path: RoutePath.course,
    name: AppRoute.course,
    builder: (context, state) => const _HarnessPage(routeName: AppRoute.course),
  ),
];

class _HarnessPage extends StatelessWidget {
  const _HarnessPage({required this.routeName});

  final String routeName;

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      title: routeName,
      disableBack: true,
      showHomeAction: false,
      neutralBackground: true,
      useBasePage: false,
      contentPadding: EdgeInsets.zero,
      body: Center(child: Text(routeName, key: _bodyKey)),
    );
  }
}

_GeometrySnapshot _geometrySnapshot(WidgetTester tester) {
  return _GeometrySnapshot(
    header: tester.getRect(find.byType(BrandHeader)),
    ambient: tester.getRect(find.byKey(_ambientKey)),
    body: tester.getRect(find.byKey(_bodyKey)),
  );
}

class _GeometrySnapshot {
  const _GeometrySnapshot({
    required this.header,
    required this.ambient,
    required this.body,
  });

  final Rect header;
  final Rect ambient;
  final Rect body;
}
