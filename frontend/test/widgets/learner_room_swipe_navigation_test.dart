import 'dart:io';
import 'dart:ui' show SemanticsAction;

import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/shared/navigation/learner_room_navigation.dart';
import 'package:aveli/shared/widgets/learner_room_swipe_navigation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

const _bodyKey = ValueKey<String>('swipe-test-body');
const _focusTargetKey = ValueKey<String>('swipe-test-focus-target');
const _textFieldKey = ValueKey<String>('swipe-test-text-field');

void main() {
  group('LearnerRoomSwipeNavigation', () {
    testWidgets('flag false disables gestures and semantics', (tester) async {
      final router = await _pumpHarness(
        tester,
        flagEnabled: false,
        width: 600,
        initialLocation: RoutePath.home,
      );

      expect(find.byKey(learnerRoomSwipeNavigationSemanticsKey), findsNothing);
      expect(find.byKey(learnerRoomSwipeNextEdgeKey), findsNothing);

      await _dragRightEdgeLeft(tester);
      await tester.pumpAndSettle();

      expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
      expect(router.canPop(), isFalse);
    });

    testWidgets('width 600 enables when flag and route are eligible', (
      tester,
    ) async {
      await _pumpHarness(
        tester,
        flagEnabled: true,
        width: 600,
        initialLocation: RoutePath.home,
      );

      expect(
        find.byKey(learnerRoomSwipeNavigationSemanticsKey),
        findsOneWidget,
      );
      expect(find.byKey(learnerRoomSwipeNextEdgeKey), findsOneWidget);
      expect(find.byKey(learnerRoomSwipePreviousEdgeKey), findsNothing);

      final semantics = tester.getSemantics(
        find.byKey(learnerRoomSwipeNavigationSemanticsKey),
      );
      expect(semantics.value, AppRoute.home);
      expect(
        semantics.getSemanticsData().hasAction(SemanticsAction.increase),
        isTrue,
      );
      expect(
        semantics.getSemanticsData().hasAction(SemanticsAction.decrease),
        isFalse,
      );
    });

    testWidgets('width 601 disables room swipe behavior', (tester) async {
      await _pumpHarness(
        tester,
        flagEnabled: true,
        width: 601,
        initialLocation: RoutePath.home,
      );

      expect(find.byKey(learnerRoomSwipeNavigationSemanticsKey), findsNothing);
      expect(find.byKey(learnerRoomSwipeNextEdgeKey), findsNothing);
    });

    testWidgets('excluded routes never mount swipe behavior', (tester) async {
      final router = await _pumpHarness(
        tester,
        flagEnabled: true,
        width: 600,
        initialLocation: RoutePath.lessonWithId('lesson-1'),
      );

      expect(find.byKey(learnerRoomSwipeNavigationSemanticsKey), findsNothing);
      expect(find.byKey(learnerRoomSwipeNextEdgeKey), findsNothing);

      await _dragRightEdgeLeft(tester);
      await tester.pumpAndSettle();

      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.lessonWithId('lesson-1'),
      );
    });

    testWidgets('right-edge left drag navigates to next room with goNamed', (
      tester,
    ) async {
      final router = await _pumpHarness(
        tester,
        flagEnabled: true,
        width: 600,
        initialLocation: RoutePath.home,
      );

      await _dragRightEdgeLeft(tester);
      await tester.pumpAndSettle();

      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.courseCatalog,
      );
      expect(router.canPop(), isFalse);
    });

    testWidgets('left-edge right drag navigates to previous room', (
      tester,
    ) async {
      final router = await _pumpHarness(
        tester,
        flagEnabled: true,
        width: 600,
        initialLocation: RoutePath.journey,
      );

      await _dragLeftEdgeRight(tester);
      await tester.pumpAndSettle();

      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.courseCatalog,
      );
      expect(router.canPop(), isFalse);
    });

    testWidgets('short center and vertical drags do nothing', (tester) async {
      final router = await _pumpHarness(
        tester,
        flagEnabled: true,
        width: 600,
        initialLocation: RoutePath.home,
      );

      await tester.dragFrom(const Offset(599, 300), const Offset(-40, 0));
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.path, RoutePath.home);

      await tester.dragFrom(const Offset(300, 300), const Offset(-120, 0));
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.path, RoutePath.home);

      await tester.dragFrom(const Offset(599, 300), const Offset(-100, 120));
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
    });

    testWidgets('text-field focus suppresses keyboard and gesture navigation', (
      tester,
    ) async {
      final router = await _pumpHarness(
        tester,
        flagEnabled: true,
        width: 600,
        initialLocation: RoutePath.home,
        childBuilder: (routeName) =>
            const TextField(key: _textFieldKey, autofocus: true),
      );
      await tester.pumpAndSettle();

      expect(FocusManager.instance.primaryFocus, isNotNull);

      await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.path, RoutePath.home);

      await _dragRightEdgeLeft(tester);
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
    });

    testWidgets('keyboard arrows navigate when an ordinary child has focus', (
      tester,
    ) async {
      final router = await _pumpHarness(
        tester,
        flagEnabled: true,
        width: 600,
        initialLocation: RoutePath.home,
        childBuilder: (routeName) => const Focus(
          autofocus: true,
          child: Text('focus target', key: _focusTargetKey),
        ),
      );
      await tester.pumpAndSettle();

      await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
      await tester.pumpAndSettle();

      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.courseCatalog,
      );
      expect(router.canPop(), isFalse);
    });

    test('source guard enforces route authority constraints', () {
      final source = File(
        'lib/shared/widgets/learner_room_swipe_navigation.dart',
      ).readAsStringSync();

      expect(source, contains('.goNamed('));
      expect(source, isNot(contains('pushNamed')));
      expect(source, isNot(contains('Navigator.of')));
      expect(source, isNot(contains('PageView')));
      expect(source, isNot(contains('ShellRoute')));
    });
  });
}

