import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/teacher_operations/application/teacher_operations_providers.dart';
import 'package:aveli/features/teacher_operations/data/teacher_operations_models.dart';
import 'package:aveli/features/teacher_operations/presentation/teacher_dashboard_page.dart';

import '../features/widget_screenshots/iphone_widget_screenshot_test_helpers.dart';
import '../helpers/app_shell_test_overrides.dart';
import '../helpers/teacher_operations_fixtures.dart';

void main() {
  testWidgets('renders loading state', (tester) async {
    final pending = Completer<TeacherOperationsProjection>();
    await _pumpDashboard(
      tester,
      overrides: [
        teacherOperationsProvider.overrideWith((ref) => pending.future),
      ],
    );

    expect(
      find.byKey(const ValueKey<String>('teacher-dashboard-loading')),
      findsOneWidget,
    );
    expect(find.text('Laddar lärarvyn...'), findsOneWidget);
  });

  testWidgets('renders error state with retry', (tester) async {
    await _pumpDashboard(
      tester,
      overrides: [
        teacherOperationsProvider.overrideWith(
          (ref) async => throw StateError('no projection'),
        ),
      ],
    );
    await tester.pump();

    expect(
      find.byKey(const ValueKey<String>('teacher-dashboard-error')),
      findsOneWidget,
    );
    expect(find.text('Försök igen'), findsOneWidget);
  });

  testWidgets('renders empty teacher scope', (tester) async {
    await _pumpDashboard(
      tester,
      projection: TeacherOperationsProjection.fromJson(
        emptyTeacherOperationsPayload(),
      ),
    );

    expect(
      find.byKey(const ValueKey<String>('teacher-dashboard-empty')),
      findsOneWidget,
    );
    expect(find.text('Inga kurser i lärarvyn ännu.'), findsOneWidget);
  });

  testWidgets('renders projection data without forbidden surfaces', (
    tester,
  ) async {
    await _pumpDashboard(tester);

    expect(
      find.byKey(const ValueKey<String>('teacher-dashboard-content')),
      findsOneWidget,
    );
    expect(find.text('Lärare'), findsWidgets);
    expect(find.text('Needs Attention'), findsOneWidget);
    expect(find.text('Learners'), findsOneWidget);
    expect(find.text('Courses'), findsOneWidget);
    expect(find.text('Actions'), findsOneWidget);
    final learnerRow = find.byKey(
      const ValueKey<String>(
        'teacher-learner-row-33333333-3333-4333-8333-333333333333:22222222-2222-4222-8222-222222222222',
      ),
    );
    expect(learnerRow, findsOneWidget);
    expect(
      find.descendant(of: learnerRow, matching: find.text('Alex · Grounding')),
      findsOneWidget,
    );
    expect(
      find.text('25% · 1/4 lektioner · in_progress · Breath'),
      findsOneWidget,
    );
    expect(find.text('demo-88174ee@example.invalid'), findsNothing);
    expect(find.textContaining('payment', findRichText: true), findsNothing);
    expect(find.textContaining('StoreKit', findRichText: true), findsNothing);
    expect(find.textContaining('Apple', findRichText: true), findsNothing);
    expect(find.textContaining('settlement', findRichText: true), findsNothing);
  });

  testWidgets('orders attention by blocked, action needed, info', (
    tester,
  ) async {
    await _pumpDashboard(tester);

    final blockedTop = tester.getTopLeft(find.text('Saknar åtkomst')).dy;
    final actionTop = tester.getTopLeft(find.text('Introval låst')).dy;
    final infoTop = tester.getTopLeft(find.text('Drip-låst lektion')).dy;

    expect(blockedTop, lessThan(actionTop));
    expect(actionTop, lessThan(infoTop));
  });

  testWidgets('learner row opens detail route from projection action', (
    tester,
  ) async {
    await _pumpDashboardRouter(tester);

    await tester.tap(
      find.byKey(
        const ValueKey<String>(
          'teacher-learner-row-33333333-3333-4333-8333-333333333333:22222222-2222-4222-8222-222222222222',
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(
      find.text(
        'detail:33333333-3333-4333-8333-333333333333:22222222-2222-4222-8222-222222222222',
      ),
      findsOneWidget,
    );
  });
}

Future<void> _pumpDashboard(
  WidgetTester tester, {
  TeacherOperationsProjection? projection,
  List<Override> overrides = const [],
}) async {
  await tester.binding.setSurfaceSize(const Size(1000, 2200));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final resolvedProjection =
      projection ??
      TeacherOperationsProjection.fromJson(sampleTeacherOperationsPayload());
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        ...appShellRenderInputOverrides(),
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'https://api.test',
            subscriptionsEnabled: false,
          ),
        ),
        authControllerProvider.overrideWith(
          (ref) => TestAuthController(
            profile: testProfile(displayName: 'Teacher'),
            entryState: _teacherEntryState,
          ),
        ),
        if (overrides.isEmpty)
          teacherOperationsProvider.overrideWith(
            (ref) async => resolvedProjection,
          ),
        ...overrides,
      ],
      child: const MaterialApp(home: TeacherDashboardPage()),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 20));
}

Future<void> _pumpDashboardRouter(WidgetTester tester) async {
  await tester.binding.setSurfaceSize(const Size(1000, 2200));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final router = GoRouter(
    initialLocation: RoutePath.teacherHome,
    routes: [
      GoRoute(
        path: RoutePath.teacherHome,
        name: AppRoute.teacherHome,
        builder: (context, state) => const TeacherDashboardPage(),
      ),
      GoRoute(
        path: RoutePath.teacherLearnerDetail,
        name: AppRoute.teacherLearnerDetail,
        builder: (context, state) => Text(
          'detail:${state.pathParameters['learnerId']}:${state.pathParameters['courseId']}',
        ),
      ),
    ],
  );
  addTearDown(router.dispose);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        ...appShellRenderInputOverrides(),
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'https://api.test',
            subscriptionsEnabled: false,
          ),
        ),
        authControllerProvider.overrideWith(
          (ref) => TestAuthController(
            profile: testProfile(displayName: 'Teacher'),
            entryState: _teacherEntryState,
          ),
        ),
        teacherOperationsProvider.overrideWith(
          (ref) async => TeacherOperationsProjection.fromJson(
            sampleTeacherOperationsPayload(),
          ),
        ),
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 20));
}

const EntryState _teacherEntryState = EntryState(
  canEnterApp: true,
  onboardingState: EntryOnboardingState.completed,
  onboardingCompleted: true,
  membershipActive: true,
  needsOnboarding: false,
  needsPayment: false,
  role: 'teacher',
);
