import 'dart:io';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/studio/application/teacher_course_family_operational_index_freshness.dart';
import 'package:aveli/features/studio/application/teacher_course_family_operational_index_provider.dart';
import 'package:aveli/features/studio/data/teacher_course_family_operational_index.dart';

void main() {
  test(
    'every accepted freshness cause invalidates for a new source read',
    () async {
      var reads = 0;
      final container = ProviderContainer(
        overrides: [
          teacherCourseFamilyOperationalIndexProvider.overrideWith((ref) async {
            reads += 1;
            return _payload(reads);
          }),
        ],
      );
      addTearDown(container.dispose);
      final subscription = container.listen(
        teacherCourseFamilyOperationalIndexProvider,
        (_, _) {},
        fireImmediately: true,
      );
      addTearDown(subscription.close);

      var payload = await container.read(
        teacherCourseFamilyOperationalIndexProvider.future,
      );
      expect(payload.items.single.courseCount, 1);

      final freshness = container.read(
        teacherCourseFamilyOperationalIndexFreshnessProvider,
      );
      for (final cause
          in TeacherCourseFamilyOperationalIndexFreshnessCause.values) {
        freshness.markStale(cause);
        payload = await container.read(
          teacherCourseFamilyOperationalIndexProvider.future,
        );
        expect(payload.items.single.courseCount, reads);
      }

      expect(
        reads,
        1 + TeacherCourseFamilyOperationalIndexFreshnessCause.values.length,
      );
    },
  );

  test('freshness boundary contains no excluded Home or learner causes', () {
    final causeNames = TeacherCourseFamilyOperationalIndexFreshnessCause.values
        .map((cause) => cause.name.toLowerCase())
        .join(' ');
    final source = File(
      'lib/features/studio/application/teacher_course_family_operational_index_freshness.dart',
    ).readAsStringSync().toLowerCase();

    for (final forbidden in [
      'homeentry',
      'home_entry',
      'continuelearning',
      'continue_learning',
      'intro',
      'enrollment',
      'progression',
      'conversation',
      'replay',
      'gathering',
      'waitingroom',
      'waiting_room',
      'notification',
    ]) {
      expect(causeNames, isNot(contains(forbidden)));
      expect(source, isNot(contains('features/home')));
    }
  });
}

TeacherCourseFamilyOperationalIndexPayload _payload(int courseCount) {
  return TeacherCourseFamilyOperationalIndexPayload(
    items: [
      TeacherCourseFamilyOperationalIndexItem(
        courseFamilyId: 'family-1',
        name: 'Family',
        courseCount: courseCount,
        operationalState:
            TeacherCourseFamilyOperationalState.noCurrentClassroom,
        classroomId: null,
        action: const ActivateTeacherClassroomAction(
          courseFamilyId: 'family-1',
        ),
      ),
    ],
  );
}
