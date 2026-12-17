import 'package:aveli/features/classrooms/data/classroom_invitation.dart';
import 'package:aveli/features/invitations/presentation/live_lesson_invitation.dart';
import 'package:aveli/features/offers/presentation/special_offer_result_page.dart';
import 'package:aveli/features/gift_cards/data/gift_card_api.dart';
import 'package:aveli/features/gift_cards/presentation/gift_card_navigation.dart';
import 'package:aveli/features/gift_cards/presentation/gift_card_pages.dart';
import 'package:aveli/features/gift_cards/presentation/gift_purchase_button.dart';
import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/payments/presentation/membership_tier_election_page.dart';
import 'package:aveli/core/bootstrap/auth_boot_page.dart';
import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/core/consent/consent_service.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/hash_url_hygiene.dart';
import 'package:aveli/core/routing/not_found_page.dart';
import 'package:aveli/core/routing/route_access.dart';
import 'package:aveli/core/routing/route_decision_trace.dart';
import 'package:aveli/core/routing/route_manifest.dart';
import 'package:aveli/core/routing/auth_redirect.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/routing/route_session.dart';
import 'package:aveli/core/routing/route_extras.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/shared/media/runtime/ambient_media_runtime_controller.dart';
import 'package:aveli/features/admin/presentation/admin_operators_page.dart';
import 'package:aveli/features/auth/presentation/forgot_password_page.dart';
import 'package:aveli/features/auth/presentation/login_page.dart';
import 'package:aveli/features/auth/presentation/new_password_page.dart';
import 'package:aveli/features/auth/presentation/settings_page.dart';
import 'package:aveli/features/payments/presentation/seller_listing_choice.dart';
import 'package:aveli/features/auth/presentation/signup_page.dart';
import 'package:aveli/features/auth/presentation/verify_email_page.dart';
import 'package:aveli/features/admin/presentation/admin_users_page.dart';
import 'package:aveli/features/community/presentation/admin_page.dart';
import 'package:aveli/features/community/presentation/admin_settings_page.dart';
import 'package:aveli/features/community/presentation/community_page.dart';
import 'package:aveli/features/classrooms/presentation/classroom_page.dart';
import 'package:aveli/features/home/presentation/home_dashboard_page.dart';
import 'package:aveli/features/media_control_plane/admin/media_control_dashboard.dart';
import 'package:aveli/features/community/presentation/profile_page.dart'
    as community_profile;
import 'package:aveli/features/community/presentation/tarot_page.dart';
import 'package:aveli/features/community/presentation/teacher_profile_page.dart';
import 'package:aveli/features/profile/presentation/my_subscription_page.dart';
import 'package:aveli/features/courses/presentation/course_intro_page.dart';
import 'package:aveli/features/courses/presentation/course_intro_redirect_page.dart';
import 'package:aveli/features/courses/presentation/course_catalog_page.dart';
import 'package:aveli/features/courses/presentation/course_page.dart';
import 'package:aveli/features/assessments/presentation/assessment_page.dart';
import 'package:aveli/features/assessments/presentation/diploma_verify_page.dart';
import 'package:aveli/features/assessments/presentation/diploma_requirements_page.dart';
import 'package:aveli/features/connect/member/connect_account_return_page.dart';
import 'package:aveli/features/practice/student/student_page.dart';
import 'package:aveli/features/practice/recipient/recipient_page.dart';
import 'package:aveli/features/assessments/operator/operator_assessments_page.dart';
import 'package:aveli/features/pro/operator/pro_operator_page.dart';
import 'package:aveli/features/connect/operator/connect_operator_page.dart';
import 'package:aveli/features/courses/presentation/lesson_page.dart';
import 'package:aveli/features/offers/navigation/special_offer_navigation.dart';
import 'package:aveli/features/offers/presentation/special_offer_acquisition_checkout_page.dart';
import 'package:aveli/features/offers/presentation/special_offer_package_page.dart';
import 'package:aveli/features/invitations/presentation/invite_entry_page.dart';
import 'package:aveli/features/invitations/presentation/pending_invitations_page.dart';
import 'package:aveli/features/landing/presentation/landing_page.dart';
import 'package:aveli/features/landing/presentation/quality_assurance_page.dart';
import 'package:aveli/shared/navigation/main_menu_destination.dart';
import 'package:aveli/shared/navigation/account_entry_return.dart';
import 'package:aveli/features/landing/presentation/legal/data_deletion_page.dart';
import 'package:aveli/features/landing/presentation/legal/privacy_page.dart';
import 'package:aveli/features/landing/presentation/legal/terms_page.dart';
import 'package:aveli/features/messages/presentation/chat_page.dart';
import 'package:aveli/features/messages/presentation/messages_page.dart';
import 'package:aveli/features/onboarding/onboarding_profile_page.dart';
import 'package:aveli/features/payments/presentation/booking_page.dart';
import 'package:aveli/features/payments/presentation/subscribe_screen.dart';
import 'package:aveli/features/onboarding/welcome_page.dart';
import 'package:aveli/features/paywall/presentation/checkout_result_page.dart';
import 'package:aveli/features/paywall/presentation/checkout_webview_page.dart';
import 'package:aveli/features/studio/presentation/course_editor_page.dart';
import 'package:aveli/features/studio/presentation/profile_media_page.dart';
import 'package:aveli/features/studio/presentation/studio_diplomering_page.dart';
import 'package:aveli/features/studio/presentation/studio_page.dart';
import 'package:aveli/features/practice/presentation/staff_practice_report_page.dart';
import 'package:aveli/features/practice/quality/quality_page.dart';
import 'package:aveli/features/studio/presentation/teacher_classroom_page.dart';
import 'package:aveli/features/communication_central/presentation/teacher_communication_central_page.dart';
import 'package:aveli/features/teacher_operations/application/teacher_operations_providers.dart';
import 'package:aveli/features/teacher_operations/presentation/teacher_dashboard_page.dart';
import 'package:aveli/features/teacher_operations/presentation/teacher_learner_detail_page.dart';
import 'package:aveli/features/teacher_identity/presentation/teacher_identity_editor_page.dart';
import 'package:aveli/shared/utils/slug_validator.dart';

class AppRouterNotifier extends ChangeNotifier {
  AppRouterNotifier(this.ref) {
    _sessionSub = ref.listen<RouteSessionSnapshot>(
      routeSessionSnapshotProvider,
      (previous, next) => notifyListeners(),
    );
  }

  final Ref ref;
  late final ProviderSubscription<RouteSessionSnapshot> _sessionSub;
  bool _loggedBootHoldResolution = false;
  bool _loggedProtectedHomeResolution = false;
  bool _loggedProtectedEntryActResolution = false;

  RouteSessionSnapshot get session => ref.read(routeSessionSnapshotProvider);

  String? handleRedirect(GoRouterState state, {GoRouter? router}) {
    if (router != null) {
      final target = kIsWeb ? null : nativeLessonInvitationLocation(state.uri);
      if (target != null) {
        final config = router.configuration;
        final internal = config.buildTopLevelGoRouterState(
          config.findMatch(Uri.parse(target)),
        );
        return _redirectForSession(internal) ?? target;
      }
      state = _visibleStateForRedirect(router, state);
    }
    return _redirectForSession(state);
  }

