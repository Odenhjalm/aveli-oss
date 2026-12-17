import 'app_routes.dart';
import 'route_paths.dart';

enum IPhoneReadyRouteCategory {
  learnerRoom,
  hybridDetail,
  fullscreenExcluded,
  publicStandalone,
}

class IPhoneReadyRouteClassification {
  const IPhoneReadyRouteClassification({
    required this.routeName,
    required this.category,
    this.pathPattern,
  });

  final String routeName;
  final IPhoneReadyRouteCategory category;
  final String? pathPattern;
}

const List<IPhoneReadyRouteClassification> iPhoneReadyRouteClassifications = [
  IPhoneReadyRouteClassification(routeName: AppRoute.giftCards, pathPattern: RoutePath.giftCards, category: IPhoneReadyRouteCategory.fullscreenExcluded),
  IPhoneReadyRouteClassification(routeName: AppRoute.giftPackages, pathPattern: RoutePath.giftPackages, category: IPhoneReadyRouteCategory.fullscreenExcluded),
  IPhoneReadyRouteClassification(routeName: AppRoute.giftCardPurchase, pathPattern: RoutePath.giftCardPurchase, category: IPhoneReadyRouteCategory.fullscreenExcluded),
  IPhoneReadyRouteClassification(routeName: AppRoute.giftCardOrder, pathPattern: RoutePath.giftCardOrder, category: IPhoneReadyRouteCategory.fullscreenExcluded),
  IPhoneReadyRouteClassification(routeName: AppRoute.giftCardRedeem, pathPattern: RoutePath.giftCardRedeem, category: IPhoneReadyRouteCategory.fullscreenExcluded),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.diplomaRequirements,
    pathPattern: RoutePath.diplomaRequirements,
    category: IPhoneReadyRouteCategory.hybridDetail,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.ownDiploma,
    pathPattern: RoutePath.ownDiploma,
    category: IPhoneReadyRouteCategory.hybridDetail,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.studentPractice,
    pathPattern: RoutePath.studentPractice,
    category: IPhoneReadyRouteCategory.hybridDetail,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.practiceInvitation,
    pathPattern: RoutePath.practiceInvitation,
    category: IPhoneReadyRouteCategory.hybridDetail,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.practiceBookings,
    pathPattern: RoutePath.practiceBookings,
    category: IPhoneReadyRouteCategory.hybridDetail,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.practiceBooking,
    pathPattern: RoutePath.practiceBooking,
    category: IPhoneReadyRouteCategory.hybridDetail,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.practiceResponse,
    pathPattern: RoutePath.practiceResponse,
    category: IPhoneReadyRouteCategory.hybridDetail,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.practiceReceipt,
    pathPattern: RoutePath.practiceReceipt,
    category: IPhoneReadyRouteCategory.hybridDetail,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.connectAccountReturn,
    pathPattern: RoutePath.connectAccountReturn,
    category: IPhoneReadyRouteCategory.hybridDetail,
  ),

  IPhoneReadyRouteClassification(
    routeName: AppRoute.staffPracticeReport,
    pathPattern: RoutePath.staffPracticeReport,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.home,
    pathPattern: RoutePath.home,
    category: IPhoneReadyRouteCategory.learnerRoom,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.profile,
    pathPattern: RoutePath.profile,
    category: IPhoneReadyRouteCategory.learnerRoom,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.community,
    pathPattern: RoutePath.community,
    category: IPhoneReadyRouteCategory.learnerRoom,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.messages,
    pathPattern: RoutePath.messages,
    category: IPhoneReadyRouteCategory.learnerRoom,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.settings,
    pathPattern: RoutePath.settings,
    category: IPhoneReadyRouteCategory.learnerRoom,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.booking,
    pathPattern: RoutePath.booking,
    category: IPhoneReadyRouteCategory.learnerRoom,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.tarot,
    pathPattern: RoutePath.tarot,
    category: IPhoneReadyRouteCategory.learnerRoom,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.courseCatalog,
    pathPattern: RoutePath.courseCatalog,
    category: IPhoneReadyRouteCategory.learnerRoom,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.journey,
    pathPattern: RoutePath.journey,
    category: IPhoneReadyRouteCategory.learnerRoom,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.course,
    pathPattern: RoutePath.course,
    category: IPhoneReadyRouteCategory.hybridDetail,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.classroom,
    pathPattern: RoutePath.classroom,
    category: IPhoneReadyRouteCategory.hybridDetail,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.directMessage,
    pathPattern: RoutePath.directMessage,
    category: IPhoneReadyRouteCategory.hybridDetail,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.teacherProfile,
    pathPattern: RoutePath.teacherProfile,
    category: IPhoneReadyRouteCategory.hybridDetail,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.specialOffer,
    pathPattern: RoutePath.specialOffer,
    category: IPhoneReadyRouteCategory.hybridDetail,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.profileSubscription,
    pathPattern: RoutePath.profileSubscription,
    category: IPhoneReadyRouteCategory.hybridDetail,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.boot,
    pathPattern: RoutePath.boot,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.login,
    pathPattern: RoutePath.login,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.signup,
    pathPattern: RoutePath.signup,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.invite,
    pathPattern: RoutePath.invite,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.invitations,
    pathPattern: RoutePath.invitations,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.verifyEmail,
    pathPattern: RoutePath.verifyEmail,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.forgotPassword,
    pathPattern: RoutePath.forgotPassword,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.resetPassword,
    pathPattern: RoutePath.resetPassword,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.courseIntro,
    pathPattern: RoutePath.courseIntro,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.courseIntroRedirect,
    pathPattern: RoutePath.courseIntroRedirect,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.tierElection,
    pathPattern: RoutePath.tierElection,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.createProfile,
    pathPattern: RoutePath.createProfile,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.welcome,
    pathPattern: RoutePath.welcome,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.lesson,
    pathPattern: RoutePath.lesson,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.assessment,
    pathPattern: RoutePath.assessment,
    category: IPhoneReadyRouteCategory.hybridDetail,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.assessmentAttempt,
    pathPattern: RoutePath.assessmentAttempt,
    category: IPhoneReadyRouteCategory.hybridDetail,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.credentialVerify,
    pathPattern: RoutePath.credentialVerify,
    category: IPhoneReadyRouteCategory.publicStandalone,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.checkout,
    pathPattern: RoutePath.checkout,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.checkoutMembership,
    pathPattern: RoutePath.checkoutMembership,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.checkoutSpecialOfferAcquisition,
    pathPattern: RoutePath.checkoutSpecialOfferAcquisition,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.checkoutReturn,
    pathPattern: RoutePath.checkoutReturn,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.checkoutHostedCancel,
    pathPattern: RoutePath.checkoutHostedCancel,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.checkoutSuccess,
    pathPattern: RoutePath.checkoutSuccess,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.checkoutCancel,
    pathPattern: RoutePath.checkoutCancel,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.subscribe,
    pathPattern: RoutePath.subscribe,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.studio,
    pathPattern: RoutePath.studio,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.teacherHome,
    pathPattern: RoutePath.teacherHome,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.teacherClassroom,
    pathPattern: RoutePath.teacherClassroom,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.teacherCommunication,
    pathPattern: RoutePath.teacherCommunication,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.teacherLearnerDetail,
    pathPattern: RoutePath.teacherLearnerDetail,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.teacherEditor,
    pathPattern: RoutePath.teacherEditor,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.studioDiplomering,
    pathPattern: RoutePath.studioDiplomering,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.teacherEditorAssessments,
    pathPattern: RoutePath.teacherEditorAssessments,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.teacherIdentityStudio,
    pathPattern: RoutePath.teacherIdentityStudio,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.studioProfile,
    pathPattern: RoutePath.studioProfile,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.admin,
    pathPattern: RoutePath.admin,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.adminPracticeQuality,
    pathPattern: RoutePath.adminPracticeQuality,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.adminOperators,
    pathPattern: RoutePath.adminOperators,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.adminAssessments,
    pathPattern: RoutePath.adminAssessments,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.adminPro,
    pathPattern: RoutePath.adminPro,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.proReview,
    pathPattern: RoutePath.proReview,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.adminConnect,
    pathPattern: RoutePath.adminConnect,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.adminUsers,
    pathPattern: RoutePath.adminUsers,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.adminMedia,
    pathPattern: RoutePath.adminMedia,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.adminSettings,
    pathPattern: RoutePath.adminSettings,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.notFound,
    category: IPhoneReadyRouteCategory.fullscreenExcluded,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.landingRoot,
    pathPattern: RoutePath.landingRoot,
    category: IPhoneReadyRouteCategory.publicStandalone,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.landing,
    pathPattern: RoutePath.landing,
    category: IPhoneReadyRouteCategory.publicStandalone,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.qualityAssurance,
    pathPattern: RoutePath.qualityAssurance,
    category: IPhoneReadyRouteCategory.publicStandalone,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.privacy,
    pathPattern: RoutePath.privacy,
    category: IPhoneReadyRouteCategory.publicStandalone,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.terms,
    pathPattern: RoutePath.terms,
    category: IPhoneReadyRouteCategory.publicStandalone,
  ),
  IPhoneReadyRouteClassification(
    routeName: AppRoute.dataDeletion,
    pathPattern: RoutePath.dataDeletion,
    category: IPhoneReadyRouteCategory.publicStandalone,
  ),
];

