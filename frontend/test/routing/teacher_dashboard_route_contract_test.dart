import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  test('/teacher route is wired to TeacherDashboardPage', () {
    final source = File('lib/core/routing/app_router.dart').readAsStringSync();
    final teacherRoute = _slice(
      source,
      'path: RoutePath.teacherHome',
      'path: RoutePath.teacherEditor',
    );

    expect(source, contains('teacher_dashboard_page.dart'));
    expect(teacherRoute, contains('name: AppRoute.teacherHome'));
    expect(teacherRoute, contains('TeacherDashboardPage'));
    expect(teacherRoute, isNot(contains('TeacherHomeScreen')));
  });

  test('/teacher learner detail route is wired and teacher guarded', () {
    final routerSource = File(
      'lib/core/routing/app_router.dart',
    ).readAsStringSync();
    final manifestSource = File(
      'lib/core/routing/route_manifest.dart',
    ).readAsStringSync();
    final pathsSource = File(
      'lib/core/routing/route_paths.dart',
    ).readAsStringSync();
    final routesSource = File(
      'lib/core/routing/app_routes.dart',
    ).readAsStringSync();
    final detailRoute = _slice(
      routerSource,
      'path: RoutePath.teacherLearnerDetail',
      'path: RoutePath.teacherEditor',
    );
    final detailManifest = _slice(
      manifestSource,
      'name: AppRoute.teacherLearnerDetail',
      'name: AppRoute.teacherEditor',
    );

    expect(
      pathsSource,
      contains('/teacher/learners/:learnerId/courses/:courseId'),
    );
    expect(routesSource, contains('teacherLearnerDetail'));
    expect(routerSource, contains('teacher_learner_detail_page.dart'));
    expect(detailRoute, contains('name: AppRoute.teacherLearnerDetail'));
    expect(detailRoute, contains('TeacherLearnerDetailPage'));
    expect(detailRoute, contains("state.pathParameters['learnerId']"));
    expect(detailRoute, contains("state.pathParameters['courseId']"));
    expect(detailManifest, contains('RouteAccessLevel.teacher'));
  });

  test('/teacher/communication route is wired and teacher guarded', () {
    final routerSource = File(
      'lib/core/routing/app_router.dart',
    ).readAsStringSync();
    final manifestSource = File(
      'lib/core/routing/route_manifest.dart',
    ).readAsStringSync();
    final pathsSource = File(
      'lib/core/routing/route_paths.dart',
    ).readAsStringSync();
    final routesSource = File(
      'lib/core/routing/app_routes.dart',
    ).readAsStringSync();
    final communicationRoute = _slice(
      routerSource,
      'path: RoutePath.teacherCommunication',
      'path: RoutePath.teacherLearnerDetail',
    );
    final communicationManifest = _slice(
      manifestSource,
      'name: AppRoute.teacherCommunication',
      'name: AppRoute.teacherLearnerDetail',
    );

    expect(pathsSource, contains('/teacher/communication'));
    expect(routesSource, contains('teacherCommunication'));
    expect(routerSource, contains('teacher_communication_central_page.dart'));
    expect(communicationRoute, contains('name: AppRoute.teacherCommunication'));
    expect(communicationRoute, contains('TeacherCommunicationCentralPage'));
    expect(communicationManifest, contains('RouteAccessLevel.teacher'));
  });

  test('/studio route remains wired to StudioPage', () {
    final source = File('lib/core/routing/app_router.dart').readAsStringSync();
    final studioRoute = _slice(
      source,
      'path: RoutePath.studio',
      'path: RoutePath.teacherHome',
    );

    expect(studioRoute, contains('name: AppRoute.studio'));
    expect(studioRoute, contains('StudioPage'));
  });
}

String _slice(String source, String start, String end) {
  final startIndex = source.indexOf(start);
  expect(startIndex, isNonNegative, reason: 'Missing source start: $start');
  final endIndex = source.indexOf(end, startIndex + start.length);
  expect(endIndex, isNonNegative, reason: 'Missing source end: $end');
  return source.substring(startIndex, endIndex);
}
