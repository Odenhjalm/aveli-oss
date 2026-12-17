import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/paywall/application/payment_path_resolver.dart';
import 'package:aveli/features/paywall/data/native_payment_api.dart';

enum NativePurchaseCoordinatorStatus {
  nativePurchasePreparedButSdkUnavailable,
  failedClosed,
}

@immutable
class NativePurchaseCoordinatorResult {
  const NativePurchaseCoordinatorResult._({
    required this.status,
    required this.entitlementMutated,
    required this.settlementAttempted,
    this.prepareResponse,
    this.failure,
  });

  factory NativePurchaseCoordinatorResult.preparedButSdkUnavailable(
    NativePurchasePrepareResponse response,
  ) {
    return NativePurchaseCoordinatorResult._(
      status: NativePurchaseCoordinatorStatus
          .nativePurchasePreparedButSdkUnavailable,
      entitlementMutated: false,
      settlementAttempted: false,
      prepareResponse: response,
    );
  }

  factory NativePurchaseCoordinatorResult.failedClosed(AppFailure failure) {
    return NativePurchaseCoordinatorResult._(
      status: NativePurchaseCoordinatorStatus.failedClosed,
      entitlementMutated: false,
      settlementAttempted: false,
      failure: failure,
    );
  }

  final NativePurchaseCoordinatorStatus status;
  final bool entitlementMutated;
  final bool settlementAttempted;
  final NativePurchasePrepareResponse? prepareResponse;
  final AppFailure? failure;
}

class NativePurchaseCoordinator {
  NativePurchaseCoordinator({required NativePurchasePrepareClient api})
    : _api = api;

  final NativePurchasePrepareClient _api;

  Future<NativePurchaseCoordinatorResult> prepare({
    required PaymentPurchaseTarget target,
    required NativePaymentPlatform platform,
  }) async {
    try {
      final request = _requestFor(target: target, platform: platform);
      final response = await _api.preparePurchase(request);
      return NativePurchaseCoordinatorResult.preparedButSdkUnavailable(
        response,
      );
    } catch (error, stackTrace) {
      return NativePurchaseCoordinatorResult.failedClosed(
        AppFailure.from(error, stackTrace),
      );
    }
  }

  NativePurchasePrepareRequest _requestFor({
    required PaymentPurchaseTarget target,
    required NativePaymentPlatform platform,
  }) {
    switch (target.kind) {
      case PaymentPurchaseKind.course:
        return NativePurchasePrepareRequest.course(
          courseId: target.courseId ?? '',
          platform: platform,
        );
      case PaymentPurchaseKind.membership:
        return NativePurchasePrepareRequest.membership(
          interval: target.membershipInterval ?? '',
          platform: platform,
        );
    }
  }
}

final nativePurchaseCoordinatorProvider = Provider<NativePurchaseCoordinator>((
  ref,
) {
  final api = ref.watch(nativePaymentApiProvider);
  return NativePurchaseCoordinator(api: api);
});