final Map<String, IPhoneReadyRouteClassification>
iPhoneReadyRouteClassificationByRouteName = {
  for (final classification in iPhoneReadyRouteClassifications)
    classification.routeName: classification,
};

IPhoneReadyRouteClassification? classificationForRouteName(String routeName) {
  return iPhoneReadyRouteClassificationByRouteName[routeName];
}

IPhoneReadyRouteClassification? classificationForLocation(String location) {
  final normalized = _normalizeLocation(location);
  for (final classification in iPhoneReadyRouteClassifications) {
    final pathPattern = classification.pathPattern;
    if (pathPattern != null && _matchesPathPattern(pathPattern, normalized)) {
      return classification;
    }
  }
  return null;
}

bool isIPhoneReadyLearnerRoomEligible({
  required String routeName,
  required bool canEnterApp,
}) {
  final classification = classificationForRouteName(routeName);
  return canEnterApp &&
      classification?.category == IPhoneReadyRouteCategory.learnerRoom;
}

String _normalizeLocation(String location) {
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

bool _matchesPathPattern(String pattern, String location) {
  final normalizedPattern = _normalizeLocation(pattern);
  final patternSegments = _pathSegments(normalizedPattern);
  final locationSegments = _pathSegments(location);
  if (patternSegments.length != locationSegments.length) {
    return false;
  }
  for (var index = 0; index < patternSegments.length; index++) {
    final expected = patternSegments[index];
    if (expected.startsWith(':')) {
      continue;
    }
    if (expected != locationSegments[index]) {
      return false;
    }
  }
  return true;
}

List<String> _pathSegments(String path) {
  final trimmed = path.replaceAll(RegExp(r'^/+|/+$'), '');
  if (trimmed.isEmpty) {
    return const <String>[];
  }
  return trimmed.split('/');
}