  String? _redirectForSession(GoRouterState state) {
    final session = ref.read(routeSessionSnapshotProvider);
    final releasePolicy = _releasePolicy();
    final restrictedTarget = _restrictedRouteTarget(state, releasePolicy);
    if (restrictedTarget != null) {
      return _redirectWithTrace(
        state,
        session: session,
        target: restrictedTarget,
        decisionReasonClass: RouteDecisionReasonClass.restrictedRouteBlocked,
        decisionPath: const <String>[
          'route_restriction_checked',
          'restricted_path_matched',
          'restricted_redirect_selected',
        ],
        evaluatedConditions: const <String, bool>{
          'restricted_route_blocked': true,
        },
      );
    }

    final legacyInvitationTarget = _legacyInvitationEntryTarget(state.uri);
    if (legacyInvitationTarget != null) {
      replaceVisibleUrlWithHashRoute(legacyInvitationTarget);
      return _redirectWithTrace(
        state,
        session: session,
        target: legacyInvitationTarget,
        decisionReasonClass: RouteDecisionReasonClass.specialRouteAllowed,
        decisionPath: const <String>[
          'legacy_invitation_query_detected',
          'canonical_invite_route_selected',
        ],
        evaluatedConditions: const <String, bool>{
          'legacy_invitation_target_present': true,
        },
      );
    }

    final isInviteRoute = _isInviteRoute(state);
    if (isInviteRoute) {
      return _allowWithTrace(
        state,
        session: session,
        decisionReasonClass: RouteDecisionReasonClass.specialRouteAllowed,
        decisionPath: const <String>[
          'invite_route_detected',
          'special_route_allowed',
        ],
        evaluatedConditions: const <String, bool>{'is_invite_route': true},
      );
    }
    final isPasswordResetRoute = _isPasswordResetRoute(state);

    if (state.matchedLocation == RoutePath.subscribe) {
      if (releasePolicy.hideCheckout) {
        return _redirectWithTrace(
          state,
          session: session,
          target: RoutePath.home,
          decisionReasonClass: RouteDecisionReasonClass.checkoutHiddenBlocked,
          decisionPath: const <String>[
            'subscribe_route_detected',
            'checkout_hidden_by_release_policy',
            'home_selected',
          ],
          evaluatedConditions: const <String, bool>{'checkout_hidden': true},
        );
      }
      return _redirectWithTrace(
        state,
        session: session,
        target: RoutePath.checkoutMembership,
        decisionReasonClass: RouteDecisionReasonClass.needsPaymentCheckout,
        decisionPath: const <String>[
          'subscribe_route_detected',
          'membership_checkout_selected',
        ],
        evaluatedConditions: const <String, bool>{'subscribe_alias': true},
      );
    }

    final meta = _resolveRouteMeta(state);
    final isBootRoute = state.matchedLocation == RoutePath.boot;
    final isAuthEntryRoute = _isAuthEntryRoute(state);

    final visibilityTarget = isBootRoute || isAuthEntryRoute
        ? Uri.tryParse(readAuthRedirect(state.uri) ?? '')
        : state.uri;
    final isVisibility = visibilityTarget != null &&
        !visibilityTarget.hasScheme && !visibilityTarget.hasAuthority &&
        visibilityTarget.path == RoutePath.sellerVisibility;
    if (isVisibility && session.hasEntryState) {
      return _redirectWithTrace(state, session: session,
        target: RoutePath.sellerVisibility,
        decisionReasonClass: RouteDecisionReasonClass.allowedAuthenticatedRoute,
        decisionPath: const ['authenticated_listing_withdrawal']);
    }
    if (isVisibility && !session.isEntryStateLoading && !isAuthEntryRoute) {
      return _redirectWithTrace(state, session: session,
        target: state.namedLocation(AppRoute.login,
          queryParameters: authRedirectParameters(RoutePath.sellerVisibility)),
        decisionReasonClass: RouteDecisionReasonClass.missingEntryStateLogin,
        decisionPath: const ['listing_withdrawal_requires_identity']);
    }

    final bookingTarget = isBootRoute || isAuthEntryRoute
        ? Uri.tryParse(readAuthRedirect(state.uri) ?? '')
        : state.uri;
    final companyBooking = bookingTarget != null &&
        !bookingTarget.hasScheme && !bookingTarget.hasAuthority &&
        bookingTarget.path == RoutePath.booking &&
        bookingTarget.queryParameters['vy'] == 'bolag';
    if (companyBooking && !session.isEntryStateLoading &&
        !session.hasEntryState && !isAuthEntryRoute) {
      return _redirectWithTrace(
        state, session: session,
        target: state.namedLocation(AppRoute.login,
            queryParameters: authRedirectParameters(bookingTarget.toString())),
        decisionReasonClass: RouteDecisionReasonClass.missingEntryStateLogin,
        decisionPath: const ['company_calendar_requires_login'],
      );
    }
    if (session.hasEntryState && bookingTarget?.path == RoutePath.booking &&
        (!session.canEnterApp || bookingTarget!.queryParameters.containsKey('order') ||
          bookingTarget.queryParameters['vy'] == 'bolag')) {
      return _redirectWithTrace(state, session: session, target: bookingTarget.toString(),
          decisionReasonClass: RouteDecisionReasonClass.publicRouteAllowed,
          decisionPath: const ['authenticated_company_session_calendar']);
    }

    final giftTarget = isBootRoute || (isAuthEntryRoute && session.hasEntryState)
        ? giftCardLocation(readAuthRedirect(state.uri))
        : giftCardLocation(state.uri.toString());
    if (giftTarget != null) {
      return _redirectWithTrace(
        state,
        session: session,
        target: giftTarget,
        decisionReasonClass: RouteDecisionReasonClass.publicRouteAllowed,
        decisionPath: const ['gift_card_surface_allowed'],
      );
    }

    final requestedMenu = MainMenuDestination.fromAppUri(state.uri);
    final carriedUri = readAuthRedirect(state.uri);
    final carried = carriedUri == null ? null : Uri.tryParse(carriedUri);
    final carriedMenu = carried == null
        ? null
        : MainMenuDestination.fromAppUri(carried);
    final entryReturn = AccountEntryReturn.fromUri(carried);
    final menu = isBootRoute ? carriedMenu : requestedMenu;
    if (menu == MainMenuDestination.offers &&
        releasePolicy.hideSpecialOfferAcquisitionSurfaces) {
      return _redirectWithTrace(
        state,
        session: session,
        target: RoutePath.journey,
        decisionReasonClass: RouteDecisionReasonClass.restrictedRouteBlocked,
        decisionPath: const ['hidden_menu_offer', 'journey_selected'],
      );
    }
    final publicCourse = publicCourseOverview(
      isBootRoute ? carried : state.uri,
    );
    final publicMenu = menu != null && !menu.requiresAppAccess &&
        menu != MainMenuDestination.booking;
    if (menu == MainMenuDestination.quality ||
        (!session.hasEntryState && (publicCourse != null || publicMenu))) {
      return _redirectWithTrace(
        state,
        session: session,
        target: isBootRoute
            ? (publicCourse ?? menu!.location)
            : state.uri.toString(),
        decisionReasonClass: RouteDecisionReasonClass.publicRouteAllowed,
        decisionPath: [
          publicCourse == null
              ? 'public_menu_destination'
              : 'public_course_overview',
        ],
      );
    }
    if (session.canEnterApp &&
        (isAuthEntryRoute || _isPreEntryRoute(state)) &&
        entryReturn != null) {
      return _redirectWithTrace(
        state,
        session: session,
        target: entryReturn.location,
        decisionReasonClass: RouteDecisionReasonClass.allowedAuthenticatedRoute,
        decisionPath: [
          carriedMenu?.requiresAppAccess == true
              ? 'authenticated_menu_selection_resumed'
              : 'authenticated_course_selection_resumed',
        ],
      );
    }

    if (session.isEntryStateLoading) {
      final verificationTarget = isBootRoute
          ? readAuthRedirect(state.uri)
          : null;
      if (_isPublicCredentialVerifyLocation(verificationTarget)) {
        return _redirectWithTrace(
          state,
          session: session,
          target: verificationTarget!,
          decisionReasonClass: RouteDecisionReasonClass.publicRouteAllowed,
          decisionPath: const [
            'entry_state_loading',
            'public_credential_verification_selected',
          ],
        );
      }
      final legalRedirectTarget = isBootRoute
          ? _legalPublicRedirectTarget(state)
          : null;
      if (legalRedirectTarget != null) {
        return _redirectWithTrace(
          state,
          session: session,
          target: legalRedirectTarget,
          decisionReasonClass: RouteDecisionReasonClass.legalPublicAllowed,
          decisionPath: const <String>[
            'entry_state_loading',
            'legal_public_redirect_detected',
            'legal_public_route_selected',
          ],
          evaluatedConditions: const <String, bool>{
            'legal_public_redirect_target': true,
          },
        );
      }
      if (isBootRoute ||
          _isLegalPublicRoute(state) ||
          isInviteRoute ||
          (state.uri.path == RoutePath.invitations && session.hasEntryState) ||
          _isPublicAcquisitionOfferRoute(state) ||
          _isPublicTeacherProfileRoute(state) ||
          _isPublicCredentialVerifyRoute(state) ||
          isAuthEntryRoute ||
          isPasswordResetRoute) {
        return _allowWithTrace(
          state,
          session: session,
          decisionReasonClass: RouteDecisionReasonClass.bootHold,
          decisionPath: const <String>[
            'entry_state_loading',
            'current_route_allowed_during_boot_hold',
          ],
          evaluatedConditions: <String, bool>{
            'is_boot_route': isBootRoute,
            'is_legal_public_route': _isLegalPublicRoute(state),
            'is_invite_route': isInviteRoute,
            'is_public_acquisition_offer_route': _isPublicAcquisitionOfferRoute(
              state,
            ),
            'is_public_teacher_profile_route': _isPublicTeacherProfileRoute(
              state,
            ),
            'is_auth_entry_route': isAuthEntryRoute,
            'is_password_reset_route': isPasswordResetRoute,
          },
        );
      }
      final target = _bootRedirect(state);
      _logBootHoldResolution(
        inputRoutePath: state.uri.path,
        selectedRoutePath: _pathFromLocation(target),
        session: session,
      );
      return _redirectWithTrace(
        state,
        session: session,
        target: target,
        decisionReasonClass: RouteDecisionReasonClass.bootHold,
        decisionPath: const <String>[
          'entry_state_loading',
          'protected_route_requested',
          'boot_hold_selected',
        ],
        evaluatedConditions: const <String, bool>{
          'protected_route_requested_during_loading': true,
        },
      );
    }

    if (!session.hasEntryState) {
      if (_isReferencedCheckoutResult(state.uri.toString())) {
        return _redirectWithTrace(
          state,
          session: session,
          target: _loginRedirect(state),
          decisionReasonClass: RouteDecisionReasonClass.missingEntryStateLogin,
          decisionPath: const ['special_offer_result_requires_identity'],
        );
      }
      if ((meta.level == RouteAccessLevel.public ||
              _isPublicAcquisitionOfferRoute(state) ||
              _isPublicTeacherProfileRoute(state) ||
              _isPublicCredentialVerifyRoute(state)) &&
          !isBootRoute) {
        return _allowWithTrace(
          state,
          session: session,
          decisionReasonClass: RouteDecisionReasonClass.publicRouteAllowed,
          decisionPath: const <String>[
            'entry_state_missing',
            'public_route_detected',
            'current_route_allowed',
          ],
          evaluatedConditions: <String, bool>{
            'route_access_public': meta.level == RouteAccessLevel.public,
            'is_public_acquisition_offer_route': _isPublicAcquisitionOfferRoute(
              state,
            ),
            'is_public_teacher_profile_route': _isPublicTeacherProfileRoute(
              state,
            ),
          },
        );
      }
      if (isBootRoute) {
        final redirectTarget = readAuthRedirect(state.uri);
        if (_isInviteLocation(redirectTarget) ||
            _isPasswordResetLocation(redirectTarget) ||
            _isLegalPublicLocation(redirectTarget) ||
            _isPublicAcquisitionOfferLocation(redirectTarget) ||
            _isPublicTeacherProfileLocation(redirectTarget) ||
            _isPublicCredentialVerifyLocation(redirectTarget) ||
            _isLandingLocation(redirectTarget)) {
          return _redirectWithTrace(
            state,
            session: session,
            target: redirectTarget!,
            decisionReasonClass: RouteDecisionReasonClass.publicRouteAllowed,
            decisionPath: const <String>[
              'entry_state_missing',
              'boot_redirect_target_public',
              'redirect_target_selected',
            ],
            evaluatedConditions: const <String, bool>{
              'boot_redirect_target_allowed': true,
            },
          );
        }
        if (redirectTarget == null &&
            state.uri.queryParameters.containsKey('redirect')) {
          return _redirectWithTrace(
            state,
            session: session,
            target: RoutePath.landingRoot,
            decisionReasonClass: RouteDecisionReasonClass.publicRouteAllowed,
            decisionPath: const <String>[
              'entry_state_missing',
              'boot_redirect_target_refused',
              'landing_selected',
            ],
            evaluatedConditions: const <String, bool>{
              'boot_redirect_target_present': true,
              'boot_redirect_target_usable': false,
            },
          );
        }
        return _redirectWithTrace(
          state,
          session: session,
          target: state.namedLocation(
            AppRoute.login,
            queryParameters: {
              if (redirectTarget != null) 'redirect': redirectTarget,
            },
          ),
          decisionReasonClass: RouteDecisionReasonClass.missingEntryStateLogin,
          decisionPath: const <String>[
            'entry_state_missing',
            'protected_boot_redirect_target',
            'login_selected',
          ],
          evaluatedConditions: const <String, bool>{
            'boot_redirect_requires_auth': true,
          },
        );
      }
      return _redirectWithTrace(
        state,
        session: session,
        target: _loginRedirect(state),
        decisionReasonClass: RouteDecisionReasonClass.missingEntryStateLogin,
        decisionPath: const <String>[
          'entry_state_missing',
          'protected_route_requested',
          'login_selected',
        ],
        evaluatedConditions: const <String, bool>{
          'protected_route_without_entry_state': true,
        },
      );
    }

    if (isBootRoute || isAuthEntryRoute) {
      final returnTo = readAuthRedirect(state.uri);
      final invitation = Uri.tryParse(returnTo ?? '');
      if (invitation != null && isLiveInvitationUri(invitation)) {
        return _redirectWithTrace(state, session: session, target: returnTo!,
          decisionReasonClass: RouteDecisionReasonClass.specialRouteAllowed,
          decisionPath: const ['authenticated_live_invitation_resumed']);
      }
    }
    if (!session.canEnterApp &&
        session.entryState?.hasLiveLessonInvitation == true) {
      final returning = isBootRoute || isAuthEntryRoute;
      final target = returning ? readAuthRedirect(state.uri) : null;
      if (state.uri.path == RoutePath.home) {
        return _allowWithTrace(
          state,
          session: session,
          decisionReasonClass: RouteDecisionReasonClass.specialRouteAllowed,
          decisionPath: const ['registered_lesson_invitation_home'],
        );
      }
      if (returning &&
          (Uri.tryParse(target ?? '')?.path == RoutePath.home ||
              (target == null && !session.hasInvitationBeforeMembership))) {
        return _redirectWithTrace(
          state,
          session: session,
          target: RoutePath.home,
          decisionReasonClass: RouteDecisionReasonClass.specialRouteAllowed,
          decisionPath: const ['registered_lesson_invitation_home'],
        );
      }
    }
    if (state.uri.path == RoutePath.invitations || invitedClassroomFromUri(state.uri) != null) {
      return _allowWithTrace(
        state,
        session: session,
        decisionReasonClass: RouteDecisionReasonClass.specialRouteAllowed,
        decisionPath: const ['authenticated_invitation_list_allowed'],
      );
    }
    final specialOfferRedirect = isBootRoute || _isAuthEntryRoute(state)
        ? readAuthRedirect(state.uri)
        : null;
    if (_isValidSpecialOfferAcquisitionCheckoutLocation(specialOfferRedirect) ||
        _isReferencedCheckoutResult(specialOfferRedirect)) {
      return _redirectWithTrace(
        state,
        session: session,
        target: specialOfferRedirect!,
        decisionReasonClass: RouteDecisionReasonClass.specialRouteAllowed,
        decisionPath: const ['authenticated_special_offer_checkout_redirect'],
      );
    }
    if (_isValidSpecialOfferAcquisitionCheckoutRoute(state) ||
        _isReferencedCheckoutResult(state.uri.toString()) ||
        const {RoutePath.checkoutHostedCancel, RoutePath.checkoutCancel}.contains(state.uri.path)) {
      return _allowWithTrace(
        state,
        session: session,
        decisionReasonClass: RouteDecisionReasonClass.specialRouteAllowed,
        decisionPath: const [
          'authenticated_special_offer_checkout',
          'current_route_allowed',
        ],
      );
    }

    if (session.hasInvitationBeforeMembership &&
        !_isPublicAcquisitionOfferRoute(state) &&
        !RoutePath.hasInvitationMembershipChoice(state.uri) &&
        !isPasswordResetRoute &&
        !_isLegalPublicRoute(state) &&
        !(isBootRoute && _legalPublicRedirectTarget(state) != null)) {
      return _redirectWithTrace(
        state,
        session: session,
        target: RoutePath.invitations,
        decisionReasonClass: RouteDecisionReasonClass.specialRouteAllowed,
        decisionPath: const ['pending_invitation_before_membership_checkout'],
      );
    }

    if (session.canEnterApp) {
      if (isBootRoute) {
        final legalRedirectTarget = _legalPublicRedirectTarget(state);
        if (legalRedirectTarget != null) {
          return _redirectWithTrace(
            state,
            session: session,
            target: legalRedirectTarget,
            decisionReasonClass: RouteDecisionReasonClass.legalPublicAllowed,
            decisionPath: const <String>[
              'can_enter_app',
              'legal_public_redirect_detected',
              'legal_public_route_selected',
            ],
            evaluatedConditions: const <String, bool>{
              'legal_public_redirect_target': true,
            },
          );
        }
      }
      if (_isMembershipReactivationRoute(state, session)) {
        return _allowWithTrace(
          state,
          session: session,
          decisionReasonClass: RouteDecisionReasonClass.specialRouteAllowed,
          decisionPath: const <String>[
            'can_enter_app',
            'membership_reactivation_route_detected',
            'current_route_allowed',
          ],
          evaluatedConditions: const <String, bool>{
            'membership_reactivation_allowed': true,
          },
        );
      }
      if (isBootRoute) {
        final honoredTarget = _authedBootRedirectTarget(state, releasePolicy);
        if (honoredTarget != null) {
          _logProtectedEntryActResolution(
            inputRoutePath: state.uri.path,
            selectedRoutePath: _pathFromLocation(honoredTarget),
            session: session,
          );
          return _redirectWithTrace(
            state,
            session: session,
            target: honoredTarget,
            decisionReasonClass: _canEnterAppEntryActTarget,
            decisionPath: const <String>[
              'can_enter_app',
              'boot_route_detected',
              'boot_redirect_target_honored',
            ],
            evaluatedConditions: const <String, bool>{
              'boot_redirect_target_honored': true,
            },
          );
        }
      }
      if (session.entryState?.isFreeMembership == true &&
          state.uri.path == RoutePath.checkoutMembership) {
        return null;
      }
      if (isBootRoute || meta.redirectAuthed || _isPreEntryRoute(state)) {
        final target = _resolveDefaultAuthedTarget();
        _logProtectedHomeResolution(
          inputRoutePath: state.uri.path,
          selectedRoutePath: _pathFromLocation(target),
          session: session,
        );
        return _redirectWithTrace(
          state,
          session: session,
          target: target,
          decisionReasonClass: RouteDecisionReasonClass.canEnterAppHome,
          decisionPath: const <String>[
            'can_enter_app',
            'pre_entry_or_auth_entry_route_detected',
            'home_selected',
          ],
          evaluatedConditions: <String, bool>{
            'is_boot_route': isBootRoute,
            'redirect_authed': meta.redirectAuthed,
            'is_pre_entry_route': _isPreEntryRoute(state),
          },
        );
      }
      if (state.uri.path == RoutePath.home) {
        _logProtectedHomeResolution(
          inputRoutePath: state.uri.path,
          selectedRoutePath: RoutePath.home,
          session: session,
        );
        return _allowWithTrace(
          state,
          session: session,
          decisionReasonClass: RouteDecisionReasonClass.canEnterAppHome,
          decisionPath: const <String>[
            'can_enter_app',
            'home_route_requested',
            'home_allowed',
          ],
          evaluatedConditions: const <String, bool>{
            'home_route_requested': true,
          },
        );
      }
      return _allowWithTrace(
        state,
        session: session,
        decisionReasonClass: RouteDecisionReasonClass.allowedAuthenticatedRoute,
        decisionPath: const <String>[
          'can_enter_app',
          'authenticated_route_allowed',
        ],
        evaluatedConditions: const <String, bool>{
          'authenticated_route_allowed': true,
        },
      );
    }

    if (isBootRoute) {
      final legalRedirectTarget = _legalPublicRedirectTarget(state);
      if (legalRedirectTarget != null) {
        return _redirectWithTrace(
          state,
          session: session,
          target: legalRedirectTarget,
          decisionReasonClass: RouteDecisionReasonClass.legalPublicAllowed,
          decisionPath: const <String>[
            'cannot_enter_app',
            'legal_public_redirect_detected',
            'legal_public_route_selected',
          ],
          evaluatedConditions: const <String, bool>{
            'legal_public_redirect_target': true,
          },
        );
      }
    }
    if (_isLegalPublicRoute(state)) {
      return _allowWithTrace(
        state,
        session: session,
        decisionReasonClass: RouteDecisionReasonClass.legalPublicAllowed,
        decisionPath: const <String>[
          'cannot_enter_app',
          'legal_public_route_detected',
          'current_route_allowed',
        ],
        evaluatedConditions: const <String, bool>{
          'is_legal_public_route': true,
        },
      );
    }

    final referralCode = state.uri.queryParameters['referral_code'];
    final preEntryTarget = _resolvePreEntryTarget(
      session,
      referralCode: referralCode,
      releasePolicy: releasePolicy,
    );
    if (_isAllowedPreEntryRoute(
      state,
      session,
      referralCode: referralCode,
      releasePolicy: releasePolicy,
    )) {
      final preEntryDecision = _preEntryDecision(
        session,
        referralCode: referralCode,
        releasePolicy: releasePolicy,
      );
      return _allowWithTrace(
        state,
        session: session,
        decisionReasonClass: preEntryDecision.reasonClass,
        decisionPath: preEntryDecision.path,
        evaluatedConditions: preEntryDecision.conditions,
      );
    }

    final preEntryDecision = _preEntryDecision(
      session,
      referralCode: referralCode,
      releasePolicy: releasePolicy,
    );
    final requestedReturn =
        AccountEntryReturn.fromUri(state.uri) ?? entryReturn;
    final nextTarget =
        requestedReturn?.throughEntryStep(preEntryTarget) ?? preEntryTarget;
    return _redirectWithTrace(
      state,
      session: session,
      target: nextTarget,
      decisionReasonClass: preEntryDecision.reasonClass,
      decisionPath: preEntryDecision.path,
      evaluatedConditions: preEntryDecision.conditions,
    );
  }

