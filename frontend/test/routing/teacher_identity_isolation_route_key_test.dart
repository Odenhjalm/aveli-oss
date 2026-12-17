import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  group('teacher identity route isolation', () {
    test('teacher-facing route roots are keyed by auth session identity', () {
      final router = File(
        'lib/core/routing/app_router.dart',
      ).readAsStringSync();
      final studioPage = File(
        'lib/features/studio/presentation/studio_page.dart',
      ).readAsStringSync();

      expect(router, contains('Widget _sessionKeyedRoute'));
      expect(router, contains('authSessionScopeProvider.select'));
      expect(router, contains("surface: 'home-dashboard'"));
      expect(router, contains("surface: 'studio'"));
      expect(router, contains("surface: 'teacher-classroom'"));
      expect(router, contains("surface: 'teacher-home'"));
      expect(router, contains("surface: 'teacher-learner-detail'"));
      expect(router, contains("surface: 'course-editor'"));
      expect(router, contains("surface: 'teacher-identity-editor'"));
      expect(router, contains("surface: 'studio-profile'"));
      expect(router, contains('CourseEditorScreen(key: key'));
      expect(router, matches(RegExp(r'HomeDashboardPage\(\s*key:\s*key\b')));
      expect(router, contains('StudioPage(key: key'));
      expect(router, contains('TeacherIdentityEditorPage(key: key'));
      expect(studioPage, contains("ValueKey<String>('teacher-home-screen:"));
    });
  });
}
