import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/studio/application/teacher_course_family_operational_index_provider.dart';
import 'package:aveli/features/studio/data/teacher_course_family_operational_index.dart';
import 'package:aveli/features/studio/presentation/widgets/teacher_classroom_entry_section.dart';

void main() {
  setUp(() {
    AveliObservability.initBootTrace(bootId: 'tcrm10-widget-test');
  });

  testWidgets(
    'renders backend order and exact A B C postures without inference',
    (tester) async {
      await _pumpSection(tester, payload: _index());

      expect(find.text('Zulu Family'), findsOneWidget);
      expect(find.text('Alpha Family'), findsOneWidget);
      expect(find.text('Middle Family'), findsOneWidget);
      expect(
        tester.getTopLeft(find.text('Zulu Family')).dy,
        lessThan(tester.getTopLeft(find.text('Alpha Family')).dy),
      );
      expect(
        tester.getTopLeft(find.text('Alpha Family')).dy,
        lessThan(tester.getTopLeft(find.text('Middle Family')).dy),
      );

      expect(find.text('Aktivt klassrum'), findsOneWidget);
      expect(find.text('Inget aktivt klassrum'), findsOneWidget);
      expect(find.text('Inte tillgängligt just nu'), findsOneWidget);
      expect(find.text('Öppna klassrum'), findsOneWidget);
      expect(find.text('Aktivera klassrum'), findsOneWidget);
      expect(find.text('Ingen åtgärd är tillgänglig.'), findsOneWidget);

      final events = _tcrmEvents();
      expect(
        events.map((event) => event['event_name']),
        containsAll(<String>[
          'tcrm.feature_mount_started',
          'tcrm.feature_mount_completed',
          'tcrm.view_model_composed',
          'tcrm.widget_composition_completed',
          'tcrm.first_meaningful_visibility',
          'tcrm.first_interactivity',
        ]),
      );
      final visible = events.firstWhere(
        (event) => event['event_name'] == 'tcrm.first_meaningful_visibility',
      );
      final data = visible['data']! as Map<String, Object?>;
      expect(data['state_a_count'], 1);
      expect(data['state_b_count'], 1);
      expect(data['state_c_count'], 1);
      expect(data['no_action_count'], 1);
      expect(events.join('\n'), isNot(contains('Zulu Family')));
    },
  );

  testWidgets('dispatches Open using only the projected Classroom identity', (
    tester,
  ) async {
    await _pumpSection(tester, payload: _index());

    await tester.tap(find.text('Öppna klassrum'));
    await tester.pumpAndSettle();

    expect(find.text('Teacher room classroom-zulu'), findsOneWidget);
    final dispatch = _tcrmEvents().firstWhere(
      (event) => event['event_name'] == 'tcrm.presentation_action_dispatched',
    );
    expect(
      (dispatch['data']! as Map<String, Object?>)['action_type'],
      'open_classroom',
    );
    expect(dispatch.toString(), isNot(contains('classroom-zulu')));
  });

  testWidgets('renders an empty owned-family response distinctly', (
    tester,
  ) async {
    await _pumpSection(
      tester,
      payload: const TeacherCourseFamilyOperationalIndexPayload(items: []),
    );

    expect(find.text('Inga kursfamiljer finns ännu.'), findsOneWidget);
    expect(find.text('Klassrummen kunde inte laddas.'), findsNothing);
  });

  testWidgets('renders source failure distinctly from operational State C', (
    tester,
  ) async {
    await _pumpSection(tester, error: StateError('source failed'));

    expect(find.text('Klassrummen kunde inte laddas.'), findsOneWidget);
    expect(find.text('Försök igen'), findsOneWidget);
    expect(find.text('Inte tillgängligt just nu'), findsNothing);
    expect(find.text('Ingen åtgärd är tillgänglig.'), findsNothing);
  });

  testWidgets('renders loading distinctly from empty and failure', (
    tester,
  ) async {
    final pending = Completer<TeacherCourseFamilyOperationalIndexPayload>();
    await _pumpSection(tester, pending: pending.future, settle: false);

    expect(find.byType(CircularProgressIndicator), findsOneWidget);
    expect(find.text('Inga kursfamiljer finns ännu.'), findsNothing);
    expect(find.text('Klassrummen kunde inte laddas.'), findsNothing);
  });

  testWidgets(
    'explicit refresh renders only the next canonical source result',
    (tester) async {
      var reads = 0;
      await _pumpSection(
        tester,
        loader: () async {
          reads += 1;
          return reads == 1 ? _refreshBefore() : _refreshAfter();
        },
      );

      expect(find.text('Refresh Before'), findsOneWidget);
      expect(find.text('Aktivera klassrum'), findsOneWidget);

      await tester.tap(
        find.byKey(const ValueKey<String>('teacher-classroom-entry-refresh')),
      );
      await tester.pumpAndSettle();

      expect(reads, 2);
      expect(find.text('Refresh Before'), findsNothing);
      expect(find.text('Refresh After'), findsOneWidget);
      expect(find.text('Öppna klassrum'), findsOneWidget);
      expect(
        _tcrmEvents().map((event) => event['event_name']),
        contains('tcrm.feature_refresh_initiated'),
      );
    },
  );

  testWidgets('feature disposal is observable without affecting disposal', (
    tester,
  ) async {
    await _pumpSection(tester, payload: _index());
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump();

    expect(
      _tcrmEvents().map((event) => event['event_name']),
      containsAll(<String>[
        'tcrm.feature_disposal_started',
        'tcrm.feature_disposal_completed',
      ]),
    );
  });
}

