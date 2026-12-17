import 'package:flutter/foundation.dart';

import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/core/routing/route_session.dart';

final class RouteDecisionReasonClass {
  const RouteDecisionReasonClass._();

  static const allowedAuthenticatedRoute = 'allowed_authenticated_route';
  static const allowedCurrentRoute = 'allowed_current_route';
  static const allowedPreEntryRoute = 'allowed_pre_entry_route';
  static const bootHold = 'boot_hold';
  static const canEnterAppHome = 'can_enter_app_home';
  static const checkoutHiddenBlocked = 'checkout_hidden_blocked';
  static const legalPublicAllowed = 'legal_public_allowed';
  static const missingEntryStateLogin = 'missing_entry_state_login';
  static const needsCreateProfile = 'needs_create_profile';
  static const needsPaymentCheckout = 'needs_payment_checkout';
  static const needsTierElection = 'needs_tier_election';
  static const needsWelcome = 'needs_welcome';
  static const publicRouteAllowed = 'public_route_allowed';
  static const restrictedRouteBlocked = 'restricted_route_blocked';
  static const specialRouteAllowed = 'special_route_allowed';
  static const unknownBlocked = 'unknown_blocked';
}

@immutable
class RouteDecisionCondition {
  const RouteDecisionCondition({required this.id, required this.result});

  final String id;
  final bool result;

  Map<String, Object?> toJson() => <String, Object?>{
    'condition': id,
    'result': result,
  };
}

@immutable
class RouteDecisionTrace {
  const RouteDecisionTrace({
    required this.inputState,
    required this.evaluatedConditions,
    required this.decisionPath,
    required this.finalRoute,
    required this.decisionReasonClass,
    required this.timestamp,
    this.flowId,
  });

  final String? flowId;
  final Map<String, Object?> inputState;
  final List<RouteDecisionCondition> evaluatedConditions;
  final List<String> decisionPath;
  final String finalRoute;
  final String decisionReasonClass;
  final DateTime timestamp;

  Map<String, Object?> toJson() => <String, Object?>{
    if (flowId != null) 'flow_id': flowId,
    'input_state': inputState,
    'evaluated_conditions': evaluatedConditions
        .map((condition) => condition.toJson())
        .toList(growable: false),
    'decision_path': decisionPath,
    'final_route': finalRoute,
    'decision_reason_class': decisionReasonClass,
    'timestamp': timestamp.toUtc().toIso8601String(),
  };
}

RouteDecisionTrace buildRouteDecisionTrace({
  required RouteSessionSnapshot session,
  required String inputRoutePath,
  required String finalRoute,
  required String decisionReasonClass,
  required List<String> decisionPath,
  String? flowId,
  Map<String, bool> evaluatedConditions = const <String, bool>{},
}) {
  final entryState = session.entryState;
  final membership = entryState?.membership;
  final baseConditions = <String, bool>{
    'entry_state_loading': session.isEntryStateLoading,
    'has_entry_state': session.hasEntryState,
    'can_enter_app': session.canEnterApp,
    'needs_payment': session.needsPayment,
    'needs_onboarding': session.needsOnboarding,
    'needs_welcome': session.needsWelcome,
    'needs_create_profile': session.needsCreateProfile,
    ...evaluatedConditions,
  };
  return RouteDecisionTrace(
    flowId: flowId,
    inputState: <String, Object?>{
      'input_route_path': inputRoutePath,
      'entry_state_loading': session.isEntryStateLoading,
      'has_entry_state': session.hasEntryState,
      'can_enter_app': session.canEnterApp,
      'onboarding_state': session.onboardingState,
      'onboarding_completed': entryState?.onboardingCompleted,
      'membership_active': entryState?.membershipActive,
      'needs_onboarding': session.needsOnboarding,
      'needs_payment': session.needsPayment,
      'needs_welcome': session.needsWelcome,
      'needs_create_profile': session.needsCreateProfile,
      'role': entryState?.role,
      'membership_lifecycle_state': membership?.lifecycleState,
    },
    evaluatedConditions: baseConditions.entries
        .map(
          (entry) => RouteDecisionCondition(id: entry.key, result: entry.value),
        )
        .toList(growable: false),
    decisionPath: decisionPath,
    finalRoute: finalRoute,
    decisionReasonClass: decisionReasonClass,
    timestamp: DateTime.now().toUtc(),
  );
}

void emitRouteDecisionTrace(RouteDecisionTrace trace) {
  AveliObservability.emit(
    eventName: 'routing.route_decision_trace',
    category: ObservabilityCategory.routing,
    phase: 'entry_route_decision',
    owner: 'app_router',
    outcome: 'complete',
    data: <String, Object?>{
      'source': 'frontend',
      'event_type': 'route_decision_trace',
      ...trace.toJson(),
    },
  );
}
