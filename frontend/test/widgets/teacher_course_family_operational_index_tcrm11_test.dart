import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/studio/application/teacher_course_family_operational_index_provider.dart';
import 'package:aveli/features/studio/data/teacher_course_family_operational_index.dart';
import 'package:aveli/features/studio/presentation/widgets/teacher_classroom_entry_section.dart';

void main() {
  setUp(() {
    AveliObservability.initBootTrace(bootId: 'tcrm11-widget-test');
  });

  test(
    'strict decoder preserves a larger complete finite response exactly',
    () {
      final source = _responseItems(257);
      final encodedPayload = utf8.encode(
        jsonEncode(<String, Object?>{'items': source}),
      );
      final stopwatch = Stopwatch()..start();

      final payload = TeacherCourseFamilyOperationalIndexPayload.fromResponse(
        <String, Object?>{'items': source},
      );
      stopwatch.stop();

      expect(payload.items, hasLength(source.length));
      expect(
        payload.items.map((item) => item.courseFamilyId).toSet(),
        hasLength(source.length),
      );
      expect(
        payload.items.map((item) => item.name),
        List<String>.generate(
          source.length,
          (index) => 'Family ${(index + 1).toString().padLeft(6, '0')}',
        ),
      );
      expect(stopwatch.elapsedMicroseconds, greaterThanOrEqualTo(0));
      expect(encodedPayload, isNotEmpty);
    },
  );

  testWidgets(
    'Teacher Studio renders every item beyond the Home boundary without repair',
    (tester) async {
      const familyCount = 61;
      final payload = TeacherCourseFamilyOperationalIndexPayload.fromResponse(
        <String, Object?>{'items': _responseItems(familyCount)},
      );
      await tester.binding.setSurfaceSize(const Size(600, 12000));
      addTearDown(() => tester.binding.setSurfaceSize(null));
      final router = GoRouter(
        routes: [
          GoRoute(
            path: '/',
            builder: (context, state) => const Scaffold(
              body: SingleChildScrollView(
                child: TeacherClassroomEntrySection(),
              ),
            ),
          ),
        ],
      );
      addTearDown(router.dispose);

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            teacherCourseFamilyOperationalIndexProvider.overrideWith(
              (ref) async => payload,
            ),
          ],
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await tester.pumpAndSettle();

      for (var index = 1; index <= familyCount; index += 1) {
        expect(
          find.byKey(
            ValueKey<String>(
              'teacher-classroom-family-family-${index.toString().padLeft(6, '0')}',
            ),
          ),
          findsOneWidget,
        );
      }
      final visible = AveliObservability.eventsSnapshot().firstWhere(
        (event) => event['event_name'] == 'tcrm.first_meaningful_visibility',
      );
      final evidence = visible['data']! as Map<String, Object?>;
      expect(evidence['rendered_item_count'], familyCount);
      expect(evidence['state_a_count'], 21);
      expect(evidence['state_b_count'], 20);
      expect(evidence['state_c_count'], 20);
      expect(evidence['open_action_count'], 21);
      expect(evidence['activate_action_count'], 20);
      expect(evidence['no_action_count'], 20);
      final composed = AveliObservability.eventsSnapshot().firstWhere(
        (event) => event['event_name'] == 'tcrm.widget_composition_completed',
      );
      expect(
        visible['monotonic_ms'] as double,
        greaterThanOrEqualTo(composed['monotonic_ms'] as double),
      );
      expect(
        AveliObservability.eventsSnapshot()
            .where((event) => event['event_name'] == 'tcrm.view_model_composed')
            .length,
        1,
      );
    },
  );
}

List<Object?> _responseItems(int familyCount) {
  return List<Object?>.generate(familyCount, (index) {
    final number = (index + 1).toString().padLeft(6, '0');
    final familyId = 'family-$number';
    final classroomId = 'classroom-$number';
    return switch (index % 3) {
      0 => <String, Object?>{
        'course_family_id': familyId,
        'name': 'Family $number',
        'course_count': index % 97,
        'operational_state': 'existing_classroom',
        'classroom_id': classroomId,
        'action': <String, Object?>{
          'type': 'open_classroom',
          'classroom_id': classroomId,
        },
      },
      1 => <String, Object?>{
        'course_family_id': familyId,
        'name': 'Family $number',
        'course_count': index % 97,
        'operational_state': 'no_current_classroom',
        'classroom_id': null,
        'action': <String, Object?>{
          'type': 'activate_classroom',
          'course_family_id': familyId,
        },
      },
      _ => <String, Object?>{
        'course_family_id': familyId,
        'name': 'Family $number',
        'course_count': index % 97,
        'operational_state': 'unavailable',
        'classroom_id': null,
        'action': null,
      },
    };
  }, growable: false);
}
