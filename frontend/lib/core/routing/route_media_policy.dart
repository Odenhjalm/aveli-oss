import 'package:aveli/core/routing/app_routes.dart';

import 'route_manifest.dart';

enum RouteMediaPolicyClass {
  learnerPreserveRender,
  learnerPreserveUtility,
  studioEditorAdminSuppress,
  publicPreAuthDispose,
  onboardingCheckoutDispose,
  unknownDispose,
}

enum RouteMediaRuntimeDisposition { preserve, suppress, dispose }

class RouteMediaPolicy {
  const RouteMediaPolicy({
    required this.policyClass,
    required this.disposition,
    required this.allowsAmbientRendering,
    required this.allowsMinimizedRendering,
  });

  final RouteMediaPolicyClass policyClass;
  final RouteMediaRuntimeDisposition disposition;
  final bool allowsAmbientRendering;
  final bool allowsMinimizedRendering;

  bool get preservesPlayback =>
      disposition == RouteMediaRuntimeDisposition.preserve;
  bool get suppressesAmbient =>
      disposition == RouteMediaRuntimeDisposition.suppress;
  bool get disposesAmbient =>
      disposition == RouteMediaRuntimeDisposition.dispose;

  @override
  bool operator ==(Object other) {
    return other is RouteMediaPolicy &&
        other.policyClass == policyClass &&
        other.disposition == disposition &&
        other.allowsAmbientRendering == allowsAmbientRendering &&
        other.allowsMinimizedRendering == allowsMinimizedRendering;
  }

  @override
  int get hashCode => Object.hash(
    policyClass,
    disposition,
    allowsAmbientRendering,
    allowsMinimizedRendering,
  );
}

const routeMediaLearnerPreserveRenderPolicy = RouteMediaPolicy(
  policyClass: RouteMediaPolicyClass.learnerPreserveRender,
  disposition: RouteMediaRuntimeDisposition.preserve,
  allowsAmbientRendering: true,
  allowsMinimizedRendering: true,
);

const routeMediaLearnerPreserveUtilityPolicy = RouteMediaPolicy(
  policyClass: RouteMediaPolicyClass.learnerPreserveUtility,
  disposition: RouteMediaRuntimeDisposition.preserve,
  allowsAmbientRendering: true,
  allowsMinimizedRendering: true,
);

const routeMediaStudioEditorAdminSuppressPolicy = RouteMediaPolicy(
  policyClass: RouteMediaPolicyClass.studioEditorAdminSuppress,
  disposition: RouteMediaRuntimeDisposition.suppress,
  allowsAmbientRendering: false,
  allowsMinimizedRendering: false,
);

const routeMediaPublicPreAuthDisposePolicy = RouteMediaPolicy(
  policyClass: RouteMediaPolicyClass.publicPreAuthDispose,
  disposition: RouteMediaRuntimeDisposition.dispose,
  allowsAmbientRendering: false,
  allowsMinimizedRendering: false,
);

const routeMediaOnboardingCheckoutDisposePolicy = RouteMediaPolicy(
  policyClass: RouteMediaPolicyClass.onboardingCheckoutDispose,
  disposition: RouteMediaRuntimeDisposition.dispose,
  allowsAmbientRendering: false,
  allowsMinimizedRendering: false,
);

const routeMediaUnknownDisposePolicy = RouteMediaPolicy(
  policyClass: RouteMediaPolicyClass.unknownDispose,
  disposition: RouteMediaRuntimeDisposition.dispose,
  allowsAmbientRendering: false,
  allowsMinimizedRendering: false,
);