Future<GoRouter> _pumpHarness(
  WidgetTester tester, {
  required bool flagEnabled,
  required double width,
  required String initialLocation,
  Widget Function(String routeName)? childBuilder,
}) async {
  tester.view.physicalSize = Size(width, 800);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);

  final router = GoRouter(
    initialLocation: initialLocation,
    routes: [
      for (final routeName in learnerRoomSwipeRouteOrder)
        GoRoute(
          path: _routePathFor(routeName),
          name: routeName,
          builder: (context, state) => _SwipeHarnessPage(
            routeName: routeName,
            childBuilder: childBuilder,
          ),
        ),
      GoRoute(
        path: RoutePath.lesson,
        name: AppRoute.lesson,
        builder: (context, state) => _SwipeHarnessPage(
          routeName: AppRoute.lesson,
          childBuilder: childBuilder,
        ),
      ),
    ],
  );
  addTearDown(router.dispose);

  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        learnerRoomSwipeNavigationEnabledProvider.overrideWithValue(
          flagEnabled,
        ),
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  await tester.pump();
  return router;
}

class _SwipeHarnessPage extends StatelessWidget {
  const _SwipeHarnessPage({required this.routeName, this.childBuilder});

  final String routeName;
  final Widget Function(String routeName)? childBuilder;

  @override
  Widget build(BuildContext context) {
    return Material(
      child: SizedBox.expand(
        child: LearnerRoomSwipeNavigation(
          routeName: routeName,
          child:
              childBuilder?.call(routeName) ??
              Center(child: Text(routeName, key: _bodyKey)),
        ),
      ),
    );
  }
}

String _routePathFor(String routeName) {
  return switch (routeName) {
    AppRoute.home => RoutePath.home,
    AppRoute.courseCatalog => RoutePath.courseCatalog,
    AppRoute.journey => RoutePath.journey,
    AppRoute.community => RoutePath.community,
    AppRoute.profile => RoutePath.profile,
    AppRoute.settings => RoutePath.settings,
    AppRoute.booking => RoutePath.booking,
    AppRoute.tarot => RoutePath.tarot,
    _ => throw ArgumentError.value(routeName, 'routeName'),
  };
}

Future<void> _dragRightEdgeLeft(WidgetTester tester) async {
  await tester.dragFrom(const Offset(599, 300), const Offset(-100, 0));
}

Future<void> _dragLeftEdgeRight(WidgetTester tester) async {
  await tester.dragFrom(const Offset(1, 300), const Offset(100, 0));
}
