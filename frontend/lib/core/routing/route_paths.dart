abstract class RoutePath {
  RoutePath._();

  static const landingRoot = '/';
  static const boot = '/boot';
  static const landing = '/landing';
  static const login = '/login';
  static const signup = '/signup';
  static const invite = '/invite/:token';
  static const invitations = '/invitations';
  static const verifyEmail = '/verify';
  static const forgotPassword = '/forgot-password';
  static const resetPassword = '/reset-password';
  static const home = '/home';
  static const classroom = '/classrooms/:classroomId';
  static const courseIntro = '/course-intro';
  static const qualityAssurance = '/kvalitetssakring';
  static const courseCatalog = '/courses';
  static const journey = '/journey';
  static const courseIntroRedirect = '/course-intro-redirect';
  static const messages = '/messages';
  static const directMessage = '/messages/:uid';
  static const profile = '/profile';
  static const createProfile = '/create-profile';
  static const welcome = '/welcome';
  static const profileSubscription = '/profile/subscription';
  static const checkout = '/checkout/web';
  static const checkoutMembership = '/checkout/membership';
  static const tierElection = '/membership/tier-election';
  static const checkoutSpecialOfferAcquisition =
      '/checkout/special-offer-acquisition';
  static const checkoutReturn = '/checkout/return';
  static const checkoutHostedCancel = '/checkout/cancel';
  static const giftCards = '/presentkort';
  static const giftPackages = '/presentkort/utbildningspaket';
  static const giftCardPurchase = '/presentkort/kop';
  static const giftCardOrder = '/presentkort/order/:orderId';
  static const giftCardRedeem = '/presentkort/los-in';
  static const teacherProfile = '/teacher/profile/:id';
  static const tarot = '/tarot';
  static const admin = '/admin';
  static const adminOperators = '/admin/operators';
  static const adminAssessments = '/admin/assessments';
  static const adminPro = '/admin/pro';
  static const proReview = '/pro/review';
  static const adminConnect = '/admin/connect';
  static const adminPracticeQuality = '/admin/practice/quality';
  static const adminUsers = '/admin/users';
  static const adminMedia = '/admin/media-control';
  static const adminSettings = '/admin/settings';
  static const staffPracticeReport = '/practice/report-access';
  static const studio = '/studio';
  static const teacherClassroom = '/studio/classrooms/:classroomId';
  static const teacherHome = '/teacher';
  static const teacherCommunication = '/teacher/communication';
  static const teacherLearnerDetail =
      '/teacher/learners/:learnerId/courses/:courseId';
  static const teacherEditor = '/teacher/editor';
  static const studioDiplomering = '/studio/diplomering';
  static String diplomaWorkspace({
    String? familyId,
    String? courseId,
    String? area,
    String? review,
  }) {
    final query = {
      if (familyId != null) 'utbildning': familyId,
      if (courseId != null) 'kurs': courseId,
      if (area != null) 'vy': area,
      if (review != null) 'assessment_id': review,
    };
    return Uri(
      path: studioDiplomering,
      queryParameters: query.isEmpty ? null : query,
    ).toString();
  }

  static const teacherEditorAssessments =
      '/teacher/editor/assessments/:courseId';
  static const teacherIdentityStudio = '/studio/teacher-identity';
  static const studioProfile = '/studio/profile';
  static const subscribe = '/subscribe';
  static const booking = '/booking';
  static const privacy = '/privacy';
  static const terms = '/terms';
  static const dataDeletion = '/user-data-deletion-instructions';
  static const checkoutSuccess = '/success';
  static const checkoutCancel = '/cancel';
  static const settings = '/settings';
  static const sellerVisibility = '/settings/marketplace-visibility';
  static const community = '/community';
  static const course = '/course/:slug';
  static const specialOffer = '/offers/:id';
  static const lesson = '/lesson/:id';
  static const assessment = '/assessment/:id';
  static const assessmentAttempt = '/assessments/attempts/:id';
  static const diplomaRequirements = '/diploma/requirements/:familyId';
  static const ownDiploma = '/diploma/families/:familyId';
  static const studentPractice = '/practice/learner/:familyId/:roundRef';
  static const practiceInvitation = '/practice/invite/:token';
  static const practiceBookings = '/practice/bookings';
  static const practiceBooking = '/practice/bookings/:bookingRef';
  static const practiceResponse = '/practice/bookings/:bookingRef/response';
  static const practiceReceipt = '/practice/response-receipts/:receiptRef';
  static const connectAccountReturn = '/pro/account-step/:context/:contextRef';

  static const credentialVerify = '/diplom/:number';

  static String diplomaRequirementsWithFamily(
    String familyId, {
    String? roundRef,
    String? requirementsVersionRef,
  }) => Uri.parse('/diploma/requirements/${Uri.encodeComponent(familyId)}')
      .replace(
        queryParameters: {
          if (roundRef != null) 'round': roundRef,
          if (requirementsVersionRef != null) 'version': requirementsVersionRef,
        },
      )
      .toString();
  static String ownDiplomaWithFamily(
    String familyId, {
    String? revokedCredentialId,
  }) => Uri.parse('/diploma/families/${Uri.encodeComponent(familyId)}')
      .replace(
        queryParameters: {
          if (revokedCredentialId != null) 'revoked': revokedCredentialId,
        },
      )
      .toString();
  static String studentPracticeWithRound(String familyId, String roundRef) =>
      '/practice/learner/${Uri.encodeComponent(familyId)}/${Uri.encodeComponent(roundRef)}';
  static String practiceInvitationWithToken(
    String token, {
    String? rebooksBookingRef,
  }) => Uri.parse('/practice/invite/${Uri.encodeComponent(token)}')
      .replace(
        queryParameters: {
          if (rebooksBookingRef != null) 'rebooks': rebooksBookingRef,
        },
      )
      .toString();
  static String practiceBookingWithRef(String ref) =>
      '/practice/bookings/${Uri.encodeComponent(ref)}';
  static String practiceResponseWithRef(String ref) =>
      '${practiceBookingWithRef(ref)}/response';
  static String practiceReceiptWithRef(String ref) =>
      '/practice/response-receipts/${Uri.encodeComponent(ref)}';

  static String? diagnosticLocation(String? value) {
    if (value == null) return null;
    try {
      final uri = Uri.tryParse(value);
      if (uri == null || uri.hasAuthority && !uri.hasScheme) {
        return '<private-route>';
      }
      final segments = uri.pathSegments;
      if (segments.isNotEmpty && segments.first == 'presentkort') {
        return segments.length > 1 && segments[1] == 'order'
            ? giftCardOrder
            : uri.path;
      }
      if (segments.isNotEmpty && segments.first == 'practice') {
        if (segments.length > 1 && segments[1] == 'invite') {
          return '/practice/invite/:token';
        }
        if (segments.length > 1 && segments[1] == 'bookings') {
          return segments.length > 3
              ? '/practice/bookings/:bookingRef/response'
              : segments.length > 2
              ? '/practice/bookings/:bookingRef'
              : '/practice/bookings';
        }
        if (segments.length > 1 && segments[1] == 'response-receipts') {
          return '/practice/response-receipts/:receiptRef';
        }
        if (segments.length > 1 && segments[1] == 'learner') {
          return studentPractice;
        }
        return '/practice';
      }
      if (segments.length > 1 &&
          segments[0] == 'pro' &&
          segments[1] == 'account-step') {
        return connectAccountReturn;
      }
      return uri.path;
    } on FormatException {
      return '<private-route>';
    }
  }

  static const _invitationMembershipChoiceKey = 'invitation_choice';
  static const _invitationMembershipChoiceValue = 'membership';

  static bool hasInvitationMembershipChoice(Uri location) {
    final choice = location.queryParametersAll[_invitationMembershipChoiceKey];
    return !location.hasScheme &&
        !location.hasAuthority &&
        const {
          profileSubscription,
          checkoutMembership,
        }.contains(location.path) &&
        choice != null &&
        choice.length == 1 &&
        choice.single == _invitationMembershipChoiceValue;
  }

  static String withInvitationMembershipChoice(String location) {
    final uri = Uri.parse(location);
    if (uri.hasScheme ||
        uri.hasAuthority ||
        !const {profileSubscription, checkoutMembership}.contains(uri.path)) {
      return location;
    }
    return uri
        .replace(
          queryParameters: {
            ...uri.queryParameters,
            _invitationMembershipChoiceKey: _invitationMembershipChoiceValue,
          },
        )
        .toString();
  }

  static String courseWithSlug(String slug) => '/course/$slug';
  static String specialOfferWithId(String id) =>
      '/offers/${Uri.encodeComponent(id)}';
  static String inviteWithToken(String token) =>
      '/invite/${Uri.encodeComponent(token)}';
  static String lessonWithId(String id) => '/lesson/$id';
  static String credentialVerifyWithNumber(String number) =>
      '/diplom/${Uri.encodeComponent(number.trim())}';
  static String assessmentAttemptWithId(String attemptId) =>
      '/assessments/attempts/${Uri.encodeComponent(attemptId)}';
  static String assessmentWithId(
    String id, {
    String? courseId,
    String? courseFamilyId,
  }) {
    final query = <String, String>{
      if (courseId != null) 'course': courseId,
      if (courseFamilyId != null) 'family': courseFamilyId,
    };
    final path = '/assessment/${Uri.encodeComponent(id)}';
    if (query.isEmpty) return path;
    return Uri(path: path, queryParameters: query).toString();
  }

  static String classroomWithId(String classroomId) =>
      '/classrooms/${Uri.encodeComponent(classroomId.trim())}';
  static String teacherClassroomWithId(String classroomId) =>
      '/studio/classrooms/${Uri.encodeComponent(classroomId.trim())}';
  static String teacherProfileWithId(String id) => '/teacher/profile/$id';
  static String teacherEditorAssessmentsWithCourse(String courseId) =>
      '/teacher/editor/assessments/${Uri.encodeComponent(courseId.trim())}';
  static String teacherLearnerDetailWithIds({
    required String learnerId,
    required String courseId,
  }) =>
      '/teacher/learners/${Uri.encodeComponent(learnerId.trim())}/courses/${Uri.encodeComponent(courseId.trim())}';
  static String directMessageWithUid(String uid) => '/messages/$uid';
}