List<Map<String, Object?>> _tcrmEvents() => AveliObservability.eventsSnapshot()
    .where((event) => (event['event_name'] as String).startsWith('tcrm.'))
    .toList(growable: false);

Future<void> _pumpSection(
  WidgetTester tester, {
  TeacherCourseFamilyOperationalIndexPayload? payload,
  Object? error,
  Future<TeacherCourseFamilyOperationalIndexPayload>? pending,
  Future<TeacherCourseFamilyOperationalIndexPayload> Function()? loader,
  bool settle = true,
}) async {
  await tester.binding.setSurfaceSize(const Size(600, 1200));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final router = GoRouter(
    routes: [
      GoRoute(
        path: '/',
        builder: (context, state) => const Scaffold(
          body: SingleChildScrollView(child: TeacherClassroomEntrySection()),
        ),
      ),
      GoRoute(
        path: '/studio/classrooms/:classroomId',
        name: AppRoute.teacherClassroom,
        builder: (context, state) => Scaffold(
          body: Text('Teacher room ${state.pathParameters['classroomId']}'),
        ),
      ),
    ],
  );
  addTearDown(router.dispose);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        teacherCourseFamilyOperationalIndexProvider.overrideWith((ref) async {
          if (loader != null) return loader();
          if (error != null) throw error;
          if (pending != null) return pending;
          return payload!;
        }),
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  if (settle) {
    await tester.pumpAndSettle();
  } else {
    await tester.pump();
  }
}

TeacherCourseFamilyOperationalIndexPayload _refreshBefore() {
  return const TeacherCourseFamilyOperationalIndexPayload(
    items: [
      TeacherCourseFamilyOperationalIndexItem(
        courseFamilyId: 'refresh-family',
        name: 'Refresh Before',
        courseCount: 0,
        operationalState:
            TeacherCourseFamilyOperationalState.noCurrentClassroom,
        classroomId: null,
        action: ActivateTeacherClassroomAction(
          courseFamilyId: 'refresh-family',
        ),
      ),
    ],
  );
}

TeacherCourseFamilyOperationalIndexPayload _refreshAfter() {
  return const TeacherCourseFamilyOperationalIndexPayload(
    items: [
      TeacherCourseFamilyOperationalIndexItem(
        courseFamilyId: 'refresh-family',
        name: 'Refresh After',
        courseCount: 0,
        operationalState: TeacherCourseFamilyOperationalState.existingClassroom,
        classroomId: 'refresh-classroom',
        action: OpenTeacherClassroomAction(classroomId: 'refresh-classroom'),
      ),
    ],
  );
}

TeacherCourseFamilyOperationalIndexPayload _index() {
  return const TeacherCourseFamilyOperationalIndexPayload(
    items: [
      TeacherCourseFamilyOperationalIndexItem(
        courseFamilyId: 'family-zulu',
        name: 'Zulu Family',
        courseCount: 3,
        operationalState: TeacherCourseFamilyOperationalState.existingClassroom,
        classroomId: 'classroom-zulu',
        action: OpenTeacherClassroomAction(classroomId: 'classroom-zulu'),
      ),
      TeacherCourseFamilyOperationalIndexItem(
        courseFamilyId: 'family-alpha',
        name: 'Alpha Family',
        courseCount: 1,
        operationalState:
            TeacherCourseFamilyOperationalState.noCurrentClassroom,
        classroomId: null,
        action: ActivateTeacherClassroomAction(courseFamilyId: 'family-alpha'),
      ),
      TeacherCourseFamilyOperationalIndexItem(
        courseFamilyId: 'family-middle',
        name: 'Middle Family',
        courseCount: 0,
        operationalState: TeacherCourseFamilyOperationalState.unavailable,
        classroomId: null,
        action: null,
      ),
    ],
  );
}
