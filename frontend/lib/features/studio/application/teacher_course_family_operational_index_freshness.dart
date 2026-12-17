import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/features/studio/application/teacher_course_family_operational_index_provider.dart';
import 'package:aveli/features/studio/observability/teacher_course_family_operational_index_observability.dart';

enum TeacherCourseFamilyOperationalIndexFreshnessCause {
  teacherRightsChanged,
  courseFamilyChanged,
  courseMembershipChanged,
  classroomChanged,
  classroomAccessChanged,
  activationAvailabilityChanged,
  explicitRefresh,
}

final class TeacherCourseFamilyOperationalIndexFreshnessController {
  const TeacherCourseFamilyOperationalIndexFreshnessController({
    required void Function(
      TeacherCourseFamilyOperationalIndexFreshnessCause cause,
    )
    onInvalidate,
  }) : _onInvalidate = onInvalidate;

  final void Function(TeacherCourseFamilyOperationalIndexFreshnessCause cause)
  _onInvalidate;

  void markStale(TeacherCourseFamilyOperationalIndexFreshnessCause cause) {
    _onInvalidate(cause);
  }

  void refresh() {
    markStale(
      TeacherCourseFamilyOperationalIndexFreshnessCause.explicitRefresh,
    );
  }
}

final teacherCourseFamilyOperationalIndexFreshnessProvider =
    Provider<TeacherCourseFamilyOperationalIndexFreshnessController>((ref) {
      final observability = ref.watch(
        teacherCourseFamilyOperationalIndexObservabilityContextProvider,
      );
      return TeacherCourseFamilyOperationalIndexFreshnessController(
        onInvalidate: (cause) {
          observability.observeRefresh(cause.name);
          ref.invalidate(teacherCourseFamilyOperationalIndexProvider);
        },
      );
    });