  LearnerReleaseUiPolicy _releasePolicy() {
    try {
      return LearnerReleaseUiPolicy.fromConfig(ref.read(appConfigProvider));
    } catch (_) {
      return LearnerReleaseUiPolicy.inactive;
    }
  }

  String? _redirectWithTrace(
    GoRouterState state, {
    required RouteSessionSnapshot session,
    required String target,
    required String decisionReasonClass,
    required List<String> decisionPath,
    Map<String, bool> evaluatedConditions = const <String, bool>{},
  }) {
    _emitDecisionTrace(
      state,
      session: session,
      finalRoute: _pathFromLocation(target),
      decisionReasonClass: decisionReasonClass,
      decisionPath: decisionPath,
      evaluatedConditions: evaluatedConditions,
    );
    return _redirectIfChanged(state, target);
  }

  String? _allowWithTrace(
    GoRouterState state, {
    required RouteSessionSnapshot session,
    required String decisionReasonClass,
    required List<String> decisionPath,
    Map<String, bool> evaluatedConditions = const <String, bool>{},
  }) {
    _emitDecisionTrace(
      state,
      session: session,
      finalRoute: state.uri.path,
      decisionReasonClass: decisionReasonClass,
      decisionPath: decisionPath,
      evaluatedConditions: evaluatedConditions,
    );
    return null;
  }

  void _emitDecisionTrace(
    GoRouterState state, {
    required RouteSessionSnapshot session,
    required String finalRoute,
    required String decisionReasonClass,
    required List<String> decisionPath,
    required Map<String, bool> evaluatedConditions,
  }) {
    emitRouteDecisionTrace(
      buildRouteDecisionTrace(
        session: session,
        inputRoutePath: RoutePath.diagnosticLocation(state.uri.path)!,
        finalRoute: RoutePath.diagnosticLocation(finalRoute)!,
        decisionReasonClass: decisionReasonClass,
        decisionPath: decisionPath,
        flowId: _flowIdFromRouteState(state),
        evaluatedConditions: evaluatedConditions,
      ),
    );
  }

  String? _restrictedRouteTarget(
    GoRouterState state,
    LearnerReleaseUiPolicy releasePolicy,
  ) {
    return _restrictedPathTarget(state.uri.path, releasePolicy);
  }

  String? _authedBootRedirectTarget(
    GoRouterState state,
    LearnerReleaseUiPolicy releasePolicy,
  ) {
    final target = readAuthRedirect(state.uri);
    if (target == null) return null;
    final uri = Uri.tryParse(target);
    if (uri == null) return null;
    if (_isEntryLoopPath(uri.path)) return null;
    if (_restrictedPathTarget(uri.path, releasePolicy) != null) return null;
    return target;
  }

  String? _restrictedPathTarget(
    String path,
    LearnerReleaseUiPolicy releasePolicy,
  ) {
    if (releasePolicy.blocksRestrictedPath(path)) {
      return releasePolicy.redirectForRestrictedPath(path);
    }
    try {
      final config = ref.read(appConfigProvider);
      if (config.betaFlags.blocksPrivilegedPath(path)) {
        return RoutePath.home;
      }
    } catch (_) {
      return null;
    }
    return null;
  }

  void logInitialBootHoldResolution({
    required String inputRoutePath,
    required String selectedRoutePath,
    required RouteSessionSnapshot session,
  }) {
    _logBootHoldResolution(
      inputRoutePath: inputRoutePath,
      selectedRoutePath: selectedRoutePath,
      session: session,
    );
  }

  void logInitialProtectedHomeResolution({
    required String inputRoutePath,
    required String selectedRoutePath,
    required RouteSessionSnapshot session,
  }) {
    _logProtectedHomeResolution(
      inputRoutePath: inputRoutePath,
      selectedRoutePath: selectedRoutePath,
      session: session,
    );
  }

  void _logBootHoldResolution({
    required String inputRoutePath,
    required String selectedRoutePath,
    required RouteSessionSnapshot session,
  }) {
    if (_loggedBootHoldResolution) {
      return;
    }
    _loggedBootHoldResolution = true;
    _emitRouterResolutionPair(
      startEventName: 'boot.router.boot_hold_resolution_start',
      completeEventName: 'boot.router.boot_hold_resolution_complete',
      resolutionKind: 'boot_hold',
      routeDecision: 'boot_hold',
      inputRoutePath: inputRoutePath,
      selectedRoutePath: selectedRoutePath,
      session: session,
    );
  }

