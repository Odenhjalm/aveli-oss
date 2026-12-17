import 'package:flutter/foundation.dart';
import 'package:aveli/features/onboarding/data/onboarding_ui_text.dart';

abstract final class EntryOnboardingState {
  static const incomplete = 'incomplete';
  static const welcomePending = 'welcome_pending';
  static const completed = 'completed';

  static const allowed = {incomplete, welcomePending, completed};

  static String parse(Object? value) {
    if (value is! String) {
      throw const FormatException(
        'entry_state.onboarding_state must be a string',
      );
    }
    final normalized = value.trim();
    if (!allowed.contains(normalized)) {
      throw const FormatException(
        'entry_state.onboarding_state must be canonical',
      );
    }
    return normalized;
  }
}

@immutable
class EntryState {
  const EntryState({
    required this.canEnterApp,
    required this.onboardingState,
    required this.onboardingCompleted,
    required this.membershipActive,
    required this.needsOnboarding,
    required this.needsPayment,
    required this.role,
    this.membership,
    this.pendingInvitationCount = 0,
    this.hasLiveLessonInvitation = false,
    this.needsTierElection = false,
    this.onboardingUi,
    this.membershipTier,
  });

  factory EntryState.fromJson(Map<String, dynamic> json) {
    return EntryState(
      canEnterApp: _readBool(json, 'can_enter_app'),
      onboardingState: EntryOnboardingState.parse(json['onboarding_state']),
      onboardingCompleted: _readBool(json, 'onboarding_completed'),
      membershipActive: _readBool(json, 'membership_active'),
      needsOnboarding: _readBool(json, 'needs_onboarding'),
      needsPayment: _readBool(json, 'needs_payment'),
      needsTierElection: json['needs_tier_election'] == true,
      membershipTier: _readMembershipTier(json['membership_tier']),
      role: _readString(json, 'role'),
      membership: EntryMembership.fromNullableJson(json['membership']),
      pendingInvitationCount: _readPendingInvitationCount(json),
      hasLiveLessonInvitation: json['has_live_lesson_invitation'] == true,
      onboardingUi: json['onboarding_ui'] is Map<String, dynamic>
          ? OnboardingUiText.fromJson(
              json['onboarding_ui'] as Map<String, dynamic>,
            )
          : null,
    );
  }

  final bool canEnterApp;
  final String onboardingState;
  final bool onboardingCompleted;
  final bool membershipActive;
  final bool needsOnboarding;
  final bool needsPayment;
  final bool needsTierElection;
  final String role;
  final EntryMembership? membership;
  final int pendingInvitationCount;
  final bool hasLiveLessonInvitation;
  final OnboardingUiText? onboardingUi;

  final String? membershipTier;

  static const membershipTierValues = {
    'free_member',
    'member',
    'pro',
    'unavailable',
  };

  static String? _readMembershipTier(Object? value) {
    if (value == null) return null;
    if (value is String && membershipTierValues.contains(value)) return value;
    return 'unavailable';
  }

  bool get isAdmin => role == 'admin';

  bool get isFreeMembership => membershipActive && membership?.source == 'free';

  bool get canUpgradeFreeMembership =>
      membershipTier == 'free_member' && membership?.canPurchase == true;

  bool get needsMembershipSettlement => needsPayment || isFreeMembership;

  Map<String, dynamic> toJson() => {
    'can_enter_app': canEnterApp,
    'onboarding_state': onboardingState,
    'onboarding_completed': onboardingCompleted,
    'membership_active': membershipActive,
    'needs_onboarding': needsOnboarding,
    'needs_payment': needsPayment,
    if (needsTierElection) 'needs_tier_election': true,
    if (membershipTier != null) 'membership_tier': membershipTier,
    'role': role,
    if (membership != null) 'membership': membership!.toJson(),
    'pending_invitation_count': pendingInvitationCount,
    if (hasLiveLessonInvitation) 'has_live_lesson_invitation': true,
    if (onboardingUi != null) 'onboarding_ui': onboardingUi!.values,
  };

  static bool _readBool(Map<String, dynamic> json, String key) {
    final value = json[key];
    if (value is bool) {
      return value;
    }
    throw FormatException('entry_state.$key must be a bool');
  }

