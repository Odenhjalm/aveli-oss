import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  test('canonical operational-index chain has no Home source dependency', () {
    const sourcePaths = <String>[
      '../backend/app/routes/studio.py',
      '../backend/app/repositories/teacher_course_family_operational_index.py',
      '../backend/app/services/teacher_course_family_operational_index_service.py',
      'lib/features/studio/data/teacher_course_family_operational_index.dart',
      'lib/features/studio/application/teacher_course_family_operational_index_provider.dart',
      'lib/features/studio/application/teacher_course_family_operational_index_freshness.dart',
      'lib/features/studio/observability/teacher_course_family_operational_index_observability.dart',
      'lib/features/studio/presentation/widgets/teacher_classroom_entry_section.dart',
      'lib/features/studio/presentation/teacher_home_page.dart',
    ];
    const forbidden = <String>[
      'features/home/',
      'home_entry_view',
      'homeentryview',
      'homeentryclassroom',
      'homeentryviewprovider',
      '/home/entry-view',
    ];

    for (final path in sourcePaths) {
      final file = File(path);
      expect(file.existsSync(), isTrue, reason: 'Missing source: $path');
      final source = file.readAsStringSync().toLowerCase();
      for (final marker in forbidden) {
        expect(
          source,
          isNot(contains(marker)),
          reason: '$path retained obsolete Home marker $marker',
        );
      }
    }
  });

  test('Teacher Studio mounts only the dedicated operational-index consumer', () {
    final studioSource = File(
      'lib/features/studio/presentation/teacher_home_page.dart',
    ).readAsStringSync();
    final indexSurfaceSource = File(
      'lib/features/studio/presentation/widgets/teacher_classroom_entry_section.dart',
    ).readAsStringSync();

    expect(
      RegExp(
        r'const TeacherClassroomEntrySection\(\)',
      ).allMatches(studioSource),
      hasLength(1),
    );
    expect(
      indexSurfaceSource,
      contains(
        'ref.watch(\n      teacherCourseFamilyOperationalIndexProvider,',
      ),
    );
    expect(indexSurfaceSource, isNot(contains('courseFamiliesAsync')));
    expect(indexSurfaceSource, isNot(contains('HomeEntryClassroom')));
  });

  test(
    'Teacher Studio regression fixture no longer requires Home projection',
    () {
      final source = File(
        'test/widgets/teacher_home_direct_access_grant_test.dart',
      ).readAsStringSync();

      expect(source, isNot(contains('features/home/')));
      expect(source, isNot(contains('homeEntryViewProvider')));
      expect(source, isNot(contains('HomeEntryViewPayload')));
      expect(source, isNot(contains('HomeEntryClassroom')));
    },
  );
}