  void _logProtectedHomeResolution({
    required String inputRoutePath,
    required String selectedRoutePath,
    required RouteSessionSnapshot session,
  }) {
    if (_loggedProtectedHomeResolution) {
      return;
    }
    _loggedProtectedHomeResolution = true;
    _emitRouterResolutionPair(
      startEventName: 'boot.router.protected_home_resolution_start',
      completeEventName: 'boot.router.protected_home_resolution_complete',
      resolutionKind: 'protected_home',
      routeDecision: 'home',
      inputRoutePath: inputRoutePath,
      selectedRoutePath: selectedRoutePath,
      session: session,
    );
  }

  void _logProtectedEntryActResolution({
    required String inputRoutePath,
    required String selectedRoutePath,
    required RouteSessionSnapshot session,
  }) {
    if (_loggedProtectedEntryActResolution) {
      return;
    }
    _loggedProtectedEntryActResolution = true;
    _emitRouterResolutionPair(
      startEventName: 'boot.router.protected_entry_act_resolution_start',
      completeEventName: 'boot.router.protected_entry_act_resolution_complete',
      resolutionKind: 'protected_entry_act',
      routeDecision: 'entry_act_target',
      inputRoutePath: inputRoutePath,
      selectedRoutePath: selectedRoutePath,
      session: session,
    );
  }

  @override
  void dispose() {
    _sessionSub.close();
    super.dispose();
  }
}

const RouteAccessMeta _defaultPrivateMeta = RouteAccessMeta(
  level: RouteAccessLevel.authenticated,
);

RouteAccessMeta _resolveRouteMeta(GoRouterState state) {
  final routeName = state.name;
  if (routeName != null) {
    final meta = _routeAccessMeta[routeName];
    if (meta != null) return meta;
  }
  final pathMeta = _staticPathAccessMeta[state.uri.path];
  return pathMeta ?? _defaultPrivateMeta;
}

String _normalizedLocation(Uri uri) {
  return Uri(path: uri.path, query: uri.hasQuery ? uri.query : null).toString();
}

String? _redirectIfChanged(GoRouterState state, String target) {
  final targetUri = Uri.tryParse(target);
  if (targetUri == null) return target;
  if (_normalizedLocation(state.uri) == _normalizedLocation(targetUri)) {
    return null;
  }
  return target;
}

void _emitRouterResolutionPair({
  required String startEventName,
  required String completeEventName,
  required String resolutionKind,
  required String routeDecision,
  required String inputRoutePath,
  required String selectedRoutePath,
  required RouteSessionSnapshot session,
}) {
  final startedAt = Stopwatch()..start();
  BootLog.event(
    startEventName,
    _routerResolutionPayload(
      resolutionKind: resolutionKind,
      routeDecision: routeDecision,
      inputRoutePath: inputRoutePath,
      selectedRoutePath: selectedRoutePath,
      session: session,
      elapsedMs: 0,
    ),
    phase: BootPhase.routeResolution,
    owner: 'app_router',
    outcome: 'start',
  );
  BootLog.event(
    completeEventName,
    _routerResolutionPayload(
      resolutionKind: resolutionKind,
      routeDecision: routeDecision,
      inputRoutePath: inputRoutePath,
      selectedRoutePath: selectedRoutePath,
      session: session,
      elapsedMs: startedAt.elapsedMicroseconds / 1000.0,
    ),
    phase: BootPhase.routeResolution,
    owner: 'app_router',
    outcome: 'complete',
  );
}

Map<String, Object?> _routerResolutionPayload({
  required String resolutionKind,
  required String routeDecision,
  required String inputRoutePath,
  required String selectedRoutePath,
  required RouteSessionSnapshot session,
  required num elapsedMs,
}) {
  return <String, Object?>{
    'resolution_kind': resolutionKind,
    'entry_state_status': _entryStateStatus(session),
    'has_entry_state': session.hasEntryState,
    'can_enter_app': session.canEnterApp,
    'input_route_path': RoutePath.diagnosticLocation(inputRoutePath),
    'selected_route_path': RoutePath.diagnosticLocation(selectedRoutePath),
    'route_class': _routeClassForPath(selectedRoutePath),
    'route_decision': routeDecision,
    'elapsed_ms': elapsedMs,
  };
}

String _entryStateStatus(RouteSessionSnapshot session) {
  if (session.isEntryStateLoading) {
    return 'loading';
  }
  if (!session.hasEntryState) {
    return 'missing';
  }
  if (session.canEnterApp) {
    return 'can_enter_app';
  }
  return 'cannot_enter_app';
}

String _pathFromLocation(String location) {
  return Uri.tryParse(location)?.path ?? location;
}

String? _flowIdFromRouteState(GoRouterState state) {
  final raw =
      state.uri.queryParameters['flow_id'] ??
      state.uri.queryParameters['flowId'];
  final normalized = raw?.trim();
  if (normalized == null || normalized.isEmpty) return null;
  if (normalized.length > 128) return null;
  return RegExp(r'^[A-Za-z0-9_.-]+$').hasMatch(normalized) ? normalized : null;
}

String _routeClassForPath(String path) {
  final meta = _staticPathAccessMeta[path] ?? _defaultPrivateMeta;
  return meta.level.name;
}

bool _isInviteLocation(String? location) {
  if (location == null) return false;
  final uri = Uri.tryParse(location);
  return uri != null && _isInvitePath(uri.path);
}

bool _isInvitePath(String path) {
  final segments = Uri(path: path).pathSegments;
  return segments.length == 2 &&
      segments.first == 'invite' &&
      segments.last.isNotEmpty;
}

bool _isPublicAcquisitionOfferLocation(String? location) {
  if (location == null) return false;
  final uri = Uri.tryParse(location);
  return uri != null && _isPublicAcquisitionOfferPath(uri.path);
}

bool _isLandingLocation(String? location) {
  if (location == null) return false;
  final uri = Uri.tryParse(location);
  if (uri == null) return false;
  return uri.path == RoutePath.landingRoot || uri.path == RoutePath.landing;
}

const Set<String> _legalPublicRoutePaths = {
  RoutePath.privacy,
  RoutePath.terms,
  RoutePath.dataDeletion,
};

String? _legalPublicRedirectTarget(GoRouterState state) {
  final redirectTarget = safeInternalRedirect(
    state.uri.queryParameters['redirect'],
  );
  return _isLegalPublicLocation(redirectTarget) ? redirectTarget : null;
}

bool _isLegalPublicRoute(GoRouterState state) {
  return _isLegalPublicPath(state.uri.path);
}

bool _isLegalPublicLocation(String? location) {
  if (location == null || location.isEmpty) return false;
  final uri = Uri.tryParse(location);
  return uri != null && _isLegalPublicPath(uri.path);
}

bool _isLegalPublicPath(String path) {
  if (!_legalPublicRoutePaths.contains(path)) return false;
  return _staticPathAccessMeta[path]?.level == RouteAccessLevel.public;
}

bool isPublicOfferLocationForSessionExpiry(Uri location) {
  if (_isPublicAcquisitionOfferPath(location.path)) return true;
  return location.path == RoutePath.boot &&
      _isPublicAcquisitionOfferLocation(location.queryParameters['redirect']);
}

bool _isPublicAcquisitionOfferPath(String path) {
  final segments = Uri(path: path).pathSegments;
  return segments.length == 2 &&
      segments.first == 'offers' &&
      segments.last.trim().isNotEmpty;
}

bool _isPublicTeacherProfilePath(String path) {
  final segments = Uri(path: path).pathSegments;
  return segments.length == 3 &&
      segments[0] == 'teacher' &&
      segments[1] == 'profile' &&
      segments[2].trim().isNotEmpty;
}

bool _isPublicTeacherProfileLocation(String? location) {
  if (location == null || location.isEmpty) return false;
  final uri = Uri.tryParse(location);
  return uri != null && _isPublicTeacherProfilePath(uri.path);
}

bool _isPublicCredentialVerifyPath(String path) {
  final segments = Uri(path: path).pathSegments;
  return segments.length == 2 &&
      segments.first == 'diplom' &&
      segments.last.trim().isNotEmpty;
}

bool _isPublicCredentialVerifyRoute(GoRouterState state) =>
    _isPublicCredentialVerifyPath(state.uri.path);

bool _isPublicCredentialVerifyLocation(String? location) {
  if (location == null || location.isEmpty) return false;
  final uri = Uri.tryParse(location);
  return uri != null && _isPublicCredentialVerifyPath(uri.path);
}

String? resolveInitialCredentialVerifyLocation({
  required bool isWeb,
  required String platformRouteName,
  required Uri baseUri,
}) {
  String? accepted(Uri? uri) {
    if (uri == null || !_isPublicCredentialVerifyPath(uri.path)) return null;
    return Uri(
      path: uri.path,
      query: uri.hasQuery ? uri.query : null,
    ).toString();
  }

  final platform = accepted(Uri.tryParse(platformRouteName));
  if (platform != null) return platform;
  if (!isWeb) return null;
  if (baseUri.fragment.startsWith('/')) {
    return accepted(Uri.tryParse(baseUri.fragment));
  }
  return accepted(baseUri);
}

String? _initialCredentialVerifyLocation() =>
    resolveInitialCredentialVerifyLocation(
      isWeb: kIsWeb,
      platformRouteName:
          WidgetsBinding.instance.platformDispatcher.defaultRouteName,
      baseUri: Uri.base,
    );

bool _isIssuedLinkUri(Uri uri) {
  if (isLiveInvitationUri(uri)) return true;
  bool filled(String segment) => segment.trim().isNotEmpty;
  final segments = uri.pathSegments;
  if (segments.length == 3 &&
      segments[0] == 'practice' &&
      segments[1] == 'invite') {
    return filled(segments[2]);
  }
  if (segments.length == 4 &&
      segments[0] == 'pro' &&
      segments[1] == 'account-step') {
    return filled(segments[2]) && filled(segments[3]);
  }
  if (uri.path == RoutePath.settings) {
    return const {
      'return',
      'refresh',
    }.contains(uri.queryParameters['connectOutcome']);
  }
  if (uri.path == RoutePath.booking) {
    if (uri.queryParameters['vy'] == 'bolag' || uri.queryParameters.containsKey('order')) return true;
    return const {
      'return',
      'cancel',
    }.contains(uri.queryParameters['checkout']);
  }
  return false;
}

String? resolveInitialIssuedLinkLocation({
  required bool isWeb,
  required String platformRouteName,
  required Uri baseUri,
}) {
  String? accepted(Uri? uri) {
    if (uri == null || !_isIssuedLinkUri(uri)) return null;
    return Uri(
      path: uri.path,
      query: uri.hasQuery ? uri.query : null,
    ).toString();
  }

  final platformUri = Uri.tryParse(platformRouteName);
  if (!isWeb && platformUri != null) {
    final nativeTarget = nativeLessonInvitationLocation(platformUri);
    if (nativeTarget != null) return nativeTarget;
  }
  final platform = accepted(platformUri);
  if (platform != null) return platform;
  if (!isWeb) return null;
  if (baseUri.fragment.startsWith('/')) {
    return accepted(Uri.tryParse(baseUri.fragment));
  }
  return accepted(baseUri);
}

String? _initialPublicAcquisitionOfferLocation() {
  final platformLocation = _publicAcquisitionOfferLocationFromUri(
    Uri.tryParse(WidgetsBinding.instance.platformDispatcher.defaultRouteName),
  );
  if (platformLocation != null) {
    return platformLocation;
  }
  if (!kIsWeb) {
    return null;
  }
  return normalizePublicAcquisitionOfferPathUrl();
}

String? _initialCourseOrMenuLocation() {
  String? fromUri(Uri? uri) {
    if (uri == null) return null;
    if (publicCourseOverview(uri) != null) return uri.toString();
    return MainMenuDestination.fromAppUri(uri)?.location;
  }

  final platform = Uri.tryParse(
    WidgetsBinding.instance.platformDispatcher.defaultRouteName,
  );
  final location = fromUri(platform);
  if (location != null || !kIsWeb) return location;
  final base = Uri.base;
  final path = base.fragment.startsWith('/')
      ? Uri.tryParse(base.fragment)
      : Uri(path: base.path, query: base.hasQuery ? base.query : null);
  return fromUri(path);
}