  static int _readPendingInvitationCount(Map<String, dynamic> json) {
    final value = json['pending_invitation_count'];
    if (value == null) return 0;
    if (value is int && value >= 0) return value;
    throw const FormatException(
      'entry_state.pending_invitation_count must be a non-negative integer',
    );
  }

  static String _readString(Map<String, dynamic> json, String key) {
    final value = json[key];
    if (value is String && value.trim().isNotEmpty) {
      return value;
    }
    throw FormatException('entry_state.$key must be a string');
  }
}

abstract final class EntryMembershipLifecycleState {
  static const active = 'active';
  static const pastDue = 'past_due';
  static const canceledActiveUntilExpiry = 'canceled_active_until_expiry';
  static const expired = 'expired';
  static const none = 'none';

  static const allowed = {
    active,
    pastDue,
    canceledActiveUntilExpiry,
    expired,
    none,
  };

  static String parse(Object? value) {
    if (value is! String) {
      throw const FormatException(
        'entry_state.membership.lifecycle_state must be a string',
      );
    }
    final normalized = value.trim();
    if (!allowed.contains(normalized)) {
      throw const FormatException(
        'entry_state.membership.lifecycle_state must be canonical',
      );
    }
    return normalized;
  }
}

abstract final class EntryMembershipFutureBillingState {
  static const renews = 'renews';
  static const paymentProblem = 'payment_problem';
  static const cancelPendingProviderConfirmation =
      'cancel_pending_provider_confirmation';
  static const noMoreBilling = 'no_more_billing';
  static const none = 'none';
  static const unknown = 'unknown';

  static const allowed = {
    renews,
    paymentProblem,
    cancelPendingProviderConfirmation,
    noMoreBilling,
    none,
    unknown,
  };

  static String? parseNullable(Object? value) {
    if (value == null) return null;
    if (value is! String) {
      throw const FormatException(
        'entry_state.membership.future_billing_state must be a string',
      );
    }
    final normalized = value.trim();
    if (!allowed.contains(normalized)) {
      throw const FormatException(
        'entry_state.membership.future_billing_state must be canonical',
      );
    }
    return normalized;
  }
}

abstract final class EntryMembershipCancelRequestState {
  static const pendingProviderConfirmation = 'pending_provider_confirmation';

  static const allowed = {pendingProviderConfirmation};

  static String? parseNullable(Object? value) {
    if (value == null) return null;
    if (value is! String) {
      throw const FormatException(
        'entry_state.membership.cancel_request_state must be a string',
      );
    }
    final normalized = value.trim();
    if (!allowed.contains(normalized)) {
      throw const FormatException(
        'entry_state.membership.cancel_request_state must be canonical',
      );
    }
    return normalized;
  }
}

@immutable
class EntryMembership {
  const EntryMembership({
    required this.isActive,
    required this.lifecycleState,
    this.futureBillingState,
    this.status,
    this.source,
    this.expiresAt,
    this.lastRenewedAt,
    this.canceledAt,
    this.nextBillingAt,
    this.nextBillingDisplay,
    this.accessEndsAt,
    this.cancelRequestState,
    this.cancelRequestedAt,
    this.cancelEffectiveAt,
    this.provider,
    this.providerCustomerId,
    this.providerSubscriptionId,
    this.canCancelAtPeriodEnd = false,
    this.canReactivate = false,
    this.canPurchase = false,
  });

  factory EntryMembership.fromJson(Map<String, dynamic> json) {
    return EntryMembership(
      isActive: _readBool(json, 'is_active'),
      lifecycleState: EntryMembershipLifecycleState.parse(
        json['lifecycle_state'],
      ),
      futureBillingState: EntryMembershipFutureBillingState.parseNullable(
        json['future_billing_state'],
      ),
      status: _readNullableString(json, 'status'),
      source: _readNullableString(json, 'source'),
      expiresAt: _readNullableDateTime(json, 'expires_at'),
      lastRenewedAt: _readNullableDateTime(json, 'last_renewed_at'),
      canceledAt: _readNullableDateTime(json, 'canceled_at'),
      nextBillingAt: _readNullableDateTime(json, 'next_billing_at'),
      nextBillingDisplay: _readNullableString(json, 'next_billing_display'),
      accessEndsAt: _readNullableDateTime(json, 'access_ends_at'),
      cancelRequestState: EntryMembershipCancelRequestState.parseNullable(
        json['cancel_request_state'],
      ),
      cancelRequestedAt: _readNullableDateTime(json, 'cancel_requested_at'),
      cancelEffectiveAt: _readNullableDateTime(json, 'cancel_effective_at'),
      provider: _readNullableString(json, 'provider'),
      providerCustomerId: _readNullableString(json, 'provider_customer_id'),
      providerSubscriptionId: _readNullableString(
        json,
        'provider_subscription_id',
      ),
      canCancelAtPeriodEnd: _readOptionalBool(json, 'can_cancel_at_period_end'),
      canReactivate: _readOptionalBool(json, 'can_reactivate'),
      canPurchase: _readOptionalBool(json, 'can_purchase'),
    );
  }

