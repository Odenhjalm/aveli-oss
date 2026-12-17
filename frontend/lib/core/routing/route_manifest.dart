import 'package:aveli/core/routing/app_routes.dart';

import 'route_access.dart';
import 'route_paths.dart';

class RouteManifestEntry {
  const RouteManifestEntry({
    required this.name,
    required this.path,
    required this.access,
    this.redirectAuthed = false,
  });

  final String name;
  final String path;
  final RouteAccessLevel access;
  final bool redirectAuthed;

  bool get hasDynamicSegment => path.contains(':');
}

const List<RouteManifestEntry> routeManifest = [
  RouteManifestEntry(name: AppRoute.giftCards, path: RoutePath.giftCards, access: RouteAccessLevel.public),
  RouteManifestEntry(name: AppRoute.giftPackages, path: RoutePath.giftPackages, access: RouteAccessLevel.public),
  RouteManifestEntry(name: AppRoute.giftCardPurchase, path: RoutePath.giftCardPurchase, access: RouteAccessLevel.public),
  RouteManifestEntry(name: AppRoute.giftCardOrder, path: RoutePath.giftCardOrder, access: RouteAccessLevel.public),
  RouteManifestEntry(name: AppRoute.giftCardRedeem, path: RoutePath.giftCardRedeem, access: RouteAccessLevel.public),
  RouteManifestEntry(
    name: AppRoute.diplomaRequirements,
    path: RoutePath.diplomaRequirements,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.ownDiploma,
    path: RoutePath.ownDiploma,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.studentPractice,
    path: RoutePath.studentPractice,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.practiceInvitation,
    path: RoutePath.practiceInvitation,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.practiceBookings,
    path: RoutePath.practiceBookings,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.practiceBooking,
    path: RoutePath.practiceBooking,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.practiceResponse,
    path: RoutePath.practiceResponse,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.practiceReceipt,
    path: RoutePath.practiceReceipt,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.connectAccountReturn,
    path: RoutePath.connectAccountReturn,
    access: RouteAccessLevel.authenticated,
  ),

  RouteManifestEntry(
    name: AppRoute.staffPracticeReport,
    path: RoutePath.staffPracticeReport,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.landingRoot,
    path: RoutePath.landingRoot,
    access: RouteAccessLevel.public,
    redirectAuthed: false,
  ),
  RouteManifestEntry(
    name: AppRoute.boot,
    path: RoutePath.boot,
    access: RouteAccessLevel.public,
    redirectAuthed: false,
  ),
  RouteManifestEntry(
    name: AppRoute.landing,
    path: RoutePath.landing,
    access: RouteAccessLevel.public,
    redirectAuthed: false,
  ),
  RouteManifestEntry(
    name: AppRoute.login,
    path: RoutePath.login,
    access: RouteAccessLevel.public,
    redirectAuthed: true,
  ),
  RouteManifestEntry(
    name: AppRoute.signup,
    path: RoutePath.signup,
    access: RouteAccessLevel.public,
    redirectAuthed: true,
  ),
  RouteManifestEntry(
    name: AppRoute.invite,
    path: RoutePath.invite,
    access: RouteAccessLevel.public,
    redirectAuthed: false,
  ),
  RouteManifestEntry(
    name: AppRoute.invitations,
    path: RoutePath.invitations,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.verifyEmail,
    path: RoutePath.verifyEmail,
    access: RouteAccessLevel.public,
  ),
  RouteManifestEntry(
    name: AppRoute.forgotPassword,
    path: RoutePath.forgotPassword,
    access: RouteAccessLevel.public,
  ),
  RouteManifestEntry(
    name: AppRoute.resetPassword,
    path: RoutePath.resetPassword,
    access: RouteAccessLevel.public,
  ),
  RouteManifestEntry(
    name: AppRoute.courseIntro,
    path: RoutePath.courseIntro,
    access: RouteAccessLevel.public,
  ),
  RouteManifestEntry(
    name: AppRoute.courseIntroRedirect,
    path: RoutePath.courseIntroRedirect,
    access: RouteAccessLevel.public,
  ),
  RouteManifestEntry(
    name: AppRoute.qualityAssurance,
    path: RoutePath.qualityAssurance,
    access: RouteAccessLevel.public,
  ),
  RouteManifestEntry(
    name: AppRoute.courseCatalog,
    path: RoutePath.courseCatalog,
    access: RouteAccessLevel.public,
  ),
  RouteManifestEntry(
    name: AppRoute.journey,
    path: RoutePath.journey,
    access: RouteAccessLevel.public,
  ),
  RouteManifestEntry(
    name: AppRoute.course,
    path: RoutePath.course,
    access: RouteAccessLevel.public,
  ),
  RouteManifestEntry(
    name: AppRoute.specialOffer,
    path: RoutePath.specialOffer,
    access: RouteAccessLevel.public,
  ),
  RouteManifestEntry(
    name: AppRoute.lesson,
    path: RoutePath.lesson,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.assessment,
    path: RoutePath.assessment,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.assessmentAttempt,
    path: RoutePath.assessmentAttempt,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.credentialVerify,
    path: RoutePath.credentialVerify,
    access: RouteAccessLevel.public,
  ),
  RouteManifestEntry(
    name: AppRoute.teacherProfile,
    path: RoutePath.teacherProfile,
    access: RouteAccessLevel.public,
  ),
  RouteManifestEntry(
    name: AppRoute.privacy,
    path: RoutePath.privacy,
    access: RouteAccessLevel.public,
  ),
  RouteManifestEntry(
    name: AppRoute.terms,
    path: RoutePath.terms,
    access: RouteAccessLevel.public,
  ),
  RouteManifestEntry(
    name: AppRoute.dataDeletion,
    path: RoutePath.dataDeletion,
    access: RouteAccessLevel.public,
  ),
  RouteManifestEntry(
    name: AppRoute.home,
    path: RoutePath.home,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.classroom,
    path: RoutePath.classroom,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.messages,
    path: RoutePath.messages,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.directMessage,
    path: RoutePath.directMessage,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.profile,
    path: RoutePath.profile,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.createProfile,
    path: RoutePath.createProfile,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.welcome,
    path: RoutePath.welcome,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.profileSubscription,
    path: RoutePath.profileSubscription,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.checkout,
    path: RoutePath.checkout,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.checkoutMembership,
    path: RoutePath.checkoutMembership,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.tierElection,
    path: RoutePath.tierElection,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.checkoutSpecialOfferAcquisition,
    path: RoutePath.checkoutSpecialOfferAcquisition,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.checkoutReturn,
    path: RoutePath.checkoutReturn,
    access: RouteAccessLevel.public,
  ),
  RouteManifestEntry(
    name: AppRoute.checkoutHostedCancel,
    path: RoutePath.checkoutHostedCancel,
    access: RouteAccessLevel.public,
  ),
  RouteManifestEntry(
    name: AppRoute.checkoutSuccess,
    path: RoutePath.checkoutSuccess,
    access: RouteAccessLevel.public,
  ),
  RouteManifestEntry(
    name: AppRoute.checkoutCancel,
    path: RoutePath.checkoutCancel,
    access: RouteAccessLevel.public,
  ),
  RouteManifestEntry(
    name: AppRoute.tarot,
    path: RoutePath.tarot,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.subscribe,
    path: RoutePath.subscribe,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.booking,
    path: RoutePath.booking,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.sellerVisibility,
    path: RoutePath.sellerVisibility,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.settings,
    path: RoutePath.settings,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.community,
    path: RoutePath.community,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.admin,
    path: RoutePath.admin,
    access: RouteAccessLevel.admin,
  ),
  RouteManifestEntry(
    name: AppRoute.adminAssessments,
    path: RoutePath.adminAssessments,
    access: RouteAccessLevel.admin,
  ),
  RouteManifestEntry(
    name: AppRoute.adminPro,
    path: RoutePath.adminPro,
    access: RouteAccessLevel.admin,
  ),
  RouteManifestEntry(
    name: AppRoute.proReview,
    path: RoutePath.proReview,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.adminConnect,
    path: RoutePath.adminConnect,
    access: RouteAccessLevel.authenticated,
  ),
  RouteManifestEntry(
    name: AppRoute.adminPracticeQuality,
    path: RoutePath.adminPracticeQuality,
    access: RouteAccessLevel.admin,
  ),
  RouteManifestEntry(
    name: AppRoute.adminOperators,
    path: RoutePath.adminOperators,
    access: RouteAccessLevel.admin,
  ),
  RouteManifestEntry(
    name: AppRoute.adminUsers,
    path: RoutePath.adminUsers,
    access: RouteAccessLevel.admin,
  ),
  RouteManifestEntry(
    name: AppRoute.adminMedia,
    path: RoutePath.adminMedia,
    access: RouteAccessLevel.admin,
  ),
  RouteManifestEntry(
    name: AppRoute.adminSettings,
    path: RoutePath.adminSettings,
    access: RouteAccessLevel.admin,
  ),
  RouteManifestEntry(
    name: AppRoute.studio,
    path: RoutePath.studio,
    access: RouteAccessLevel.teacher,
  ),
  RouteManifestEntry(
    name: AppRoute.teacherClassroom,
    path: RoutePath.teacherClassroom,
    access: RouteAccessLevel.teacher,
  ),
  RouteManifestEntry(
    name: AppRoute.teacherHome,
    path: RoutePath.teacherHome,
    access: RouteAccessLevel.teacher,
  ),
  RouteManifestEntry(
    name: AppRoute.teacherCommunication,
    path: RoutePath.teacherCommunication,
    access: RouteAccessLevel.teacher,
  ),
  RouteManifestEntry(
    name: AppRoute.teacherLearnerDetail,
    path: RoutePath.teacherLearnerDetail,
    access: RouteAccessLevel.teacher,
  ),
  RouteManifestEntry(
    name: AppRoute.teacherEditor,
    path: RoutePath.teacherEditor,
    access: RouteAccessLevel.teacher,
  ),
  RouteManifestEntry(
    name: AppRoute.studioDiplomering,
    path: RoutePath.studioDiplomering,
    access: RouteAccessLevel.teacher,
  ),
  RouteManifestEntry(
    name: AppRoute.teacherEditorAssessments,
    path: RoutePath.teacherEditorAssessments,
    access: RouteAccessLevel.teacher,
  ),
  RouteManifestEntry(
    name: AppRoute.studioProfile,
    path: RoutePath.studioProfile,
    access: RouteAccessLevel.teacher,
  ),
];