String? _initialLegalPublicLocation() {
  final platformLocation = _legalPublicLocationFromUri(
    Uri.tryParse(WidgetsBinding.instance.platformDispatcher.defaultRouteName),
  );
  if (platformLocation != null) {
    return platformLocation;
  }
  if (!kIsWeb) {
    return null;
  }
  return _legalPublicLocationFromUri(Uri.base) ??
      _legalPublicLocationFromHash(Uri.base.fragment);
}

String? _legalPublicLocationFromUri(Uri? uri) {
  if (uri == null || !_isLegalPublicPath(uri.path)) {
    return null;
  }
  return Uri(path: uri.path, query: uri.hasQuery ? uri.query : null).toString();
}

String? _legalPublicLocationFromHash(String fragment) {
  if (!fragment.startsWith('/')) {
    return null;
  }
  return _legalPublicLocationFromUri(Uri.tryParse(fragment));
}

String? _publicAcquisitionOfferLocationFromUri(Uri? uri) {
  if (uri == null || !_isPublicAcquisitionOfferPath(uri.path)) {
    return null;
  }
  return Uri(path: uri.path, query: uri.hasQuery ? uri.query : null).toString();
}

String? _initialInviteLocation() {
  final platformLocation = _inviteLocationFromUri(
    Uri.tryParse(WidgetsBinding.instance.platformDispatcher.defaultRouteName),
  );
  if (platformLocation != null) {
    return platformLocation;
  }
  if (!kIsWeb) {
    return null;
  }
  return _inviteLocationFromUri(Uri.base);
}

String? _initialLegacyInvitationLocation() {
  final platformUri = Uri.tryParse(
    WidgetsBinding.instance.platformDispatcher.defaultRouteName,
  );
  if (platformUri != null) {
    final platformLocation = _legacyInvitationEntryTarget(platformUri);
    if (platformLocation != null) {
      replaceVisibleUrlWithHashRoute(platformLocation);
      return platformLocation;
    }
  }
  if (!kIsWeb) {
    return null;
  }
  final baseLocation = _legacyInvitationEntryTarget(Uri.base);
  if (baseLocation != null) {
    replaceVisibleUrlWithHashRoute(baseLocation);
  }
  return baseLocation;
}

String? _inviteLocationFromUri(Uri? uri) {
  if (uri == null || !_isInvitePath(uri.path)) {
    return null;
  }
  return Uri(
    path: uri.path,
    query: uri.hasQuery ? uri.query : null,
    fragment: uri.hasFragment ? uri.fragment : null,
  ).toString();
}

String? _initialLandingLocation() => resolveInitialLandingLocation(
  isWeb: kIsWeb,
  platformRouteName:
      WidgetsBinding.instance.platformDispatcher.defaultRouteName,
  baseUri: Uri.base,
);

String? _capturedCheckoutLocation;

void captureInitialCheckoutLocation() {
  _capturedCheckoutLocation = resolveInitialCheckoutLocation(
    isWeb: kIsWeb,
    platformRouteName:
        WidgetsBinding.instance.platformDispatcher.defaultRouteName,
    baseUri: Uri.base,
  );
}

@visibleForTesting
String? resolveInitialCheckoutLocation({
  required bool isWeb,
  required String platformRouteName,
  required Uri baseUri,
}) {
  const paths = {
    RoutePath.checkoutReturn,
    RoutePath.checkoutHostedCancel,
    RoutePath.checkoutSuccess,
    RoutePath.checkoutCancel,
  };
  final candidates = isWeb && baseUri.fragment.startsWith('/')
      ? [Uri.tryParse(baseUri.fragment)]
      : [if (isWeb) baseUri, Uri.tryParse(platformRouteName)];
  for (final uri in candidates) {
    if (uri != null && paths.contains(uri.path)) {
      return Uri(
        path: uri.path,
        query: uri.hasQuery ? uri.query : null,
      ).toString();
    }
  }
  return null;
}

@visibleForTesting
String? resolveInitialLandingLocation({
  required bool isWeb,
  required String platformRouteName,
  required Uri baseUri,
}) {
  if (!isWeb) {
    return null;
  }
  final fragment = baseUri.fragment;
  if (fragment.startsWith('/')) {
    return _landingLocationFromHash(fragment);
  }
  if (fragment.isNotEmpty) {
    return RoutePath.landingRoot;
  }
  if (platformRouteName.isEmpty) {
    return _landingLocationFromUri(baseUri);
  }
  return _landingLocationFromUri(Uri.tryParse(platformRouteName));
}

String? _landingLocationFromUri(Uri? uri) {
  if (uri == null) {
    return null;
  }
  final location = Uri(
    path: uri.path,
    query: uri.hasQuery ? uri.query : null,
  ).toString();
  return _isLandingLocation(location) ? location : null;
}

String? _landingLocationFromHash(String fragment) {
  if (!fragment.startsWith('/')) {
    return null;
  }
  return _landingLocationFromUri(Uri.tryParse(fragment));
}

String? _sanitizeInvitationCode(String? raw) {
  final normalized = raw?.trim();
  if (normalized == null || normalized.isEmpty) return null;
  return normalized;
}

String? _legacyInvitationEntryTarget(Uri uri) {
  if (uri.path != RoutePath.createProfile) return null;
  final invitationCode = _sanitizeInvitationCode(
    uri.queryParameters['invitation_code'],
  );
  if (invitationCode == null) return null;
  return RoutePath.inviteWithToken(invitationCode);
}

String _bootRedirect(GoRouterState state) {
  return state.namedLocation(
    AppRoute.boot,
    queryParameters: authRedirectParameters(state.uri.toString()),
  );
}

String _loginRedirect(GoRouterState state) {
  return state.namedLocation(
    AppRoute.login,
    queryParameters: authRedirectParameters(state.uri.toString()),
  );
}

String _resolveDefaultAuthedTarget() {
  return RoutePath.home;
}

const String _canEnterAppEntryActTarget = 'can_enter_app_entry_act_target';

bool _isEntryLoopPath(String path) {
  return path == RoutePath.boot ||
      path == RoutePath.login ||
      path == RoutePath.signup ||
      _redirectablePreEntryPaths.contains(path);
}

String _resolvePreEntryTarget(
  RouteSessionSnapshot session, {
  String? referralCode,
  LearnerReleaseUiPolicy releasePolicy = LearnerReleaseUiPolicy.inactive,
}) {
  final hasReferralContext = referralCode?.trim().isNotEmpty == true;
  if (session.needsTierElection) return RoutePath.tierElection;
  if (session.needsPayment) {
    if (releasePolicy.hideCheckout) {
      return RoutePath.login;
    }
    return RoutePath.checkoutMembership;
  }
  if (hasReferralContext && session.needsCreateProfile) {
    return Uri(
      path: RoutePath.createProfile,
      queryParameters: {'referral_code': referralCode!.trim()},
    ).toString();
  }
  if (session.needsWelcome) {
    return RoutePath.welcome;
  }
  if (session.needsCreateProfile) {
    return RoutePath.createProfile;
  }
  return RoutePath.login;
}

class _PreEntryDecision {
  const _PreEntryDecision({
    required this.reasonClass,
    required this.path,
    required this.conditions,
  });

  final String reasonClass;
  final List<String> path;
  final Map<String, bool> conditions;
}

_PreEntryDecision _preEntryDecision(
  RouteSessionSnapshot session, {
  String? referralCode,
  LearnerReleaseUiPolicy releasePolicy = LearnerReleaseUiPolicy.inactive,
}) {
  final hasReferralContext = referralCode?.trim().isNotEmpty == true;
  if (session.needsTierElection) {
    return const _PreEntryDecision(
      reasonClass: RouteDecisionReasonClass.needsTierElection,
      path: [
        'cannot_enter_app',
        'needs_tier_election',
        'tier_election_selected',
      ],
      conditions: {'needs_tier_election': true},
    );
  }
  if (session.needsPayment) {
    if (releasePolicy.hideCheckout) {
      return const _PreEntryDecision(
        reasonClass: RouteDecisionReasonClass.checkoutHiddenBlocked,
        path: <String>[
          'cannot_enter_app',
          'needs_payment',
          'checkout_hidden_by_release_policy',
          'login_selected',
        ],
        conditions: <String, bool>{'checkout_hidden': true},
      );
    }
    return const _PreEntryDecision(
      reasonClass: RouteDecisionReasonClass.needsPaymentCheckout,
      path: <String>[
        'cannot_enter_app',
        'needs_payment',
        'membership_checkout_selected',
      ],
      conditions: <String, bool>{'membership_required': true},
    );
  }
  if (hasReferralContext && session.needsCreateProfile) {
    return const _PreEntryDecision(
      reasonClass: RouteDecisionReasonClass.needsCreateProfile,
      path: <String>[
        'cannot_enter_app',
        'referral_context_present',
        'needs_create_profile',
        'create_profile_selected',
      ],
      conditions: <String, bool>{'referral_context_present': true},
    );
  }
  if (session.needsWelcome) {
    return const _PreEntryDecision(
      reasonClass: RouteDecisionReasonClass.needsWelcome,
      path: <String>['cannot_enter_app', 'needs_welcome', 'welcome_selected'],
      conditions: <String, bool>{'welcome_pending': true},
    );
  }
  if (session.needsCreateProfile) {
    return const _PreEntryDecision(
      reasonClass: RouteDecisionReasonClass.needsCreateProfile,
      path: <String>[
        'cannot_enter_app',
        'needs_create_profile',
        'create_profile_selected',
      ],
      conditions: <String, bool>{'create_profile_required': true},
    );
  }
  return const _PreEntryDecision(
    reasonClass: RouteDecisionReasonClass.unknownBlocked,
    path: <String>[
      'cannot_enter_app',
      'no_pre_entry_condition_matched',
      'login_selected',
    ],
    conditions: <String, bool>{'blocked_without_entry_route': true},
  );
}

bool _isPreEntryRoute(GoRouterState state) {
  return _redirectablePreEntryPaths.contains(state.matchedLocation);
}

bool _isInviteRoute(GoRouterState state) {
  return state.matchedLocation == RoutePath.invite ||
      _isInvitePath(state.uri.path);
}

bool _isPasswordResetRoute(GoRouterState state) {
  return state.matchedLocation == RoutePath.resetPassword ||
      _isPasswordResetLocation(state.uri.toString());
}

bool _isPasswordResetLocation(String? location) {
  if (location == null || location.isEmpty) return false;
  final uri = Uri.tryParse(location);
  return uri != null && uri.path == RoutePath.resetPassword;
}

bool _isAuthEntryRoute(GoRouterState state) {
  return state.matchedLocation == RoutePath.login ||
      state.matchedLocation == RoutePath.signup;
}

bool _isPublicAcquisitionOfferRoute(GoRouterState state) {
  if (state.matchedLocation == RoutePath.specialOffer) {
    return true;
  }
  return _isPublicAcquisitionOfferPath(state.uri.path);
}

bool _isPublicTeacherProfileRoute(GoRouterState state) {
  if (state.matchedLocation == RoutePath.teacherProfile) {
    return true;
  }
  return _isPublicTeacherProfilePath(state.uri.path);
}

bool _isValidSpecialOfferAcquisitionCheckoutRoute(GoRouterState state) {
  if (state.matchedLocation != RoutePath.checkoutSpecialOfferAcquisition) {
    return false;
  }
  return _isValidSpecialOfferAcquisitionCheckoutLocation(state.uri.toString());
}