  static EntryMembership? fromNullableJson(Object? value) {
    if (value == null) return null;
    if (value is Map<String, dynamic>) {
      return EntryMembership.fromJson(value);
    }
    throw const FormatException('entry_state.membership must be an object');
  }

  final bool isActive;
  final String lifecycleState;
  final String? futureBillingState;
  final String? status;
  final String? source;
  final DateTime? expiresAt;
  final DateTime? lastRenewedAt;
  final DateTime? canceledAt;
  final DateTime? nextBillingAt;
  final String? nextBillingDisplay;
  final DateTime? accessEndsAt;
  final String? cancelRequestState;
  final DateTime? cancelRequestedAt;
  final DateTime? cancelEffectiveAt;
  final String? provider;
  final String? providerCustomerId;
  final String? providerSubscriptionId;
  final bool canCancelAtPeriodEnd;
  final bool canReactivate;
  final bool canPurchase;

  Map<String, dynamic> toJson() => {
    'is_active': isActive,
    'lifecycle_state': lifecycleState,
    if (futureBillingState != null) 'future_billing_state': futureBillingState,
    if (status != null) 'status': status,
    if (source != null) 'source': source,
    if (expiresAt != null) 'expires_at': expiresAt!.toIso8601String(),
    if (lastRenewedAt != null)
      'last_renewed_at': lastRenewedAt!.toIso8601String(),
    if (canceledAt != null) 'canceled_at': canceledAt!.toIso8601String(),
    if (nextBillingAt != null)
      'next_billing_at': nextBillingAt!.toIso8601String(),
    if (nextBillingDisplay != null) 'next_billing_display': nextBillingDisplay,
    if (accessEndsAt != null) 'access_ends_at': accessEndsAt!.toIso8601String(),
    if (cancelRequestState != null) 'cancel_request_state': cancelRequestState,
    if (cancelRequestedAt != null)
      'cancel_requested_at': cancelRequestedAt!.toIso8601String(),
    if (cancelEffectiveAt != null)
      'cancel_effective_at': cancelEffectiveAt!.toIso8601String(),
    if (provider != null) 'provider': provider,
    if (providerCustomerId != null) 'provider_customer_id': providerCustomerId,
    if (providerSubscriptionId != null)
      'provider_subscription_id': providerSubscriptionId,
    if (canCancelAtPeriodEnd) 'can_cancel_at_period_end': true,
    if (canReactivate) 'can_reactivate': true,
    if (canPurchase) 'can_purchase': true,
  };

  static bool _readBool(Map<String, dynamic> json, String key) {
    final value = json[key];
    if (value is bool) {
      return value;
    }
    throw FormatException('entry_state.membership.$key must be a bool');
  }

  static bool _readOptionalBool(Map<String, dynamic> json, String key) {
    final value = json[key];
    if (value == null) return false;
    if (value is bool) return value;
    throw FormatException('entry_state.membership.$key must be a bool');
  }

  static String? _readNullableString(Map<String, dynamic> json, String key) {
    final value = json[key];
    if (value == null) return null;
    if (value is String) return value;
    throw FormatException('entry_state.membership.$key must be a string');
  }

  static DateTime? _readNullableDateTime(
    Map<String, dynamic> json,
    String key,
  ) {
    final value = json[key];
    if (value == null) return null;
    if (value is DateTime) return value.toUtc();
    if (value is String && value.trim().isNotEmpty) {
      final parsed = DateTime.tryParse(value.trim());
      if (parsed != null) return parsed.toUtc();
    }
    throw FormatException('entry_state.membership.$key must be a datetime');
  }
}