const Map<String, RouteMediaPolicy> routeMediaPolicyByRouteName = {
  AppRoute.giftCards: routeMediaOnboardingCheckoutDisposePolicy,
  AppRoute.giftPackages: routeMediaOnboardingCheckoutDisposePolicy,
  AppRoute.giftCardPurchase: routeMediaOnboardingCheckoutDisposePolicy,
  AppRoute.giftCardOrder: routeMediaOnboardingCheckoutDisposePolicy,
  AppRoute.giftCardRedeem: routeMediaOnboardingCheckoutDisposePolicy,
  AppRoute.diplomaRequirements: routeMediaLearnerPreserveUtilityPolicy,
  AppRoute.ownDiploma: routeMediaLearnerPreserveUtilityPolicy,
  AppRoute.studentPractice: routeMediaLearnerPreserveUtilityPolicy,
  AppRoute.practiceInvitation: routeMediaLearnerPreserveUtilityPolicy,
  AppRoute.practiceBookings: routeMediaLearnerPreserveUtilityPolicy,
  AppRoute.practiceBooking: routeMediaLearnerPreserveUtilityPolicy,
  AppRoute.practiceResponse: routeMediaLearnerPreserveUtilityPolicy,
  AppRoute.practiceReceipt: routeMediaLearnerPreserveUtilityPolicy,
  AppRoute.connectAccountReturn: routeMediaLearnerPreserveUtilityPolicy,

  AppRoute.home: routeMediaLearnerPreserveRenderPolicy,
  AppRoute.lesson: routeMediaLearnerPreserveRenderPolicy,
  AppRoute.assessment: routeMediaLearnerPreserveUtilityPolicy,
  AppRoute.assessmentAttempt: routeMediaLearnerPreserveUtilityPolicy,
  AppRoute.credentialVerify: routeMediaPublicPreAuthDisposePolicy,
  AppRoute.classroom: routeMediaLearnerPreserveUtilityPolicy,
  AppRoute.courseCatalog: routeMediaLearnerPreserveUtilityPolicy,
  AppRoute.journey: routeMediaLearnerPreserveUtilityPolicy,
  AppRoute.course: routeMediaLearnerPreserveUtilityPolicy,
  AppRoute.messages: routeMediaLearnerPreserveUtilityPolicy,
  AppRoute.directMessage: routeMediaLearnerPreserveUtilityPolicy,
  AppRoute.profile: routeMediaLearnerPreserveUtilityPolicy,
  AppRoute.settings: routeMediaLearnerPreserveUtilityPolicy,
  AppRoute.community: routeMediaLearnerPreserveUtilityPolicy,
  AppRoute.tarot: routeMediaLearnerPreserveUtilityPolicy,
  AppRoute.booking: routeMediaLearnerPreserveUtilityPolicy,
  AppRoute.studio: routeMediaStudioEditorAdminSuppressPolicy,
  AppRoute.teacherClassroom: routeMediaStudioEditorAdminSuppressPolicy,
  AppRoute.teacherHome: routeMediaStudioEditorAdminSuppressPolicy,
  AppRoute.teacherCommunication: routeMediaStudioEditorAdminSuppressPolicy,
  AppRoute.teacherLearnerDetail: routeMediaStudioEditorAdminSuppressPolicy,
  AppRoute.teacherEditor: routeMediaStudioEditorAdminSuppressPolicy,
  AppRoute.studioDiplomering: routeMediaStudioEditorAdminSuppressPolicy,
  AppRoute.teacherEditorAssessments: routeMediaStudioEditorAdminSuppressPolicy,
  AppRoute.studioProfile: routeMediaStudioEditorAdminSuppressPolicy,
  AppRoute.admin: routeMediaStudioEditorAdminSuppressPolicy,
  AppRoute.adminOperators: routeMediaStudioEditorAdminSuppressPolicy,
  AppRoute.adminUsers: routeMediaStudioEditorAdminSuppressPolicy,
  AppRoute.adminMedia: routeMediaStudioEditorAdminSuppressPolicy,
  AppRoute.adminAssessments: routeMediaStudioEditorAdminSuppressPolicy,
  AppRoute.adminPro: routeMediaStudioEditorAdminSuppressPolicy,
  AppRoute.proReview: routeMediaStudioEditorAdminSuppressPolicy,
  AppRoute.adminConnect: routeMediaStudioEditorAdminSuppressPolicy,
  AppRoute.adminPracticeQuality: routeMediaStudioEditorAdminSuppressPolicy,
  AppRoute.staffPracticeReport: routeMediaStudioEditorAdminSuppressPolicy,
  AppRoute.adminSettings: routeMediaStudioEditorAdminSuppressPolicy,
  AppRoute.tierElection: routeMediaOnboardingCheckoutDisposePolicy,
  AppRoute.createProfile: routeMediaOnboardingCheckoutDisposePolicy,
  AppRoute.welcome: routeMediaOnboardingCheckoutDisposePolicy,
  AppRoute.profileSubscription: routeMediaOnboardingCheckoutDisposePolicy,
  AppRoute.checkout: routeMediaOnboardingCheckoutDisposePolicy,
  AppRoute.checkoutMembership: routeMediaOnboardingCheckoutDisposePolicy,
  AppRoute.checkoutSpecialOfferAcquisition:
      routeMediaOnboardingCheckoutDisposePolicy,
  AppRoute.checkoutReturn: routeMediaOnboardingCheckoutDisposePolicy,
  AppRoute.checkoutHostedCancel: routeMediaOnboardingCheckoutDisposePolicy,
  AppRoute.checkoutSuccess: routeMediaOnboardingCheckoutDisposePolicy,
  AppRoute.checkoutCancel: routeMediaOnboardingCheckoutDisposePolicy,
  AppRoute.subscribe: routeMediaOnboardingCheckoutDisposePolicy,
  AppRoute.courseIntro: routeMediaOnboardingCheckoutDisposePolicy,
  AppRoute.courseIntroRedirect: routeMediaOnboardingCheckoutDisposePolicy,
  AppRoute.landingRoot: routeMediaPublicPreAuthDisposePolicy,
  AppRoute.boot: routeMediaPublicPreAuthDisposePolicy,
  AppRoute.landing: routeMediaPublicPreAuthDisposePolicy,
  AppRoute.login: routeMediaPublicPreAuthDisposePolicy,
  AppRoute.signup: routeMediaPublicPreAuthDisposePolicy,
  AppRoute.invite: routeMediaPublicPreAuthDisposePolicy,
  AppRoute.invitations: routeMediaOnboardingCheckoutDisposePolicy,
  AppRoute.verifyEmail: routeMediaPublicPreAuthDisposePolicy,
  AppRoute.forgotPassword: routeMediaPublicPreAuthDisposePolicy,
  AppRoute.resetPassword: routeMediaPublicPreAuthDisposePolicy,
  AppRoute.specialOffer: routeMediaPublicPreAuthDisposePolicy,
  AppRoute.teacherProfile: routeMediaPublicPreAuthDisposePolicy,
  AppRoute.qualityAssurance: routeMediaPublicPreAuthDisposePolicy,
  AppRoute.privacy: routeMediaPublicPreAuthDisposePolicy,
  AppRoute.terms: routeMediaPublicPreAuthDisposePolicy,
  AppRoute.dataDeletion: routeMediaPublicPreAuthDisposePolicy,
};