bool _isValidSpecialOfferAcquisitionCheckoutLocation(String? location) {
  if (location == null) return false;
  final uri = Uri.tryParse(location);
  if (uri == null || uri.path != RoutePath.checkoutSpecialOfferAcquisition) {
    return false;
  }
  final query = uri.queryParameters;
  return _hasNonBlankValue(query['special_offer_id']) &&
      _hasNonBlankValue(query['acquisition_intent_id']) &&
      _hasNonBlankValue(query['acquisition_intent_token']);
}

bool _hasNonBlankValue(String? value) {
  return value != null && value.trim().isNotEmpty;
}

bool _isReferencedCheckoutResult(String? location) {
  if (location == null) return false;
  final uri = Uri.tryParse(location);
  if (uri == null ||
      !{
        RoutePath.checkoutReturn,
        RoutePath.checkoutHostedCancel,
        RoutePath.checkoutSuccess,
        RoutePath.checkoutCancel,
      }.contains(uri.path)) {
    return false;
  }
  return const {'special_offer_order_id', 'purchase_order_id', 'session_id', 'order_id'}
      .any((key) => _hasNonBlankValue(uri.queryParameters[key]));
}

bool _isMembershipReactivationRoute(
  GoRouterState state,
  RouteSessionSnapshot session,
) {
  return state.matchedLocation == RoutePath.checkoutMembership &&
      state.uri.queryParameters['flow'] == 'reactivation' &&
      session.entryState?.membership?.canReactivate == true;
}

bool _isAllowedPreEntryRoute(
  GoRouterState state,
  RouteSessionSnapshot session, {
  String? referralCode,
  LearnerReleaseUiPolicy releasePolicy = LearnerReleaseUiPolicy.inactive,
}) {
  final location = state.matchedLocation;
  final hasReferralContext = referralCode?.trim().isNotEmpty == true;
  if (_isInviteRoute(state)) {
    return true;
  }
  if (_isPasswordResetRoute(state)) {
    return true;
  }
  if (_isPublicAcquisitionOfferRoute(state)) {
    return true;
  }
  if (_isPublicTeacherProfileRoute(state) ||
      _isPublicCredentialVerifyRoute(state)) {
    return true;
  }
  if (hasReferralContext &&
      session.needsCreateProfile &&
      location == RoutePath.createProfile) {
    return true;
  }
  if (session.needsTierElection) return location == RoutePath.tierElection;
  if (session.needsPayment) {
    if (releasePolicy.hideCheckout) {
      return location == RoutePath.login || location == RoutePath.signup;
    }
    return _paymentPreEntryPaths.contains(location);
  }
  if (session.needsWelcome) {
    return _welcomePreEntryPaths.contains(location);
  }
  if (session.needsCreateProfile) {
    return _createProfilePreEntryPaths.contains(location);
  }
  return location == RoutePath.login || location == RoutePath.signup;
}

const Set<String> _createProfilePreEntryPaths = {RoutePath.createProfile};

const Set<String> _welcomePreEntryPaths = {
  RoutePath.welcome,
  RoutePath.courseIntro,
};

const Set<String> _paymentPreEntryPaths = {
  RoutePath.checkoutMembership,
  RoutePath.checkoutSpecialOfferAcquisition,
  RoutePath.checkout,
  RoutePath.checkoutReturn,
  RoutePath.checkoutHostedCancel,
  RoutePath.checkoutSuccess,
  RoutePath.checkoutCancel,
  RoutePath.profileSubscription,
};

const Set<String> _redirectablePreEntryPaths = {
  RoutePath.tierElection,
  ..._createProfilePreEntryPaths,
  ..._welcomePreEntryPaths,
  RoutePath.checkoutMembership,
  RoutePath.checkoutSpecialOfferAcquisition,
  RoutePath.checkout,
  RoutePath.checkoutReturn,
  RoutePath.checkoutHostedCancel,
  RoutePath.checkoutSuccess,
  RoutePath.checkoutCancel,
};

final Map<String, RouteAccessMeta> _routeAccessMeta = {
  for (final entry in routeManifest)
    entry.name: RouteAccessMeta(
      level: entry.access,
      redirectAuthed: entry.redirectAuthed,
    ),
};

final Map<String, RouteAccessMeta> _staticPathAccessMeta = {
  for (final entry in routeManifest.where((entry) => !entry.hasDynamicSegment))
    entry.path: RouteAccessMeta(
      level: entry.access,
      redirectAuthed: entry.redirectAuthed,
    ),
};

Widget _sessionKeyedRoute({
  required String surface,
  String? suffix,
  required Widget Function(Key key) builder,
}) {
  return Consumer(
    builder: (context, ref, _) {
      final sessionKey = ref.watch(
        authSessionScopeProvider.select(
          (scope) => scope.cacheKey ?? 'anonymous',
        ),
      );
      final normalizedSuffix = suffix?.trim();
      final keyParts = <String>[
        surface,
        sessionKey,
        if (normalizedSuffix != null && normalizedSuffix.isNotEmpty)
          normalizedSuffix,
      ];
      return builder(ValueKey<String>(keyParts.join(':')));
    },
  );
}

final appRouterNotifierProvider = Provider<AppRouterNotifier>((ref) {
  final notifier = AppRouterNotifier(ref);
  ref.onDispose(notifier.dispose);
  return notifier;
});

GoRouterState _visibleStateForRedirect(
  GoRouter router,
  GoRouterState requested,
) {
  if (kIsWeb) return requested;
  final stack = router.routerDelegate.currentConfiguration;
  if (stack.isEmpty ||
      stack.uri != requested.uri ||
      stack.last is! ImperativeRouteMatch) {
    return requested;
  }
  final request = router.routeInformationProvider.value.state;
  if (request == null ||
      (request is RouteInformationState &&
          request.type != NavigatingType.restore)) {
    return requested;
  }
  final visible = router.state;
  if (visible.matchedLocation != RoutePath.login) return requested;
  final target = readAuthRedirect(visible.uri);
  final entryReturn = AccountEntryReturn.fromUri(
    target == null ? null : Uri.tryParse(target),
  );
  return entryReturn != null ? visible : requested;
}

