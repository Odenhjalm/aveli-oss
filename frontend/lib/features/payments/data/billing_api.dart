import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/errors/app_failure.dart';

class BillingApi {
  BillingApi(ApiClient client) : _client = client;

  final ApiClient _client;

  Future<void> changePlan(String plan) async {
    final normalized = plan.trim();
    if (normalized.isEmpty) {
      throw UnexpectedFailure(message: 'Plan saknas för planbyte.');
    }
    throw UnexpectedFailure(message: 'Planbyten hanteras via kundportalen.');
  }

  Future<SubscriptionCancelResult> cancelSubscription() async {
    final data = await _client.post<Map<String, dynamic>>(
      ApiPaths.billingCancelSubscriptionIntent,
      body: const <String, dynamic>{},
    );
    return SubscriptionCancelResult.fromJson(data);
  }

  Future<SubscriptionCancelResult> submitStoreKitCancelIntent() async {
    final data = await _client.post<Map<String, dynamic>>(
      ApiPaths.billingAppleCancelSubscriptionIntent,
      body: const <String, dynamic>{},
    );
    return SubscriptionCancelResult.fromJson(data);
  }

  Future<SubscriptionCancelResult> submitGooglePlayCancelIntent() async {
    final data = await _client.post<Map<String, dynamic>>(
      ApiPaths.billingGoogleCancelSubscriptionIntent,
      body: const <String, dynamic>{},
    );
    return SubscriptionCancelResult.fromJson(data);
  }
}

class SubscriptionCancelResult {
  const SubscriptionCancelResult({
    required this.message,
    this.provider,
    this.subscriptionId,
    this.cancelAtPeriodEnd,
    this.currentPeriodEnd,
    this.noOp,
    this.noOpReason,
    this.requiresExternalManagement,
    this.providerMutationPerformed,
  });

  factory SubscriptionCancelResult.fromJson(Map<String, dynamic> json) {
    return SubscriptionCancelResult(
      message:
          json['message']?.toString() ??
          'Avslutningen är mottagen. Medlemsstatusen uppdateras automatiskt.',
      provider: json['provider']?.toString(),
      subscriptionId: json['subscription_id']?.toString(),
      cancelAtPeriodEnd: json['cancel_at_period_end'] is bool
          ? json['cancel_at_period_end'] as bool
          : null,
      currentPeriodEnd: _readDateTime(json['current_period_end']),
      noOp: json['no_op'] is bool ? json['no_op'] as bool : null,
      noOpReason: json['no_op_reason']?.toString(),
      requiresExternalManagement: json['requires_external_management'] is bool
          ? json['requires_external_management'] as bool
          : null,
      providerMutationPerformed: json['provider_mutation_performed'] is bool
          ? json['provider_mutation_performed'] as bool
          : null,
    );
  }

  final String message;
  final String? provider;
  final String? subscriptionId;
  final bool? cancelAtPeriodEnd;
  final DateTime? currentPeriodEnd;
  final bool? noOp;
  final String? noOpReason;
  final bool? requiresExternalManagement;
  final bool? providerMutationPerformed;

  bool get isStripePeriodEndIntent =>
      provider == 'stripe' && cancelAtPeriodEnd == true;

  static DateTime? _readDateTime(Object? value) {
    if (value is DateTime) return value.toUtc();
    if (value is String && value.trim().isNotEmpty) {
      return DateTime.tryParse(value.trim())?.toUtc();
    }
    return null;
  }
}
