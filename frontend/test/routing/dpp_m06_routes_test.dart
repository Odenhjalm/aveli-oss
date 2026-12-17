import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/routing/route_access.dart';
import 'package:aveli/core/routing/route_access_resolver.dart';
import 'package:aveli/core/routing/route_manifest.dart';
import 'package:aveli/core/routing/route_media_policy.dart';
import 'package:aveli/core/routing/iphone_ready_route_classification.dart';

void main() {
  test('all M06 surfaces have explicit private access and media policy', () {
    final paths = [
      RoutePath.diplomaRequirements,
      RoutePath.ownDiploma,
      RoutePath.studentPractice,
      RoutePath.practiceInvitation,
      RoutePath.practiceBookings,
      RoutePath.practiceBooking,
      RoutePath.practiceResponse,
      RoutePath.practiceReceipt,
      RoutePath.connectAccountReturn,
    ];
    for (final pattern in paths) {
      final entry = routeManifest.singleWhere((e) => e.path == pattern);
      expect(entry.access, RouteAccessLevel.authenticated);
      final location = pattern.replaceAll(RegExp(r':[A-Za-z]+'), 'opaque');
      expect(resolveRouteAccessLevel(location), RouteAccessLevel.authenticated);
      expect(
        classificationForRouteName(entry.name)?.category,
        IPhoneReadyRouteCategory.hybridDetail,
      );
      expect(
        resolveRouteMediaPolicy(location),
        routeMediaLearnerPreserveUtilityPolicy,
      );
    }
  });
  test(
    'private carrier is encoded exactly once and survives reauthentication',
    () {
      const token = 'private/+?#%';
      final uri = Uri.parse(
        RoutePath.practiceInvitationWithToken(
          token,
          rebooksBookingRef: 'booking/original',
        ),
      );
      expect(uri.pathSegments.last, token);
      expect(uri.queryParameters['rebooks'], 'booking/original');
      final login = Uri(
        path: '/login',
        queryParameters: {'redirect': uri.toString()},
      );
      expect(
        Uri.parse(login.queryParameters['redirect']!).pathSegments.last,
        token,
      );
      expect(RoutePath.diagnosticLocation(login.toString()), '/login');
    },
  );
  test('private route and transport diagnostics never retain carriers', () {
    for (final route in [
      '/practice/invite/SECRET?rebooks=SECRET',
      '/practice/bookings/SECRET/response',
      '/practice/response-receipts/SECRET',
      '/practice/learner/SECRET/SECRET',
      '/practice/future/SECRET',
      '/pro/account-step/result/SECRET?outcome=return',
      '/practice/invite/%FFSECRET',
      '//practice/invite/SECRET',
      Uri(
        path: '/login',
        queryParameters: {
          'redirect': Uri(
            path: '/signup',
            queryParameters: {'redirect': '/practice/invite/SECRET'},
          ).toString(),
        },
      ).toString(),
    ]) {
      expect(RoutePath.diagnosticLocation(route), isNot(contains('SECRET')));
    }
    for (final path in [
      '/practice/invitations/SECRET/bookings',
      '/practice/commands/SECRET',
      '/practice/unknown/SECRET',
      '/course-families/SECRET/qualification-rounds/SECRET/requirements',
    ]) {
      expect(apiTelemetryPath(path), isNot(contains('SECRET')));
    }
    expect(RoutePath.diagnosticLocation('/courses?sort=new'), '/courses');
  });
}