final appRouterProvider = Provider<GoRouter>((ref) {
  final notifier = ref.watch(appRouterNotifierProvider);
  final initialSession = ref.read(routeSessionSnapshotProvider);
  BootLog.event(
    'boot.route_resolution_start',
    {
      'has_entry_state': initialSession.hasEntryState,
      'can_enter_app': initialSession.canEnterApp,
    },
    phase: BootPhase.routeResolution,
    owner: 'app_router',
    outcome: 'start',
  );
  final initialLocation =
      normalizeLegacyPasswordResetPathUrl() ??
      _capturedCheckoutLocation ??
      resolveInitialCheckoutLocation(
        isWeb: kIsWeb,
        platformRouteName:
            WidgetsBinding.instance.platformDispatcher.defaultRouteName,
        baseUri: Uri.base,
      ) ??
      _initialCredentialVerifyLocation() ??
      resolveInitialIssuedLinkLocation(
        isWeb: kIsWeb,
        platformRouteName:
            WidgetsBinding.instance.platformDispatcher.defaultRouteName,
        baseUri: Uri.base,
      ) ??
      initialGiftCardLocation(
        isWeb: kIsWeb,
        platformRouteName: WidgetsBinding.instance.platformDispatcher.defaultRouteName,
        baseUri: Uri.base,
      ) ??
      _initialCourseOrMenuLocation() ??
      _initialLegalPublicLocation() ??
      _initialPublicAcquisitionOfferLocation() ??
      _initialLegacyInvitationLocation() ??
      _initialInviteLocation() ??
      _initialLandingLocation() ??
      (initialSession.canEnterApp ? RoutePath.home : RoutePath.boot);
  final initialRoutePath = _pathFromLocation(initialLocation);
  BootLog.event(
    'boot.route_resolution_complete',
    {
      'initial_route_path': RoutePath.diagnosticLocation(initialRoutePath),
      'has_entry_state': initialSession.hasEntryState,
      'can_enter_app': initialSession.canEnterApp,
    },
    phase: BootPhase.routeResolution,
    owner: 'app_router',
    outcome: 'complete',
  );
  if (initialRoutePath == RoutePath.boot && !initialSession.canEnterApp) {
    notifier.logInitialBootHoldResolution(
      inputRoutePath: RoutePath.boot,
      selectedRoutePath: initialRoutePath,
      session: initialSession,
    );
  }
  if (initialRoutePath == RoutePath.home && initialSession.canEnterApp) {
    notifier.logInitialProtectedHomeResolution(
      inputRoutePath: RoutePath.home,
      selectedRoutePath: initialRoutePath,
      session: initialSession,
    );
  }
  late final GoRouter router;
  var canApplyAmbientRoutePolicy = false;
  var isDisposed = false;
  var loggedHomeRouteReached = false;
  void syncAmbientRoutePolicy() {
    final configuration = router.routerDelegate.currentConfiguration;
    final uri = configuration.isNotEmpty
        ? configuration.uri
        : router.routeInformationProvider.value.uri;
    final location = uri.toString();
    final invitation = invitedClassroomFromUri(uri);
    if (ref.read(classroomInvitationProvider) != invitation) {
      ref.read(classroomInvitationProvider.notifier).state = invitation;
    }
    if (!loggedHomeRouteReached && uri.path == RoutePath.home) {
      loggedHomeRouteReached = true;
      BootLog.event(
        'boot.router.reached_home',
        {'route_path': uri.path},
        phase: BootPhase.routeResolution,
        owner: 'app_router',
        outcome: 'home_reached',
      );
    }
    seedAmbientMediaRuntimeInitialRoutePolicy(location);
    ref
        .read(consentServiceProvider.notifier)
        .trackPageView(RoutePath.diagnosticLocation(uri.path)!);
    if (!canApplyAmbientRoutePolicy) {
      return;
    }
    ref
        .read(ambientMediaRuntimeControllerProvider.notifier)
        .applyRoutePath(location);
  }

  router = GoRouter(
    initialLocation: initialLocation,
    refreshListenable: notifier,
    redirect: (context, state) => notifier.handleRedirect(state, router: router),
    errorBuilder: (context, state) => const NotFoundPage(),
    routes: [
      GoRoute(
        path: RoutePath.boot,
        name: AppRoute.boot,
        builder: (context, state) => const AuthBootPage(),
      ),
      GoRoute(
        path: RoutePath.login,
        name: AppRoute.login,
        builder: (context, state) =>
            LoginPage(redirectPath: readAuthRedirect(state.uri)),
      ),
      GoRoute(
        path: RoutePath.signup,
        name: AppRoute.signup,
        builder: (context, state) => SignupPage(
          initialEmail: state.uri.queryParameters['email'],
          redirectPath: readAuthRedirect(state.uri),
        ),
      ),
      GoRoute(
        path: RoutePath.invite,
        name: AppRoute.invite,
        builder: (context, state) =>
            InviteEntryPage(token: state.pathParameters['token']!),
      ),
      GoRoute(
        path: RoutePath.invitations,
        name: AppRoute.invitations,
        builder: (context, state) {
          final id = state.uri.queryParameters['live_lesson'];
          return id == null ? const PendingInvitationsPage() : _sessionKeyedRoute(
            surface: 'invited-lesson', suffix: id, builder: (key) => InvitedLessonPage(key: key, id: id),
          );
        },
      ),
      GoRoute(
        path: RoutePath.verifyEmail,
        name: AppRoute.verifyEmail,
        builder: (context, state) =>
            VerifyEmailPage(token: state.uri.queryParameters['token']),
      ),
      GoRoute(
        path: RoutePath.forgotPassword,
        name: AppRoute.forgotPassword,
        builder: (context, state) => const ForgotPasswordPage(),
      ),
      GoRoute(
        path: RoutePath.resetPassword,
        name: AppRoute.resetPassword,
        builder: (context, state) =>
            NewPasswordPage(token: state.uri.queryParameters['token']),
      ),
      GoRoute(
        path: RoutePath.landingRoot,
        name: AppRoute.landingRoot,
        builder: (context, state) => const LandingPage(),
      ),
      GoRoute(
        path: RoutePath.landing,
        name: AppRoute.landing,
        builder: (context, state) => const LandingPage(),
      ),
      GoRoute(
        path: RoutePath.home,
        name: AppRoute.home,
        builder: (context, state) => _sessionKeyedRoute(
          surface: 'home-dashboard',
          builder: (key) => HomeWelcomeHost(
            key: key,
            child: HomeDashboardPage(
              key: key,
              initialSection: state.uri.queryParameters['section'],
            ),
          ),
        ),
      ),
      GoRoute(
        path: RoutePath.classroom,
        name: AppRoute.classroom,
        builder: (context, state) {
          final invitation = invitedClassroomFromUri(state.uri);
          final room = state.pathParameters['classroomId']!;
          return Consumer(builder: (context, ref, _) {
            final active = ref.watch(classroomInvitationProvider);
            if (active.lessonFor(room) != invitation?.lessonId) {
              return const Center(child: CircularProgressIndicator());
            }
            final session = ref.watch(authControllerProvider.select((s) => s.sessionGeneration));
            return ClassroomPage(key: ValueKey((room, invitation?.lessonId, session)),
              classroomId: room, invited: invitation != null);
          });
        },
      ),
      GoRoute(
        path: RoutePath.courseIntro,
        name: AppRoute.courseIntro,
        builder: (context, state) => const CourseIntroPage(),
      ),
      GoRoute(
        path: RoutePath.qualityAssurance,
        name: AppRoute.qualityAssurance,
        builder: (context, state) => const QualityAssurancePage(),
      ),
      GoRoute(
        path: RoutePath.courseCatalog,
        name: AppRoute.courseCatalog,
        builder: (context, state) => const CourseCatalogPage(),
      ),
      GoRoute(
        path: RoutePath.journey,
        name: AppRoute.journey,
        builder: (context, state) => CourseCatalogPage.publicJourney(
          initialSection: state.uri.queryParameters['section'],
        ),
      ),
      GoRoute(
        path: RoutePath.course,
        name: AppRoute.course,
        builder: (context, state) {
          final slug = state.pathParameters['slug']!;
          if (!isValidSlug(slug)) {
            debugPrint('[ROUTER_GUARD] Invalid slug: $slug');
            return const SizedBox.shrink();
          }
          return CoursePage(
            slug: slug,
            invitationCode: state.uri.queryParameters['invitation_code'],
          );
        },
      ),
      GoRoute(
        path: RoutePath.specialOffer,
        name: AppRoute.specialOffer,
        builder: (context, state) {
          final extra = state.extra;
          final routeArgs = extra is SpecialOfferRouteArgs ? extra : null;
          return SpecialOfferPackagePage(
            specialOfferId: state.pathParameters['id']!,
            authorityContext: routeArgs?.authorityContext,
            returnedOrderId:
                state.uri.queryParameters['checkout'] == 'canceled' &&
                    RegExp(
                      r'^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$',
                    ).hasMatch(
                      state.uri.queryParameters['special_offer_order_id'] ?? '',
                    )
                ? state.uri.queryParameters['special_offer_order_id']
                : null,
          );
        },
      ),
      GoRoute(
        path: RoutePath.lesson,
        name: AppRoute.lesson,
        builder: (context, state) =>
            LessonPage(lessonId: state.pathParameters['id']!),
      ),
      GoRoute(
        path: RoutePath.assessment,
        name: AppRoute.assessment,
        builder: (context, state) => AssessmentPage(
          assessmentId: state.pathParameters['id']!,
          courseId: state.uri.queryParameters['course'],
          courseFamilyId: state.uri.queryParameters['family'],
        ),
      ),
      GoRoute(
        path: RoutePath.assessmentAttempt,
        name: AppRoute.assessmentAttempt,
        builder: (context, state) =>
            AssessmentPage.attempt(attemptId: state.pathParameters['id']!),
      ),
      GoRoute(
        path: RoutePath.diplomaRequirements,
        name: AppRoute.diplomaRequirements,
        builder: (context, state) => DiplomaRequirementsPage(
          familyId: state.pathParameters['familyId']!,
          roundRef: state.uri.queryParameters['round'],
          versionRef: state.uri.queryParameters['version'],
        ),
      ),
      GoRoute(
        path: RoutePath.ownDiploma,
        name: AppRoute.ownDiploma,
        builder: (context, state) => DiplomaRequirementsPage(
          familyId: state.pathParameters['familyId']!,
          diplomaView: true,
          restartCredentialId: state.uri.queryParameters['revoked'],
        ),
      ),
      GoRoute(
        path: RoutePath.studentPractice,
        name: AppRoute.studentPractice,
        builder: (context, state) => StudentPracticePage(
          familyId: state.pathParameters['familyId']!,
          roundRef: state.pathParameters['roundRef']!,
        ),
      ),
      GoRoute(
        path: RoutePath.practiceInvitation,
        name: AppRoute.practiceInvitation,
        builder: (context, state) => PracticeRecipientPage.invitation(
          token: state.pathParameters['token']!,
          rebooksBookingRef: state.uri.queryParameters['rebooks'],
        ),
      ),
      GoRoute(
        path: RoutePath.practiceBookings,
        name: AppRoute.practiceBookings,
        builder: (context, state) => const PracticeRecipientPage.bookings(),
      ),
      GoRoute(
        path: RoutePath.practiceBooking,
        name: AppRoute.practiceBooking,
        builder: (context, state) => PracticeRecipientPage.booking(
          bookingRef: state.pathParameters['bookingRef']!,
        ),
      ),
      GoRoute(
        path: RoutePath.practiceResponse,
        name: AppRoute.practiceResponse,
        builder: (context, state) => PracticeRecipientPage.response(
          bookingRef: state.pathParameters['bookingRef']!,
        ),
      ),
      GoRoute(
        path: RoutePath.practiceReceipt,
        name: AppRoute.practiceReceipt,
        builder: (context, state) => PracticeRecipientPage.receipt(
          receiptRef: state.pathParameters['receiptRef']!,
        ),
      ),
      GoRoute(
        path: RoutePath.connectAccountReturn,
        name: AppRoute.connectAccountReturn,
        builder: (context, state) {
          final memberContext = connectReturnContext(
            state.pathParameters['context']!,
          );
          final contextRef = state.pathParameters['contextRef']!;
          final outcome = state.uri.queryParameters['outcome'];
          if (memberContext == null ||
              !RegExp(
                r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$',
              ).hasMatch(contextRef) ||
              !const {'return', 'refresh'}.contains(outcome)) {
            return const NotFoundPage();
          }
          return ConnectAccountReturnPage(
            memberContext: memberContext,
            contextRef: contextRef,
            outcome: outcome!,
          );
        },
      ),
      GoRoute(
        path: RoutePath.credentialVerify,
        name: AppRoute.credentialVerify,
        builder: (context, state) => CredentialVerifyPage(
          credentialNumber: state.pathParameters['number']!,
        ),
      ),
      GoRoute(
        path: RoutePath.courseIntroRedirect,
        name: AppRoute.courseIntroRedirect,
        builder: (context, state) => const CourseIntroSelectionPage(),
      ),
      GoRoute(
        path: RoutePath.messages,
        name: AppRoute.messages,
        builder: (context, state) {
          final extra = state.extra;
          if (extra is! MessagesRouteArgs) {
            return const NotFoundPage();
          }
          return MessagesPage(kind: extra.kind, id: extra.id);
        },
      ),
      GoRoute(
        path: RoutePath.directMessage,
        name: AppRoute.directMessage,
        builder: (context, state) => const ChatPage(),
      ),
      GoRoute(
        path: RoutePath.profile,
        name: AppRoute.profile,
        builder: (context, state) => const community_profile.ProfilePage(),
      ),
      GoRoute(
        path: RoutePath.createProfile,
        name: AppRoute.createProfile,
        builder: (context, state) => OnboardingProfilePage(
          referralCode: state.uri.queryParameters['referral_code'],
          invitationCode: state.uri.queryParameters['invitation_code'],
        ),
      ),
      GoRoute(
        path: RoutePath.welcome,
        name: AppRoute.welcome,
        builder: (context, state) => const WelcomePage(),
      ),
      GoRoute(
        path: RoutePath.profileSubscription,
        name: AppRoute.profileSubscription,
        builder: (context, state) => const MySubscriptionPage(),
      ),
      GoRoute(
        path: RoutePath.checkout,
        name: AppRoute.checkout,
        builder: (context, state) {
          if (ref.read(appConfigProvider).isIosOrientedRuntime) {
            return const NotFoundPage();
          }
          final url = state.extra;
          if (url is! String || url.isEmpty) {
            return const NotFoundPage();
          }
          return CheckoutWebViewPage(url: url);
        },
      ),
      GoRoute(
        path: RoutePath.checkoutMembership,
        name: AppRoute.checkoutMembership,
        builder: (context, state) => MembershipCheckoutScreen(
          acquisitionIntentId:
              state.uri.queryParameters['acquisition_intent_id'],
          acquisitionIntentToken:
              state.uri.queryParameters['acquisition_intent_token'],
        ),
      ),
      GoRoute(
        path: RoutePath.tierElection,
        name: AppRoute.tierElection,
        builder: (context, state) => const MembershipTierElectionPage(),
      ),
      GoRoute(
        path: RoutePath.checkoutSpecialOfferAcquisition,
        name: AppRoute.checkoutSpecialOfferAcquisition,
        builder: (context, state) {
          final query = state.uri.queryParameters;
          final authorityContext = SpecialOfferAuthorityContext.maybeFromTarget(
            query,
          );
          return SpecialOfferAcquisitionCheckoutPage(
            specialOfferId: query['special_offer_id'],
            acquisitionIntentId: query['acquisition_intent_id'],
            acquisitionIntentToken: query['acquisition_intent_token'],
            expectedQuoteId: query['expected_quote_id'],
            authorityContext: authorityContext,
            incompleteAuthorityContext:
                authorityContext == null &&
                SpecialOfferAuthorityContext.hasPartialAuthorityTarget(query),
          );
        },
      ),
      GoRoute(
        path: RoutePath.giftCards,
        name: AppRoute.giftCards,
        builder: (context, state) => ref.read(appConfigProvider).isIosOrientedRuntime
            ? const NotFoundPage() : const GiftCardsPage(),
      ),
      GoRoute(
        path: RoutePath.giftCardRedeem,
        name: AppRoute.giftCardRedeem,
        builder: (context, state) => ref.read(appConfigProvider).isIosOrientedRuntime
            ? const NotFoundPage() : const GiftRedeemPage(),
      ),
      GoRoute(
        path: RoutePath.giftPackages,
        name: AppRoute.giftPackages,
        builder: (context, state) => const DecemberGiftPackagesPage(),
      ),
      GoRoute(
        path: RoutePath.giftCardPurchase,
        name: AppRoute.giftCardPurchase,
        redirect: (context, state) {
          if (giftCardLocation(state.uri.toString()) == null || state.uri.queryParameters['request_id'] != null) return null;
          return giftPurchaseLocation((kind: GiftProductKind.parse(state.uri.queryParameters['kind'])!, productId: state.uri.queryParameters['product_id']!), trio: state.uri.queryParameters['quantity'] == '3');
        },
        builder: (context, state) {
          if (ref.read(appConfigProvider).isIosOrientedRuntime || giftCardLocation(state.uri.toString()) == null) return const NotFoundPage();
          return GiftPurchasePage(
            product: (kind: GiftProductKind.parse(state.uri.queryParameters['kind'])!, productId: state.uri.queryParameters['product_id']!),
            requestId: state.uri.queryParameters['request_id']!,
            trio: state.uri.queryParameters['quantity'] == '3',
          );
        },
      ),
      GoRoute(
        path: RoutePath.giftCardOrder,
        name: AppRoute.giftCardOrder,
        builder: (context, state) => ref.read(appConfigProvider).isIosOrientedRuntime || giftCardLocation(state.uri.toString()) == null
            ? const NotFoundPage() : GiftOrderPage(orderId: state.pathParameters['orderId']!),
      ),
      GoRoute(
        path: RoutePath.checkoutReturn,
        name: AppRoute.checkoutReturn,
        builder: (context, state) =>
            state.uri.queryParameters.containsKey('special_offer_order_id') &&
            hasConsistentReceiptReferences(state.uri)
            ? SpecialOfferResultPage(
                orderId: state.uri.queryParameters['special_offer_order_id']!,
              )
            : const CheckoutResultPage(success: true),
      ),
      GoRoute(
        path: RoutePath.checkoutHostedCancel,
        name: AppRoute.checkoutHostedCancel,
        builder: (context, state) =>
            state.uri.queryParameters.containsKey('special_offer_order_id') &&
            hasConsistentReceiptReferences(state.uri)
            ? SpecialOfferResultPage(
                orderId: state.uri.queryParameters['special_offer_order_id']!,
                cancelled: true,
              )
            : const CheckoutResultPage(success: false),
      ),
      GoRoute(
        path: RoutePath.checkoutSuccess,
        name: AppRoute.checkoutSuccess,
        builder: (context, state) =>
            state.uri.queryParameters.containsKey('special_offer_order_id') &&
            hasConsistentReceiptReferences(state.uri)
            ? SpecialOfferResultPage(
                orderId: state.uri.queryParameters['special_offer_order_id']!,
              )
            : const CheckoutResultPage(success: true),
      ),
      GoRoute(
        path: RoutePath.checkoutCancel,
        name: AppRoute.checkoutCancel,
        builder: (context, state) =>
            state.uri.queryParameters.containsKey('special_offer_order_id') &&
            hasConsistentReceiptReferences(state.uri)
            ? SpecialOfferResultPage(
                orderId: state.uri.queryParameters['special_offer_order_id']!,
                cancelled: true,
              )
            : const CheckoutResultPage(success: false),
      ),
      GoRoute(
        path: RoutePath.teacherProfile,
        name: AppRoute.teacherProfile,
        builder: (context, state) =>
            TeacherProfilePage(userId: state.pathParameters['id']!),
      ),
      GoRoute(
        path: RoutePath.tarot,
        name: AppRoute.tarot,
        builder: (context, state) => const TarotPage(),
      ),
      GoRoute(
        path: RoutePath.admin,
        name: AppRoute.admin,
        builder: (context, state) => const AdminPage(),
      ),
      GoRoute(
        path: RoutePath.adminAssessments,
        name: AppRoute.adminAssessments,
        builder: (context, state) => OperatorAssessmentsPage(
          assessmentId: state.uri.queryParameters['assessment_id'],
          version: int.tryParse(state.uri.queryParameters['version'] ?? ''),
        ),
      ),
      GoRoute(
        path: RoutePath.adminPro,
        name: AppRoute.adminPro,
        builder: (context, state) => ProOperatorPage(
          applicationRef: state.uri.queryParameters['application_ref'],
          subjectRef: state.uri.queryParameters['subject_ref'],
        ),
      ),
      GoRoute(
        path: RoutePath.proReview,
        name: AppRoute.proReview,
        builder: (context, state) => ProOperatorPage(
          applicationRef: state.uri.queryParameters['application_ref'],
          memberReviewer: true,
        ),
      ),
      GoRoute(
        path: RoutePath.adminConnect,
        name: AppRoute.adminConnect,
        builder: (context, state) => Consumer(
          builder: (context, ref, _) => ConnectOperatorPage(
            subjectRef: state.uri.queryParameters['subject_ref'],
            showAdminNavigation: ref.watch(authControllerProvider.select((auth) => auth.entryState?.isAdmin == true)),
          ),
        ),
      ),
      GoRoute(
        path: RoutePath.adminPracticeQuality,
        name: AppRoute.adminPracticeQuality,
        builder: (context, state) => const PracticeQualityPage(),
      ),
      GoRoute(
        path: RoutePath.adminOperators,
        name: AppRoute.adminOperators,
        builder: (context, state) => const AdminOperatorsPage(),
      ),
      GoRoute(
        path: RoutePath.adminUsers,
        name: AppRoute.adminUsers,
        builder: (context, state) => const AdminUsersPage(),
      ),
      GoRoute(
        path: RoutePath.adminMedia,
        name: AppRoute.adminMedia,
        builder: (context, state) => const MediaControlDashboard(),
      ),
      GoRoute(
        path: RoutePath.adminSettings,
        name: AppRoute.adminSettings,
        builder: (context, state) => const AdminSettingsPage(),
      ),
      GoRoute(
        path: RoutePath.staffPracticeReport,
        name: AppRoute.staffPracticeReport,
        builder: (context, state) => _sessionKeyedRoute(
          surface: 'practice-report-access',
          builder: (key) => StaffPracticeReportPage(
            key: key,
            target: state.extra is StaffPracticeReportTarget
                ? state.extra as StaffPracticeReportTarget
                : null,
          ),
        ),
      ),
      GoRoute(
        path: RoutePath.studio,
        name: AppRoute.studio,
        builder: (context, state) => _sessionKeyedRoute(
          surface: 'studio',
          builder: (key) => StudioPage(key: key),
        ),
      ),
      GoRoute(
        path: RoutePath.teacherClassroom,
        name: AppRoute.teacherClassroom,
        builder: (context, state) {
          final classroomId = state.pathParameters['classroomId'] ?? '';
          return _sessionKeyedRoute(
            surface: 'teacher-classroom',
            suffix: classroomId,
            builder: (key) =>
                TeacherClassroomPage(key: key, classroomId: classroomId),
          );
        },
      ),
      GoRoute(
        path: RoutePath.teacherHome,
        name: AppRoute.teacherHome,
        builder: (context, state) => _sessionKeyedRoute(
          surface: 'teacher-home',
          builder: (key) => TeacherDashboardPage(key: key),
        ),
      ),
      GoRoute(
        path: RoutePath.teacherCommunication,
        name: AppRoute.teacherCommunication,
        builder: (context, state) => _sessionKeyedRoute(
          surface: 'teacher-communication-central',
          builder: (key) => TeacherCommunicationCentralPage(key: key),
        ),
      ),
      GoRoute(
        path: RoutePath.teacherLearnerDetail,
        name: AppRoute.teacherLearnerDetail,
        builder: (context, state) {
          final keyData = TeacherLearnerDetailKey(
            learnerId: state.pathParameters['learnerId'] ?? '',
            courseId: state.pathParameters['courseId'] ?? '',
          );
          return _sessionKeyedRoute(
            surface: 'teacher-learner-detail',
            suffix: '${keyData.learnerId}:${keyData.courseId}',
            builder: (key) =>
                TeacherLearnerDetailPage(key: key, keyData: keyData),
          );
        },
      ),
      GoRoute(
        path: RoutePath.teacherEditor,
        name: AppRoute.teacherEditor,
        builder: (context, state) {
          final extra = state.extra;
          final courseId = extra is CourseEditorRouteArgs
              ? extra.courseId?.trim()
              : null;
          return _sessionKeyedRoute(
            surface: 'course-editor',
            suffix: courseId,
            builder: (key) => CourseEditorScreen(key: key, courseId: courseId),
          );
        },
      ),
      GoRoute(
        path: RoutePath.teacherEditorAssessments,
        name: AppRoute.teacherEditorAssessments,
        redirect: redirectLegacyAssessmentWindow,
      ),
      GoRoute(
        path: RoutePath.studioDiplomering,
        name: AppRoute.studioDiplomering,
        builder: (context, state) {
          final query = state.uri.queryParameters;
          return _sessionKeyedRoute(
            surface: 'studio-diplomering',
            suffix: state.uri.toString(),
            builder: (key) => StudioDiplomeringPage(
              key: key,
              familyId: query['utbildning'],
              courseTitle: switch (state.extra) {
                StudioAssessmentWindowRouteArgs(:final courseTitle) => courseTitle,
                _ => null,
              },
              courseId: query['kurs'],
              area: query['vy'],
              reviewId: query['assessment_id'],
            ),
          );
        },
      ),
      GoRoute(
        path: RoutePath.teacherIdentityStudio,
        name: AppRoute.teacherIdentityStudio,
        builder: (context, state) => _sessionKeyedRoute(
          surface: 'teacher-identity-editor',
          builder: (key) => TeacherIdentityEditorPage(key: key),
        ),
      ),
      GoRoute(
        path: RoutePath.studioProfile,
        name: AppRoute.studioProfile,
        builder: (context, state) => _sessionKeyedRoute(
          surface: 'studio-profile',
          builder: (key) => StudioProfilePage(key: key),
        ),
      ),
      GoRoute(
        path: RoutePath.subscribe,
        name: AppRoute.subscribe,
        redirect: (context, state) => RoutePath.checkoutMembership,
        builder: (context, state) => const SizedBox.shrink(),
      ),
      GoRoute(
        path: RoutePath.booking,
        name: AppRoute.booking,
        builder: (context, state) => BookingPage(
          key: ValueKey((state.uri.toString(), ref.read(routeSessionSnapshotProvider).canEnterApp)),
          companyOnly: !ref.read(routeSessionSnapshotProvider).canEnterApp ||
              state.uri.queryParameters['vy']=='bolag' || state.uri.queryParameters.containsKey('order'),
          orderId: state.uri.queryParameters['order'],
          checkoutOutcome: state.uri.queryParameters['checkout'],
        ),
      ),
      GoRoute(
        path: RoutePath.privacy,
        name: AppRoute.privacy,
        builder: (context, state) => const PrivacyPage(),
      ),
      GoRoute(
        path: RoutePath.terms,
        name: AppRoute.terms,
        builder: (context, state) => const TermsPage(),
      ),
      GoRoute(
        path: RoutePath.dataDeletion,
        name: AppRoute.dataDeletion,
        builder: (context, state) => const DataDeletionPage(),
      ),
      GoRoute(
        path: RoutePath.sellerVisibility,
        name: AppRoute.sellerVisibility,
        builder: (context, state) => const SellerVisibilityPage(),
      ),
      GoRoute(
        path: RoutePath.settings,
        name: AppRoute.settings,
        builder: (context, state) => const SettingsPage(),
      ),
      GoRoute(
        path: RoutePath.community,
        name: AppRoute.community,
        builder: (context, state) {
          final extra = state.extra;
          final initialTab = extra is CommunityRouteArgs
              ? extra.initialTab
              : null;
          return CommunityPage(initialTab: initialTab);
        },
      ),
    ],
  );
  router.routeInformationProvider.addListener(syncAmbientRoutePolicy);
  void syncAmbientRoutePolicyAfterBuild() {
    scheduleMicrotask(() {
      if (!isDisposed) {
        syncAmbientRoutePolicy();
      }
    });
  }

  router.routerDelegate.addListener(syncAmbientRoutePolicyAfterBuild);
  syncAmbientRoutePolicy();
  canApplyAmbientRoutePolicy = true;
  scheduleMicrotask(() {
    if (!isDisposed) {
      syncAmbientRoutePolicy();
    }
  });
  ref.onDispose(() {
    isDisposed = true;
    router.routeInformationProvider.removeListener(syncAmbientRoutePolicy);
    router.routerDelegate.removeListener(syncAmbientRoutePolicyAfterBuild);
    clearAmbientMediaRuntimeInitialRoutePolicySeed();
  });
  return router;
});
