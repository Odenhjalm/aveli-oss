import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/routing/route_access.dart';
import 'package:aveli/core/routing/route_access_resolver.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_manifest.dart';
import 'package:aveli/core/routing/route_paths.dart';

void main() {
  group('resolveRouteAccessLevel', () {
    test('matches static public routes', () {
      expect(resolveRouteAccessLevel('/'), RouteAccessLevel.public);
      expect(resolveRouteAccessLevel('/boot'), RouteAccessLevel.public);
      expect(resolveRouteAccessLevel('/landing'), RouteAccessLevel.public);
      expect(resolveRouteAccessLevel('/courses'), RouteAccessLevel.public);
      expect(resolveRouteAccessLevel('/privacy'), RouteAccessLevel.public);
      expect(resolveRouteAccessLevel('/terms'), RouteAccessLevel.public);
      expect(
        resolveRouteAccessLevel('/user-data-deletion-instructions'),
        RouteAccessLevel.public,
      );
    });

    test('matches dynamic public routes', () {
      expect(
        resolveRouteAccessLevel('/course/some-slug'),
        RouteAccessLevel.public,
      );
      expect(
        resolveRouteAccessLevel('/offers/offer-1'),
        RouteAccessLevel.public,
      );
      expect(
        resolveRouteAccessLevel('/teacher/profile/user-1'),
        RouteAccessLevel.public,
      );
      expect(
        resolveRouteAccessLevel('/diplom/AV-2026-000001'),
        RouteAccessLevel.public,
      );
    });

    test('matches authenticated routes', () {
      expect(resolveRouteAccessLevel('/home'), RouteAccessLevel.authenticated);
      expect(
        resolveRouteAccessLevel('/lesson/lesson-1'),
        RouteAccessLevel.authenticated,
      );
      expect(
        resolveRouteAccessLevel('/messages'),
        RouteAccessLevel.authenticated,
      );
      expect(
        resolveRouteAccessLevel('/profile'),
        RouteAccessLevel.authenticated,
      );
      expect(
        resolveRouteAccessLevel('/checkout/membership'),
        RouteAccessLevel.authenticated,
      );
    });

    test('defaults unknown routes to authenticated', () {
      expect(
        resolveRouteAccessLevel('/unknown'),
        RouteAccessLevel.authenticated,
      );
    });
    test('attempt links have an explicit authenticated manifest entry', () {
      final entry = routeManifest.singleWhere(
        (entry) => entry.name == AppRoute.assessmentAttempt,
      );
      expect(entry.path, '/assessments/attempts/:id');
      expect(entry.access, RouteAccessLevel.authenticated);
      expect(
        resolveRouteAccessLevel(
          '/assessments/attempts/attempt-1?course=foreign',
        ),
        RouteAccessLevel.authenticated,
      );
      expect(
        RoutePath.assessmentAttemptWithId('attempt/one?two#three'),
        '/assessments/attempts/attempt%2Fone%3Ftwo%23three',
      );
    });
    test('assessment operations remain admin-only', () {
      expect(
        resolveRouteAccessLevel('/admin/assessments'),
        RouteAccessLevel.admin,
      );
    });
  });
}
