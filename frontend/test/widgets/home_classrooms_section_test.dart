import 'dart:convert';
import 'dart:ui' show Tristate;

import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/features/home/data/home_entry_view_repository.dart';
import 'package:aveli/features/home/home_entry_view_startup_trace.dart';
import 'package:aveli/features/home/widgets/home_classrooms_section.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/go_router_back_button.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

const _homeClassroomsSurfaceKey = ValueKey<String>('home-classrooms-surface');
const _homeClassroomsToggleKey = ValueKey<String>('home-classrooms-toggle');
const _homeClassroomsListKey = ValueKey<String>('home-classrooms-list');
const _homeClassroomsAffordanceKey = ValueKey<String>(
  'home-classrooms-expand-affordance',
);
const _homeClassroomsCollapsedSurfaceHeight = 66.0;
const _homeClassroomsCollapsedToggleHeight = 44.0;
const _homeClassroomsLayoutTolerance = 0.5;

void main() {
  testWidgets(
    'Home Classroom navigation preserves web reload location and native back',
    (tester) async {
      final classrooms = [_classroom(id: 'first', title: 'First Family')];
      await _pumpHomeClassrooms(
        tester,
        classrooms,
        size: const Size(390, 760),
      );
      await tester.tap(
        find.byKey(const ValueKey<String>('home-classroom-card-first')),
      );
      await tester.pumpAndSettle();

      final router = GoRouter.of(tester.element(find.text('Opened first')));
      final browserLocation = router.routeInformationParser
          .restoreRouteInformation(router.routerDelegate.currentConfiguration)!
          .uri;
      expect(browserLocation.path, kIsWeb ? '/classrooms/first' : '/');
      expect(router.canPop(), !kIsWeb);

      if (kIsWeb) {
        await _pumpHomeClassrooms(
          tester,
          classrooms,
          size: const Size(390, 760),
          initialLocation: browserLocation.toString(),
        );
        expect(find.text('Opened first'), findsOneWidget);
      }

      await tester.tap(find.byType(GoRouterBackButton));
      await tester.pumpAndSettle();
      expect(find.text('First Family'), findsOneWidget);
      expect(find.text('Opened first'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'S13/§3 · the gateway is EXPANDED by default at three or fewer visible, '
    'and the user can still collapse it',
    (tester) async {
      await _pumpHomeClassrooms(tester, [
        _classroom(id: 'a', title: 'Alpha Family', orderIndex: 0),
        _classroom(id: 'b', title: 'Beta Family', orderIndex: 1),
        _classroom(id: 'c', title: 'Gamma Family', orderIndex: 2),
        _classroom(id: 'hidden', title: 'Hidden Family', visibility: 'hidden'),
      ], size: const Size(390, 760));

      expect(find.byKey(_homeClassroomsListKey), findsOneWidget);
      expect(find.text('Alpha Family'), findsOneWidget);
      expect(find.text('Gamma Family'), findsOneWidget);
      expect(find.text('Hidden Family'), findsNothing);

      await tester.tap(find.byKey(_homeClassroomsToggleKey));
      await tester.pumpAndSettle();
      expect(find.byKey(_homeClassroomsListKey), findsNothing);
      expect(find.text('Alpha Family'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'S13/§3 · the gateway is COLLAPSED by default above three visible',
    (tester) async {
      await _pumpHomeClassrooms(tester, [
        for (var i = 0; i < 4; i++)
          _classroom(id: 'c$i', title: 'Family $i', orderIndex: i),
      ], size: const Size(390, 760));

      expect(find.byKey(_homeClassroomsListKey), findsNothing);
      expect(find.text('Family 0'), findsNothing);

      await tester.tap(find.byKey(_homeClassroomsToggleKey));
      await tester.pumpAndSettle();
      expect(find.byKey(_homeClassroomsListKey), findsOneWidget);
      expect(find.text('Family 0'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('Home Classroom gateway expands to names only', (tester) async {
    await _pumpHomeClassrooms(
      tester,
      _aboveExpandedDefault([
        _classroom(
          id: 'second',
          title: 'Second Family',
          orderIndex: 1,
          courseCount: 1,
        ),
        _classroom(
          id: 'first',
          title: 'First Family',
          orderIndex: 0,
          courseCount: 2,
          attentionCount: 3,
        ),
        _classroom(id: 'hidden', title: 'Hidden Family', visibility: 'hidden'),
      ]),
      size: const Size(390, 760),
    );

    expect(find.byType(GlassCard), findsOneWidget);
    expect(find.byKey(_homeClassroomsSurfaceKey), findsOneWidget);
    expect(find.text('Klassrum'), findsOneWidget);
    expect(find.text('First Family'), findsNothing);
    expect(find.text('Second Family'), findsNothing);
    expect(find.text('Hidden Family'), findsNothing);
    _expectNoHomeClassroomMetadata();

    await tester.tap(find.byKey(_homeClassroomsToggleKey));
    await tester.pumpAndSettle();

    expect(find.byKey(_homeClassroomsListKey), findsOneWidget);
    expect(find.text('First Family'), findsOneWidget);
    expect(find.text('Second Family'), findsOneWidget);
    expect(find.text('Hidden Family'), findsNothing);
    _expectNoHomeClassroomMetadata();

    _expectCenteredHorizontally(
      tester,
      find.text('Klassrum'),
      find.byKey(_homeClassroomsSurfaceKey),
      label: 'title',
    );

    expect(
      tester.getTopLeft(find.text('First Family')).dy,
      lessThan(tester.getTopLeft(find.text('Second Family')).dy),
    );

    await tester.tap(
      find.byKey(const ValueKey<String>('home-classroom-card-first')),
    );
    await tester.pumpAndSettle();

    expect(find.text('Opened first'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'Home Classroom affordance is decorative and preserves collapsed layout',
    (tester) async {
      final semantics = tester.ensureSemantics();
      try {
        await _pumpHomeClassrooms(
          tester,
          _aboveExpandedDefault([
            _classroom(id: 'first', title: 'First Family'),
          ]),
          size: const Size(390, 760),
        );

        final surfaceFinder = find.byKey(_homeClassroomsSurfaceKey);
        final toggleFinder = find.byKey(_homeClassroomsToggleKey);
        final affordanceFinder = find.byKey(_homeClassroomsAffordanceKey);

        expect(find.byIcon(Icons.keyboard_arrow_down_rounded), findsOneWidget);
        expect(find.byIcon(Icons.keyboard_arrow_up_rounded), findsNothing);
        expect(affordanceFinder, findsOneWidget);
        expect(find.byType(InkWell), findsOneWidget);
        _expectCollapsedAffordanceLayout(tester);
        _expectToggleSemantics(tester, isToggled: false);

        final collapsedToggleHeight = tester.getSize(toggleFinder).height;

        await tester.tap(toggleFinder);
        await tester.pumpAndSettle();

        expect(find.byIcon(Icons.keyboard_arrow_down_rounded), findsNothing);
        expect(find.byIcon(Icons.keyboard_arrow_up_rounded), findsOneWidget);
        expect(affordanceFinder, findsOneWidget);
        expect(
          tester.getSize(toggleFinder).height,
          closeTo(collapsedToggleHeight, _homeClassroomsLayoutTolerance),
        );
        _expectCenteredHorizontally(
          tester,
          find.text('Klassrum'),
          surfaceFinder,
          label: 'expanded title',
        );
        _expectCenteredHorizontally(
          tester,
          affordanceFinder,
          surfaceFinder,
          label: 'expanded affordance',
        );
        _expectToggleSemantics(tester, isToggled: true);
        _expectNoHomeClassroomMetadata();
        expect(tester.takeException(), isNull);
      } finally {
        semantics.dispose();
      }
    },
  );

  testWidgets(
    'Home Classroom gateway does not make non-openable entries clickable',
    (tester) async {
      await _pumpHomeClassrooms(
        tester,
        _aboveExpandedDefault([
          _classroom(
            id: 'locked',
            title: 'Locked Family',
            actionType: 'unavailable',
          ),
        ]),
        size: const Size(390, 760),
      );

      expect(find.text('Locked Family'), findsNothing);

      await tester.tap(find.byKey(_homeClassroomsToggleKey));
      await tester.pumpAndSettle();

      expect(find.text('Locked Family'), findsOneWidget);
      expect(find.text('Ej tillgängligt'), findsNothing);

      await tester.tap(
        find.byKey(const ValueKey<String>('home-classroom-card-locked')),
      );
      await tester.pumpAndSettle();

      expect(find.text('Opened locked'), findsNothing);
      expect(find.text('Locked Family'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'Home renders one blue Join Presence for the canonical Gathering identity',
    (tester) async {
      const gatheringId = 'gathering-live-1';
      const joinPresence = HomeEntryJoinPresence(
        joinPresenceId: 'join_presence:$gatheringId',
        gatheringId: gatheringId,
        styleToken: 'constellation.blue',
        semanticColor: 'blue',
      );
      await _pumpHomeClassrooms(
        tester,
        _aboveExpandedDefault([
          _classroom(
            id: 'live',
            title: 'Live Family',
            joinPresence: joinPresence,
          ),
          _classroom(id: 'other', title: 'Other Family'),
        ]),
        size: const Size(390, 760),
      );

      await tester.tap(find.byKey(_homeClassroomsToggleKey));
      await tester.pumpAndSettle();

      expect(
        find.byKey(
          const ValueKey<String>(
            'home-join-presence-join_presence:$gatheringId',
          ),
        ),
        findsOneWidget,
      );
      expect(
        find.byWidgetPredicate(
          (widget) =>
              widget is Semantics &&
              widget.properties.label == 'Liveklassrum kan öppnas',
        ),
        findsOneWidget,
      );
      final indicator = tester.widget<DecoratedBox>(
        find.byKey(
          const ValueKey<String>(
            'home-join-presence-join_presence:$gatheringId',
          ),
        ),
      );
      final decoration = indicator.decoration as BoxDecoration;
      expect(decoration.color, kBrandAzure);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'Home Classroom gateway keeps the same semantics across responsive sizes',
    (tester) async {
      final classrooms = _aboveExpandedDefault([
        _classroom(id: 'one', title: 'One Family', orderIndex: 0),
        _classroom(id: 'two', title: 'Two Family', orderIndex: 1),
      ]);

      await _pumpHomeClassrooms(tester, classrooms, size: const Size(390, 760));

      expect(find.text('Klassrum'), findsOneWidget);
      expect(find.text('One Family'), findsNothing);
      _expectCollapsedAffordanceLayout(tester);
      await tester.tap(find.byKey(_homeClassroomsToggleKey));
      await tester.pumpAndSettle();
      expect(find.text('One Family'), findsOneWidget);
      expect(find.text('Two Family'), findsOneWidget);
      _expectNoHomeClassroomMetadata();
      expect(tester.takeException(), isNull);

      await _pumpHomeClassrooms(tester, classrooms, size: const Size(920, 760));

      expect(find.text('Klassrum'), findsOneWidget);
      expect(find.text('One Family'), findsNothing);
      _expectCollapsedAffordanceLayout(tester);
      await tester.tap(find.byKey(_homeClassroomsToggleKey));
      await tester.pumpAndSettle();
      expect(find.text('One Family'), findsOneWidget);
      expect(find.text('Two Family'), findsOneWidget);
      _expectNoHomeClassroomMetadata();
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('Home Classroom affordance stays centered on tablet width', (
    tester,
  ) async {
    await _pumpHomeClassrooms(
      tester,
      _aboveExpandedDefault([
        _classroom(id: 'one', title: 'One Family', orderIndex: 0),
        _classroom(id: 'two', title: 'Two Family', orderIndex: 1),
      ]),
      size: const Size(768, 760),
    );

    _expectCollapsedAffordanceLayout(tester);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'Home Classroom trace separates entry visibility from expanded list visibility',
    (tester) async {
      final originalDebugPrint = debugPrint;
      final events = <Map<String, Object?>>[];
      debugPrint = (String? message, {int? wrapWidth}) {
        if (message == null || message.trim().isEmpty) return;
        events.add(Map<String, Object?>.from(jsonDecode(message) as Map));
      };
      AveliObservability.resetForTesting(
        startupTraceId: 'trace_classrooms_widget',
        sessionId: 'session_classrooms_widget',
        bootAttemptId: 'attempt_classrooms_widget',
      );
      HomeEntryViewStartupTrace.resetForTesting();
      HomeEntryViewStartupTrace.overrideEnabledForTesting(true);
      addTearDown(() {
        HomeEntryViewStartupTrace.overrideEnabledForTesting(null);
        HomeEntryViewStartupTrace.resetForTesting();
      });

      try {
        await _pumpHomeClassrooms(
          tester,
          _aboveExpandedDefault([
            _classroom(id: 'first', title: 'First Family'),
          ]),
          size: const Size(390, 760),
        );

        expect(_eventNames(events), contains('home.classroom.first_render'));
        expect(
          _eventNames(events),
          contains('home.classroom.entry.meaningful_visible'),
        );
        expect(
          _eventNames(events),
          isNot(contains('home.classroom.list.meaningful_visible')),
        );

        await tester.tap(find.byKey(_homeClassroomsToggleKey));
        await tester.pumpAndSettle();

        expect(
          _eventNames(events),
          contains('home.classroom.list.first_render'),
        );
        expect(
          _eventNames(events),
          contains('home.classroom.list.meaningful_visible'),
        );
        expect(
          _eventNames(events),
          contains('home.classroom.list.interactive'),
        );
      } finally {
        debugPrint = originalDebugPrint;
      }
    },
  );

  testWidgets('Home Classroom names stay readable with large text', (
    tester,
  ) async {
    await _pumpHomeClassrooms(
      tester,
      _aboveExpandedDefault([
        _classroom(
          id: 'long',
          title:
              'A very long Course Family Classroom name that should stay readable',
          courseCount: 12,
          attentionCount: 1,
        ),
      ]),
      size: const Size(390, 760),
      textScaler: const TextScaler.linear(1.25),
    );

    await tester.tap(find.byKey(_homeClassroomsToggleKey));
    await tester.pumpAndSettle();

    expect(find.textContaining('very long Course Family'), findsOneWidget);
    expect(find.text('12 kurser'), findsNothing);
    expect(find.text('Nytt'), findsNothing);
    expect(tester.takeException(), isNull);
  });
}

List<HomeEntryClassroom> _aboveExpandedDefault(List<HomeEntryClassroom> named) {
  final padded = [...named];
  var i = 0;
  while (padded.where((entry) => entry.isVisible).length <=
      kHomeClassroomsExpandedByDefaultMax) {
    padded.add(
      _classroom(
        id: 'filler-$i',
        title: 'Filler Family $i',
        orderIndex: 900 + i,
      ),
    );
    i += 1;
  }
  return padded;
}

Future<void> _pumpHomeClassrooms(
  WidgetTester tester,
  List<HomeEntryClassroom> classrooms, {
  required Size size,
  TextScaler? textScaler,
  String initialLocation = '/',
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);

  final router = GoRouter(
    initialLocation: initialLocation,
    routes: [
      GoRoute(
        path: '/',
        name: AppRoute.home,
        builder: (context, state) => Scaffold(
          body: SingleChildScrollView(
            child: Padding(
              padding: const EdgeInsets.all(20),
              child: HomeClassroomsSection(classrooms: classrooms),
            ),
          ),
        ),
      ),
      GoRoute(
        path: '/classrooms/:classroomId',
        name: AppRoute.classroom,
        builder: (context, state) => ProviderScope(
          child: Scaffold(
            appBar: AppBar(leading: const GoRouterBackButton()),
            body: Text('Opened ${state.pathParameters['classroomId']}'),
          ),
        ),
      ),
    ],
  );
  addTearDown(router.dispose);

  await tester.pumpWidget(
    MaterialApp.router(
      routerConfig: router,
      builder: textScaler == null
          ? null
          : (context, child) {
              return MediaQuery(
                data: MediaQuery.of(context).copyWith(textScaler: textScaler),
                child: child!,
              );
            },
    ),
  );
  await tester.pumpAndSettle();
}

HomeEntryClassroom _classroom({
  required String id,
  required String title,
  String visibility = 'visible',
  int orderIndex = 0,
  int courseCount = 1,
  int attentionCount = 0,
  String actionType = 'open_classroom',
  HomeEntryJoinPresence? joinPresence,
}) {
  return HomeEntryClassroom(
    classroomId: id,
    courseGroupId: 'family-$id',
    title: title,
    visibility: visibility,
    orderIndex: orderIndex,
    authorizedCourseCount: courseCount,
    notificationIndicator: HomeEntryClassroomNotificationIndicator(
      state: attentionCount > 0 ? 'available' : 'none',
      count: attentionCount,
      reasonCode: attentionCount > 0
          ? 'classroom_attention_available'
          : 'notification_indicator_none',
    ),
    joinPresence: joinPresence,
    action: HomeEntryClassroomAction(
      type: actionType,
      classroomId: id,
      route: '/classrooms/$id',
    ),
  );
}

void _expectNoHomeClassroomMetadata() {
  expect(find.text('Kursfamiljernas rum'), findsNothing);
  expect(find.text('Kursfamiljens klassrum'), findsNothing);
  expect(find.text('2 kurser'), findsNothing);
  expect(find.text('1 kurs'), findsNothing);
  expect(find.text('Nytt'), findsNothing);
  expect(find.text('Öppet'), findsNothing);
  expect(find.text('Ej tillgängligt'), findsNothing);
  expect(find.text('Öppna'), findsNothing);
  expect(find.text('Lärartavla'), findsNothing);
  expect(find.text('Samtal'), findsNothing);
  expect(find.text('Kursmaterial'), findsNothing);
  expect(find.text('Replay'), findsNothing);
  expect(find.text('Nästa samling'), findsNothing);
  expect(find.textContaining('livekit'), findsNothing);
  expect(find.textContaining('provider'), findsNothing);
}

void _expectCollapsedAffordanceLayout(WidgetTester tester) {
  final surfaceFinder = find.byKey(_homeClassroomsSurfaceKey);
  final toggleFinder = find.byKey(_homeClassroomsToggleKey);
  final affordanceFinder = find.byKey(_homeClassroomsAffordanceKey);

  expect(
    tester.getSize(surfaceFinder).height,
    closeTo(
      _homeClassroomsCollapsedSurfaceHeight,
      _homeClassroomsLayoutTolerance,
    ),
    reason: 'decorative affordance must not change collapsed glass height',
  );
  expect(
    tester.getSize(toggleFinder).height,
    closeTo(
      _homeClassroomsCollapsedToggleHeight,
      _homeClassroomsLayoutTolerance,
    ),
    reason: 'decorative affordance must not change toggle layout height',
  );
  expect(find.byIcon(Icons.keyboard_arrow_down_rounded), findsOneWidget);
  expect(find.byIcon(Icons.keyboard_arrow_up_rounded), findsNothing);
  _expectCenteredHorizontally(
    tester,
    find.text('Klassrum'),
    surfaceFinder,
    label: 'collapsed title',
  );
  _expectCenteredHorizontally(
    tester,
    affordanceFinder,
    surfaceFinder,
    label: 'collapsed affordance',
  );
}

void _expectCenteredHorizontally(
  WidgetTester tester,
  Finder child,
  Finder parent, {
  required String label,
}) {
  expect(
    tester.getCenter(child).dx,
    closeTo(tester.getCenter(parent).dx, 1),
    reason: '$label remains centered in Home Classroom glass surface',
  );
}

void _expectToggleSemantics(WidgetTester tester, {required bool isToggled}) {
  final data = tester
      .getSemantics(find.byKey(_homeClassroomsToggleKey))
      .getSemanticsData();

  expect(data.label, contains('Klassrum'));
  expect(data.label, isNot(contains('keyboard_arrow')));
  expect(data.hasAction(SemanticsAction.tap), isTrue);
  expect(data.flagsCollection.isButton, isTrue);
  expect(data.flagsCollection.isToggled, isNot(Tristate.none));
  expect(
    data.flagsCollection.isToggled,
    isToggled ? Tristate.isTrue : Tristate.isFalse,
  );
}

List<Object?> _eventNames(List<Map<String, Object?>> events) {
  return events.map((event) => event['event']).toList(growable: false);
}
