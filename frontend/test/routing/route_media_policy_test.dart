import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_media_policy.dart';
import 'package:aveli/core/routing/route_manifest.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('resolveRouteMediaPolicy', () {
    test('preserves and renders learner consumption routes', () {
      final home = resolveRouteMediaPolicy('/home');
      final lesson = resolveRouteMediaPolicy('/lesson/lesson-1?from=home');

      expect(home.policyClass, RouteMediaPolicyClass.learnerPreserveRender);
      expect(home.preservesPlayback, isTrue);
      expect(home.allowsAmbientRendering, isTrue);
      expect(lesson.policyClass, RouteMediaPolicyClass.learnerPreserveRender);
      expect(lesson.preservesPlayback, isTrue);
      expect(lesson.allowsAmbientRendering, isTrue);
    });

    test('preserves learner utility and discovery routes', () {
      final profile = resolveRouteMediaPolicy('/profile/');
      final messages = resolveRouteMediaPolicy('/messages/user-1');
      final course = resolveRouteMediaPolicy('/course/intro-to-aveli');
      final classroom = resolveRouteMediaPolicy('/classrooms/classroom-1');
      final classroomByName = resolveRouteMediaPolicyByName(AppRoute.classroom);
      final assessment = resolveRouteMediaPolicy('/assessment/a-1?course=c-1');

      expect(profile.policyClass, RouteMediaPolicyClass.learnerPreserveUtility);
      expect(
        messages.policyClass,
        RouteMediaPolicyClass.learnerPreserveUtility,
      );
      expect(course.policyClass, RouteMediaPolicyClass.learnerPreserveUtility);
      expect(
        classroom.policyClass,
        RouteMediaPolicyClass.learnerPreserveUtility,
      );
      expect(
        classroomByName.policyClass,
        RouteMediaPolicyClass.learnerPreserveUtility,
      );
      expect(
        assessment.policyClass,
        RouteMediaPolicyClass.learnerPreserveUtility,
      );
      expect(classroom.preservesPlayback, isTrue);
      expect(classroom.allowsAmbientRendering, isTrue);
      expect(course.preservesPlayback, isTrue);
      expect(course.allowsAmbientRendering, isTrue);
    });

    test('suppresses studio editor and admin routes', () {
      final studio = resolveRouteMediaPolicy('/studio');
      final editor = resolveRouteMediaPolicy('/teacher/editor');
      final communication = resolveRouteMediaPolicy('/teacher/communication');
      final admin = resolveRouteMediaPolicy('/admin/media-control');
      final assessments = resolveRouteMediaPolicy('/admin/assessments');

      expect(
        studio.policyClass,
        RouteMediaPolicyClass.studioEditorAdminSuppress,
      );
      expect(editor.suppressesAmbient, isTrue);
      expect(communication.suppressesAmbient, isTrue);
      expect(admin.suppressesAmbient, isTrue);
      expect(admin.allowsAmbientRendering, isFalse);
      expect(assessments.suppressesAmbient, isTrue);
      expect(assessments.allowsAmbientRendering, isFalse);
    });
    test('attempt links preserve the same media policy as the assessment', () {
      final byPath = resolveRouteMediaPolicy('/assessments/attempts/attempt-1');
      final byName = resolveRouteMediaPolicyByName(AppRoute.assessmentAttempt);
      expect(byPath, routeMediaLearnerPreserveUtilityPolicy);
      expect(byName, byPath);
      expect(byPath.preservesPlayback, isTrue);
      expect(byPath.allowsAmbientRendering, isTrue);
      expect(byPath.allowsMinimizedRendering, isTrue);
    });

    test('disposes public pre-auth onboarding and checkout routes', () {
      final login = resolveRouteMediaPolicy('/login');
      expect(
        resolveRouteMediaPolicy('/kvalitetssakring'),
        routeMediaPublicPreAuthDisposePolicy,
      );
      final welcome = resolveRouteMediaPolicy('/welcome');
      final checkout = resolveRouteMediaPolicy('/checkout/membership');

      expect(login.policyClass, RouteMediaPolicyClass.publicPreAuthDispose);
      expect(login.disposesAmbient, isTrue);
      expect(
        welcome.policyClass,
        RouteMediaPolicyClass.onboardingCheckoutDispose,
      );
      expect(
        checkout.policyClass,
        RouteMediaPolicyClass.onboardingCheckoutDispose,
      );
      expect(checkout.disposesAmbient, isTrue);
      expect(checkout.allowsAmbientRendering, isFalse);
    });

    test('fails closed for unknown routes', () {
      final policy = resolveRouteMediaPolicy('/not-a-known-surface');

      expect(policy.policyClass, RouteMediaPolicyClass.unknownDispose);
      expect(policy.disposesAmbient, isTrue);
      expect(policy.allowsAmbientRendering, isFalse);
    });

    test('requires explicit policy for every manifest route', () {
      for (final entry in routeManifest) {
        expect(
          resolveRouteMediaPolicyByName(entry.name).policyClass,
          isNot(RouteMediaPolicyClass.unknownDispose),
          reason: 'Missing route media policy for ${entry.name}',
        );
      }
    });
  });
}
