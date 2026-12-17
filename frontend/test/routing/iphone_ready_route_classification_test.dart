import 'dart:io';

import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/iphone_ready_route_classification.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('iPhone-ready route classification', () {
    test('every AppRoute static const has exactly one classification', () {
      final appRouteNames = _appRouteNamesByIdentifier().values.toSet();
      final classifiedNames = iPhoneReadyRouteClassifications
          .map((classification) => classification.routeName)
          .toList();

      expect(classifiedNames.toSet(), appRouteNames);
      expect(
        classifiedNames.length,
        classifiedNames.toSet().length,
        reason: 'Every AppRoute must be classified exactly once.',
      );
    });

    test('every named GoRoute in app_router has a classification', () {
      final appRouteNamesByIdentifier = _appRouteNamesByIdentifier();
      final routerRouteNames = _appRouterRouteNameIdentifiers()
          .map((identifier) => appRouteNamesByIdentifier[identifier])
          .whereType<String>()
          .toSet();

      for (final routeName in routerRouteNames) {
        expect(
          classificationForRouteName(routeName),
          isNotNull,
          reason: 'Missing iPhone-ready classification for $routeName.',
        );
      }
    });

    test('every classification entry refers to a valid AppRoute', () {
      final appRouteNames = _appRouteNamesByIdentifier().values.toSet();

      for (final classification in iPhoneReadyRouteClassifications) {
        expect(
          appRouteNames,
          contains(classification.routeName),
          reason: '${classification.routeName} is not a valid AppRoute.',
        );
      }
    });

    test('learnerRoom routes are limited to the approved set', () {
      expect(_routeNamesFor(IPhoneReadyRouteCategory.learnerRoom), {
        AppRoute.home,
        AppRoute.profile,
        AppRoute.community,
        AppRoute.messages,
        AppRoute.settings,
        AppRoute.booking,
        AppRoute.tarot,
        AppRoute.courseCatalog,
        AppRoute.journey,
      });
    });

    test('learnerRoom routes require authenticated app context', () {
      for (final routeName in _routeNamesFor(
        IPhoneReadyRouteCategory.learnerRoom,
      )) {
        expect(
          isIPhoneReadyLearnerRoomEligible(
            routeName: routeName,
            canEnterApp: false,
          ),
          isFalse,
          reason: '$routeName must not be room eligible before app entry.',
        );
        expect(
          isIPhoneReadyLearnerRoomEligible(
            routeName: routeName,
            canEnterApp: true,
          ),
          isTrue,
          reason: '$routeName must be room eligible after app entry.',
        );
      }
    });

    test(
      '/courses and /journey classify as learnerRoom but gate eligibility',
      () {
        final courses = classificationForLocation(RoutePath.courseCatalog);
        final journey = classificationForLocation(RoutePath.journey);

        expect(courses?.category, IPhoneReadyRouteCategory.learnerRoom);
        expect(journey?.category, IPhoneReadyRouteCategory.learnerRoom);
        expect(
          isIPhoneReadyLearnerRoomEligible(
            routeName: AppRoute.courseCatalog,
            canEnterApp: false,
          ),
          isFalse,
        );
        expect(
          isIPhoneReadyLearnerRoomEligible(
            routeName: AppRoute.journey,
            canEnterApp: false,
          ),
          isFalse,
        );
      },
    );

    test('non learnerRoom categories are never learner-room eligible', () {
      for (final category in IPhoneReadyRouteCategory.values.where(
        (category) => category != IPhoneReadyRouteCategory.learnerRoom,
      )) {
        for (final routeName in _routeNamesFor(category)) {
          expect(
            isIPhoneReadyLearnerRoomEligible(
              routeName: routeName,
              canEnterApp: true,
            ),
            isFalse,
            reason: '$routeName in ${category.name} must not be room eligible.',
          );
        }
      }
    });

    test('hybridDetail routes are not learnerRoom', () {
      expect(_routeNamesFor(IPhoneReadyRouteCategory.hybridDetail), {
        AppRoute.diplomaRequirements,
        AppRoute.ownDiploma,
        AppRoute.studentPractice,
        AppRoute.practiceInvitation,
        AppRoute.practiceBookings,
        AppRoute.practiceBooking,
        AppRoute.practiceResponse,
        AppRoute.practiceReceipt,
        AppRoute.connectAccountReturn,

        AppRoute.course,
        AppRoute.classroom,
        AppRoute.directMessage,
        AppRoute.teacherProfile,
        AppRoute.specialOffer,
        AppRoute.profileSubscription,
        AppRoute.assessment,
        AppRoute.assessmentAttempt,
      });
    });

    test('publicStandalone routes are not learnerRoom', () {
      expect(_routeNamesFor(IPhoneReadyRouteCategory.publicStandalone), {
        AppRoute.landingRoot,
        AppRoute.landing,
        AppRoute.qualityAssurance,
        AppRoute.privacy,
        AppRoute.terms,
        AppRoute.dataDeletion,
        AppRoute.credentialVerify,
      });
    });

    test('fullscreenExcluded includes protected fullscreen surfaces', () {
      expect(
        _routeNamesFor(IPhoneReadyRouteCategory.fullscreenExcluded),
        containsAll({
          AppRoute.boot,
          AppRoute.login,
          AppRoute.signup,
          AppRoute.invite,
          AppRoute.verifyEmail,
          AppRoute.forgotPassword,
          AppRoute.resetPassword,
          AppRoute.courseIntro,
          AppRoute.courseIntroRedirect,
          AppRoute.createProfile,
          AppRoute.welcome,
          AppRoute.lesson,
          AppRoute.checkout,
          AppRoute.checkoutMembership,
          AppRoute.checkoutSpecialOfferAcquisition,
          AppRoute.checkoutReturn,
          AppRoute.checkoutHostedCancel,
          AppRoute.checkoutSuccess,
          AppRoute.checkoutCancel,
          AppRoute.subscribe,
          AppRoute.studio,
          AppRoute.teacherHome,
          AppRoute.teacherClassroom,
          AppRoute.teacherCommunication,
          AppRoute.teacherLearnerDetail,
          AppRoute.teacherEditor,
          AppRoute.teacherIdentityStudio,
          AppRoute.studioProfile,
          AppRoute.admin,
          AppRoute.adminOperators,
          AppRoute.adminAssessments,
          AppRoute.adminUsers,
          AppRoute.adminMedia,
          AppRoute.adminSettings,
          AppRoute.notFound,
        }),
      );
    });

    test('/studio/teacher-identity is explicitly fullscreenExcluded', () {
      expect(
        classificationForRouteName(AppRoute.teacherIdentityStudio)?.category,
        IPhoneReadyRouteCategory.fullscreenExcluded,
      );
      expect(
        classificationForLocation(RoutePath.teacherIdentityStudio)?.category,
        IPhoneReadyRouteCategory.fullscreenExcluded,
      );
    });

    test('concrete dynamic locations match parameterized route patterns', () {
      expect(
        classificationForLocation('/course/example')?.routeName,
        AppRoute.course,
      );
      expect(
        classificationForLocation('/messages/user-1')?.routeName,
        AppRoute.directMessage,
      );
      expect(
        classificationForLocation('/lesson/lesson-1')?.routeName,
        AppRoute.lesson,
      );
      expect(
        classificationForLocation('/offers/offer-1')?.routeName,
        AppRoute.specialOffer,
      );
    });

    test('unknown route names and locations fail closed', () {
      expect(classificationForRouteName('unknown-route'), isNull);
      expect(classificationForLocation('/not-a-known-surface'), isNull);
      expect(
        isIPhoneReadyLearnerRoomEligible(
          routeName: 'unknown-route',
          canEnterApp: true,
        ),
        isFalse,
      );
    });
    test('attempt links are hybrid detail and never learner-room entry', () {
      final byPath = classificationForLocation(
        '/assessments/attempts/attempt-1',
      );
      final byName = classificationForRouteName(AppRoute.assessmentAttempt);
      expect(byPath?.routeName, AppRoute.assessmentAttempt);
      expect(byName?.category, IPhoneReadyRouteCategory.hybridDetail);
      expect(byPath?.category, byName?.category);
      expect(
        isIPhoneReadyLearnerRoomEligible(
          routeName: AppRoute.assessmentAttempt,
          canEnterApp: true,
        ),
        isFalse,
      );
    });

    test(
      'route authority files do not consume iPhone-ready classification',
      () {
        const forbiddenImport = 'iphone_ready_route_classification.dart';

        for (final path in [
          'lib/core/routing/app_router.dart',
          'lib/core/routing/route_manifest.dart',
          'lib/core/routing/route_media_policy.dart',
        ]) {
          expect(
            _readFrontendSource(path),
            isNot(contains(forbiddenImport)),
            reason: '$path must not consume iPhone-ready classification.',
          );
        }
      },
    );
  });
}

Set<String> _routeNamesFor(IPhoneReadyRouteCategory category) {
  return {
    for (final classification in iPhoneReadyRouteClassifications)
      if (classification.category == category) classification.routeName,
  };
}

Map<String, String> _appRouteNamesByIdentifier() {
  final source = _readFrontendSource('lib/core/routing/app_routes.dart');
  final pattern = RegExp(r"static const\s+(\w+)\s*=\s*'([^']+)';");
  return {
    for (final match in pattern.allMatches(source))
      match.group(1)!: match.group(2)!,
  };
}

Set<String> _appRouterRouteNameIdentifiers() {
  final source = _readFrontendSource('lib/core/routing/app_router.dart');
  final pattern = RegExp(r'name:\s*AppRoute\.(\w+)');
  return {for (final match in pattern.allMatches(source)) match.group(1)!};
}

String _readFrontendSource(String path) {
  return File(path).readAsStringSync();
}
