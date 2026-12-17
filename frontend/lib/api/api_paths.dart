class ApiPaths {
  ApiPaths._();

  static const authRequestPasswordReset = '/auth/forgot-password';
  static const authResetPassword = '/auth/reset-password';
  static const authRefresh = '/auth/refresh';
  static const authSessionRecovery = authRefresh;
  static const authMe = '/profiles/me';
  static const authLogin = '/auth/login';
  static const authRegister = '/auth/register';
  static const authInvitationsActivate = '/auth/invitations/activate';
  static const authInvitationsPending = '/auth/invitations/pending';
  static String authInvitationAccept(String invitationId) =>
      '/auth/invitations/${Uri.encodeComponent(invitationId)}/accept';
  static const authSendVerification = '/auth/send-verification';
  static const authVerifyEmail = '/auth/verify-email';
  static const authOnboardingCreateProfile = '/auth/onboarding/create-profile';
  static const authOnboardingProfileNotice = '/auth/onboarding/profile-notice';
  static const authOnboardingWelcomePage = '/auth/onboarding/welcome-page';
  static const authOnboardingComplete = '/auth/onboarding/complete';
  static const entryState = '/entry-state';
  static const appRenderInputs = '/app/render-inputs';
  static const accountDeletionPreflight = '/account/deletion/preflight';
  static const accountDeletionExecute = '/account/deletion/execute';

  static const acquisitionIntents = '/api/acquisition-intents';
  static const acquisitionIntentNext = '/api/acquisition-intents/next';

  static const billingCreateSubscription = '/api/billing/create-subscription';
  static const billingOnboardingCheckoutState =
      '/api/billing/onboarding-checkout-state';
  static const billingReactivateMembership =
      '/api/billing/reactivate-membership';
  static const billingResolveCheckoutSession =
      '/api/billing/resolve-checkout-session';
  static const billingCancelSubscriptionIntent =
      '/api/billing/cancel-subscription-intent';
  static const billingAppleCancelSubscriptionIntent =
      '/api/billing/apple/cancel-subscription-intent';
  static const billingGoogleCancelSubscriptionIntent =
      '/api/billing/google/cancel-subscription-intent';
  static const checkoutCreate = '/api/checkout/create';
  static const marketingConversionSignal = '/api/marketing/conversion-signal';
  static const marketingConsentDecision = '/api/marketing/consent-decision';
  static const marketingConversionSignalRevoke =
      '/api/marketing/conversion-signal';
  static const discoveryCourseCatalogFeaturedPackages =
      '/api/discovery/course-catalog/featured-packages';
  static String specialOfferCheckoutSession(String specialOfferId) =>
      '/api/special-offers/${Uri.encodeComponent(specialOfferId.trim())}/checkout-session';
  static String specialOfferAcquisitionCheckoutSession(String specialOfferId) =>
      '/api/special-offers/${Uri.encodeComponent(specialOfferId.trim())}/acquisition-checkout-session';
  static const nativePaymentsPrepare = '/api/native-payments/prepare';
  static const nativePaymentsAppleVerify = '/api/native-payments/apple/verify';
  static const referralsRedeem = '/referrals/redeem';
  static const invitationsRedeem = '/invitations/redeem';
  static String invitationsEntry(String token) =>
      '/invitations/${Uri.encodeComponent(token)}/entry';
  static const adminSettings = '/admin/settings';
  static const adminMediaHealth = '/admin/media/health';
  static const adminOperatorWorkloads = '/admin/observatory/operators';
  static String adminCanonicalObservatory(String flowId) =>
      '/admin/observatory/${Uri.encodeComponent(flowId.trim())}';
  static const teacherOperations = '/teacher/operations';
  static String teacherLearnerDetail({
    required String learnerId,
    required String courseId,
  }) =>
      '/teacher/operations/learners/${Uri.encodeComponent(learnerId.trim())}/courses/${Uri.encodeComponent(courseId.trim())}';
  static const notifications = '/notifications';
  static const notificationDevices = '/notifications/devices';
  static const notificationPreferences = '/notifications/preferences';
  static const notificationProDecisions = '/notifications/pro-decisions';

  static String notificationPreference(String notificationType) =>
      '/notifications/preferences/${Uri.encodeComponent(notificationType.trim())}';

  static String notificationRead(String notificationId) =>
      '/notifications/$notificationId/read';

  static String notificationDevice(String deviceId) =>
      '/notifications/devices/$deviceId';

  static const profileAvatarInit = '/api/media/profile-avatar/init';
  static const profileAvatarAttach = '/api/profile/avatar/attach';

  static String mediaAssetUploadBytes(String mediaAssetId) =>
      '/api/media-assets/$mediaAssetId/upload-bytes';

  static String mediaAssetUploadCompletion(String mediaAssetId) =>
      '/api/media-assets/$mediaAssetId/upload-completion';

  static String mediaAssetStatus(String mediaAssetId) =>
      '/api/media-assets/$mediaAssetId/status';

  static const teacherPresenceAssetLibrary =
      '/api/teacher-presence/assets/library';

  static const teacherPresenceAssetUploadIntent =
      '/api/teacher-presence/assets/upload-intent';

  static const teacherPresenceAssetActivation =
      '/api/teacher-presence/assets/activate';

  static String teacherPresenceAssetSelect(String presenceAssetId) =>
      '/api/teacher-presence/assets/${Uri.encodeComponent(presenceAssetId.trim())}/select';

  static String teacherPresenceAssetDelete(String presenceAssetId) =>
      '/api/teacher-presence/assets/${Uri.encodeComponent(presenceAssetId.trim())}';

  static String teacherPresenceAssetOrder() =>
      '/api/teacher-presence/assets/order';

  static String courseAssessments(String courseId) =>
      '/courses/${Uri.encodeComponent(courseId.trim())}/assessments';

  static String courseFamilyDiplomaGate(String courseFamilyId) =>
      '/course-families/${Uri.encodeComponent(courseFamilyId.trim())}/diploma-gate';

  static const assessmentPresentationTexts = '/assessments/presentation-texts';
  static const operatorAssessments = '/operator/assessments';
  static const proMe = '/pro/me';
  static const proPresentations = '/pro/presentations';
  static const proAnswers = '/pro/answers';
  static const proApplicationTermsCurrent = '/pro/application-terms/current';
  static String proApplicationSubmissions(String ref) =>
      '/pro/applications/${Uri.encodeComponent(ref)}/submissions';
  static String proCommand(String id) =>
      '/pro/commands/${Uri.encodeComponent(id)}';
  static const practiceTexts = '/practice/presentation-texts';
  static const operatorPracticeQuality = '/operator/practice/quality';
  static const operatorPracticeFailedSessions =
      '/operator/practice/failed-sessions';
  static String operatorPracticeQualityDetail(String ref) {
    if (ref.isEmpty || ref == '.' || ref == '..') throw const FormatException('Invalid quality reference');
    return '$operatorPracticeQuality/${Uri.encodeComponent(ref)}';
  }

  static String practiceInvitation(String token) =>
      '/practice/invitations/${Uri.encodeComponent(token)}';
  static String practiceAccept(String token) =>
      '${practiceInvitation(token)}/bookings';
  static const practiceBookings = '/practice/bookings';
  static String practiceBooking(String ref) =>
      '$practiceBookings/${Uri.encodeComponent(ref)}';
  static String practiceCancel(String ref) => '${practiceBooking(ref)}/cancel';
  static String practiceResponse(String ref) =>
      '${practiceBooking(ref)}/response';
  static String practiceResponses(String ref) =>
      '${practiceBooking(ref)}/responses';
  static String practiceCorrection(String ref) =>
      '/practice/responses/${Uri.encodeComponent(ref)}/corrections';
  static String practiceReceipt(String ref) =>
      '/practice/response-receipts/${Uri.encodeComponent(ref)}';
  static String practiceCommand(String id) =>
      '/practice/commands/${Uri.encodeComponent(id)}';
  static String diplomaRequirements(String familyId) =>
      '/course-families/${Uri.encodeComponent(familyId)}/diploma-requirements';
  static String exactDiplomaRequirements(String familyId, String roundRef) =>
      '/course-families/${Uri.encodeComponent(familyId)}/qualification-rounds/${Uri.encodeComponent(roundRef)}/requirements';

  static const proPresentationTexts = '/pro/presentation-texts';
  static const operatorProApplications = '/operator/pro/applications';
  static const operatorProAccounts = '/operator/pro/accounts';
  static String operatorProApplication(String applicationRef) =>
      '/operator/pro/applications/${Uri.encodeComponent(applicationRef.trim())}';
  static String operatorProDecisions(String applicationRef) =>
      '${operatorProApplication(applicationRef)}/decisions';
  static String operatorProAccount(String subjectRef) =>
      '/operator/pro/accounts/${Uri.encodeComponent(subjectRef.trim())}';
  static String operatorProSuspensions(String subjectRef) =>
      '${operatorProAccount(subjectRef)}/suspensions';
  static String operatorProReinstatementDecisions(String subjectRef) =>
      '${operatorProAccount(subjectRef)}/reinstatement-decisions';
  static String operatorProCommand(String commandId) =>
      '/operator/pro/commands/${Uri.encodeComponent(commandId.trim())}';
  static const connectTeacherRequests = '/connect-account/teacher-requests';
  static const marketplaceCalendar = '/marketplace-calendar';
  static const sellerDirectory = '/marketplace/sellers';
  static const sellerDirectoryTexts = '/marketplace/texts';
  static const sellerListingChoice = '/marketplace/me/listing-choice';
  static const sellerListingWithdrawals = '$sellerListingChoice/withdrawals';
  static const sellerListingExport = '$sellerListingChoice/export';
  static String sellerDirectorySeller(String sellerRef) =>
      '$sellerDirectory/${Uri.encodeComponent(sellerRef)}';
  static String sellerDirectoryOptions(String sellerRef, String sessionRef) =>
      '${sellerDirectorySeller(sellerRef)}/sessions/${Uri.encodeComponent(sessionRef)}/options';
  static const teacherSessions = '/teacher-sessions';
  static const teacherSessionsOpen = '/teacher-sessions/open';
  static const teacherSessionsMine = '/teacher-sessions/mine';
  static const sellerScheduling = '/teacher-sessions/scheduling';
  static const sellerSchedulingOffers = '$sellerScheduling/offers';
  static const sellerSchedulingOpen = '$sellerScheduling/open';
  static const sellerSchedulingBreaks = '$sellerScheduling/breaks';
  static const sellerSchedulingReservations = '$sellerScheduling/reservations';
  static String sellerSchedulingOffer(String offerId, String action) =>
      '$sellerSchedulingOffers/${Uri.encodeComponent(offerId)}/$action';
  static String sellerSchedulingWindow(String windowId) =>
      '$sellerScheduling/availability/${Uri.encodeComponent(windowId)}/withdraw';
  static String sellerSchedulingBreak(String breakId, String action) =>
      '$sellerSchedulingBreaks/${Uri.encodeComponent(breakId)}/$action';
  static const teacherBookingsMine = '/teacher-bookings/mine';
  static const teacherBookingsSold = '/teacher-bookings/sold';
  static const teacherSellerTerms = '/teacher-sessions/seller-terms';
  static const teacherSellerFamilies = '/teacher-sessions/seller-families';
  static String sessionBooking(String ref) =>
      '/session-bookings/${Uri.encodeComponent(ref)}';
  static String sessionBookingCommand(String ref, String command) =>
      '${sessionBooking(ref)}/$command';
  static const operatorSessionMoneyCases = '/operator/session-money/cases';
  static String operatorSessionMoneyDecision(String ref) =>
      '$operatorSessionMoneyCases/${Uri.encodeComponent(ref)}/decisions';
  static String operatorSessionMoneyRerun(String ref) =>
      '/operator/session-money/bookings/${Uri.encodeComponent(ref)}/reruns';
  static String operatorSessionMoneyWriteOff(String ref) =>
      '/operator/session-money/bookings/${Uri.encodeComponent(ref)}/debt-write-offs';
  static String operatorSessionMoneyBooking(String ref) =>
      '/operator/session-money/bookings/${Uri.encodeComponent(ref)}';
  static String operatorSessionMoneyErrorRecovery(String ref) =>
      '${operatorSessionMoneyBooking(ref)}/error-recoveries';
  static const sessionMoneyFeeInvoices = '/session-money/fee-invoices';
  static String sessionMoneyStatement(String month) =>
      '/session-money/statements/${Uri.encodeComponent(month)}';
  static const teacherSellerTermsAcceptances =
      '/teacher-sessions/seller-terms/acceptances';
  static const teacherBuyerTerms = '/teacher-sessions/buyer-terms';
  static String teacherSlotWithdrawals(String slotId) =>
      '/teacher-sessions/slots/$slotId/withdrawals';
  static String teacherSlotReservations(String slotId) =>
      '/teacher-sessions/slots/$slotId/reservations';
  static String teacherReservationReleases(String reservationId) =>
      '/teacher-sessions/reservations/$reservationId/releases';
  static String teacherReservationCheckouts(String reservationId) =>
      '/teacher-sessions/reservations/$reservationId/checkouts';
  static const connectAccountMe = '/connect-account/me';
  static const connectAccountOnboardingLinks =
      '/connect-account/onboarding-links';
  static const connectAccountStatusRefreshes =
      '/connect-account/status-refreshes';
  static const connectAccountClosureRequests =
      '/connect-account/closure-requests';
  static const connectAccountClosureRequestWithdrawals =
      '/connect-account/closure-request-withdrawals';
  static const connectAccountTexts = '/connect-account/texts';
  static String connectAccountCommand(String commandId) =>
      '/connect-account/commands/${Uri.encodeComponent(commandId.trim())}';
  static const operatorConnectAccounts = '/operator/connect-accounts';
  static String operatorConnectAccount(String subjectRef) =>
      '/operator/connect-accounts/${Uri.encodeComponent(subjectRef.trim())}';
  static String operatorConnectCreationResumptions(String subjectRef) =>
      '${operatorConnectAccount(subjectRef)}/creation-resumptions';
  static String operatorConnectReviews(String subjectRef) =>
      '${operatorConnectAccount(subjectRef)}/reviews';
  static String operatorConnectClosureDecisions(String subjectRef) =>
      '${operatorConnectAccount(subjectRef)}/closure-decisions';
  static String operatorConnectCommand(String commandId) =>
      '/operator/connect-accounts/commands/${Uri.encodeComponent(commandId.trim())}';
  static const operatorAveliDraftQuestions =
      '/operator/assessments/aveli-quality-assurance/draft/questions';
  static const operatorAveliPublish =
      '/operator/assessments/aveli-quality-assurance/publish';

  static String operatorAssessmentVersion(String assessmentId, int version) =>
      '/operator/assessments/${Uri.encodeComponent(assessmentId.trim())}/versions/$version';

  static String operatorAssessmentVersionApprove(
    String assessmentId,
    int version,
  ) => '${operatorAssessmentVersion(assessmentId, version)}/approve';

  static String operatorCredentialTitleApprove(String familyId) =>
      '/operator/course-families/${Uri.encodeComponent(familyId.trim())}/credential-definition/approve-title';

  static String assessmentContext(String assessmentId) =>
      '/assessments/${Uri.encodeComponent(assessmentId.trim())}/context';

  static String assessmentAttempts(String assessmentId) =>
      '/assessments/${Uri.encodeComponent(assessmentId.trim())}/attempts';

  static String assessmentAttemptSubmit(String attemptId) =>
      '/assessments/attempts/${Uri.encodeComponent(attemptId.trim())}/submit';

  static String assessmentAttempt(String attemptId) =>
      '/assessments/attempts/${Uri.encodeComponent(attemptId.trim())}';

  static String assessmentAttemptCancel(String attemptId) =>
      '${assessmentAttempt(attemptId)}/cancel';

  static String assessmentAttemptQualificationRecovery(String attemptId) =>
      '${assessmentAttempt(attemptId)}/qualification-recovery';

  static String courseFamilyAttemptState(String familyId) =>
      '/course-families/${Uri.encodeComponent(familyId.trim())}/diploma-attempt-state';

  static const credentialsVisibility = '/credentials/visibility';

  static String credentialVerify(String credentialNumber) =>
      '/credentials/verify/${Uri.encodeComponent(credentialNumber.trim())}';

  static String communityProfileWindow(String userId) =>
      '/community/profiles/${Uri.encodeComponent(userId.trim())}/window';

  static String studioDiplomaOverview(String familyId) =>
      '/studio/course-families/${Uri.encodeComponent(familyId)}/diploma-overview';
  static String studioCourseAssessments(String courseId) =>
      '/studio/courses/${Uri.encodeComponent(courseId.trim())}/assessments';

  static String studioCourseAssessmentGenerationRuns(String courseId) =>
      '/studio/courses/${Uri.encodeComponent(courseId.trim())}/assessment-generation-runs';

  static String studioCourseAssessmentStep(String courseId) =>
      '/studio/courses/${Uri.encodeComponent(courseId.trim())}/assessment-step';

  static String studioAssessmentGenerationRun(String runId) =>
      '/studio/assessment-generation-runs/${Uri.encodeComponent(runId.trim())}';

  static String studioAssessment(String assessmentId) =>
      '/studio/assessments/${Uri.encodeComponent(assessmentId.trim())}';

  static String studioAssessmentDraftQuestions(String assessmentId) =>
      '${studioAssessment(assessmentId)}/draft/questions';

  static String studioAssessmentDraftQuestion(
    String assessmentId,
    String questionId,
  ) =>
      '${studioAssessmentDraftQuestions(assessmentId)}/${Uri.encodeComponent(questionId.trim())}';

  static String studioAssessmentDraftQuestionApprove(
    String assessmentId,
    String questionId,
  ) => '${studioAssessmentDraftQuestion(assessmentId, questionId)}/approve';

  static String studioAssessmentDraftQuestionReject(
    String assessmentId,
    String questionId,
  ) => '${studioAssessmentDraftQuestion(assessmentId, questionId)}/reject';

  static String studioAssessmentDraftQuestionRegenerate(
    String assessmentId,
    String questionId,
  ) => '${studioAssessmentDraftQuestion(assessmentId, questionId)}/regenerate';

  static String studioAssessmentReviewSubmit(String assessmentId) =>
      '${studioAssessment(assessmentId)}/draft/review-submissions';

  static String studioAssessmentReviewWithdraw(
    String assessmentId,
    String submissionId,
  ) =>
      '${studioAssessment(assessmentId)}/review-submissions/${Uri.encodeComponent(submissionId)}/withdraw';

  static String operatorAssessmentReviewReturn(
    String assessmentId,
    String submissionId,
  ) =>
      '/operator/assessments/${Uri.encodeComponent(assessmentId)}/review-submissions/${Uri.encodeComponent(submissionId)}/return';

  static String studioAssessmentPublish(String assessmentId) =>
      '${studioAssessment(assessmentId)}/publish';

  static String studioAssessmentVersions(String assessmentId) =>
      '${studioAssessment(assessmentId)}/versions';

  static String studioCourseFamilyCredentialDefinition(String courseFamilyId) =>
      '/studio/course-families/${Uri.encodeComponent(courseFamilyId.trim())}/credential-definition';

  static String studioCourseFamilyCredentialResults(String courseFamilyId) =>
      '/studio/course-families/${Uri.encodeComponent(courseFamilyId.trim())}/credential-results';
}