RouteMediaPolicy resolveRouteMediaPolicyByName(String routeName) {
  return routeMediaPolicyByRouteName[routeName] ??
      routeMediaUnknownDisposePolicy;
}

RouteMediaPolicy resolveRouteMediaPolicy(String location) {
  final normalized = normalizeRouteMediaPolicyLocation(location);
  for (final entry in routeManifest) {
    if (_matchesPattern(entry.path, normalized)) {
      return resolveRouteMediaPolicyByName(entry.name);
    }
  }
  return routeMediaUnknownDisposePolicy;
}

String normalizeRouteMediaPolicyLocation(String location) {
  if (location.isEmpty) {
    return '/';
  }
  var normalized = location.trim();
  final queryIndex = normalized.indexOf('?');
  if (queryIndex >= 0) {
    normalized = normalized.substring(0, queryIndex);
  }
  final fragmentIndex = normalized.indexOf('#');
  if (fragmentIndex >= 0) {
    normalized = normalized.substring(0, fragmentIndex);
  }
  if (!normalized.startsWith('/')) {
    normalized = '/$normalized';
  }
  while (normalized.length > 1 && normalized.endsWith('/')) {
    normalized = normalized.substring(0, normalized.length - 1);
  }
  return normalized;
}

bool _matchesPattern(String pattern, String path) {
  final patternSegments = _segments(pattern);
  final pathSegments = _segments(path);
  if (patternSegments.length != pathSegments.length) {
    return false;
  }
  for (var i = 0; i < patternSegments.length; i += 1) {
    final expected = patternSegments[i];
    if (expected.startsWith(':')) {
      continue;
    }
    if (expected != pathSegments[i]) {
      return false;
    }
  }
  return true;
}

List<String> _segments(String path) {
  final trimmed = path.replaceAll(RegExp(r'^/+|/+$'), '');
  if (trimmed.isEmpty) {
    return const <String>[];
  }
  return trimmed.split('/');
}
