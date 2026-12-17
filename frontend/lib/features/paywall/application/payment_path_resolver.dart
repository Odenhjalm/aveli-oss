import 'package:flutter/foundation.dart';

enum PaymentRuntimePlatform { web, ios, android, unsupported }

enum PaymentPurchaseKind { course, membership }

enum PaymentPathKind { stripeCheckout, nativePrepare, unavailable }

@immutable
class PaymentPurchaseTarget {
  const PaymentPurchaseTarget._({
    required this.kind,
    this.courseId,
    this.membershipInterval,
  });

  factory PaymentPurchaseTarget.course({required String courseId}) {
    final normalized = courseId.trim();
    if (normalized.isEmpty) {
      throw ArgumentError.value(courseId, 'courseId', 'must not be blank');
    }
    return PaymentPurchaseTarget._(
      kind: PaymentPurchaseKind.course,
      courseId: normalized,
    );
  }

  factory PaymentPurchaseTarget.membership({required String interval}) {
    final normalized = interval.trim();
    if (normalized.isEmpty) {
      throw ArgumentError.value(interval, 'interval', 'must not be blank');
    }
    return PaymentPurchaseTarget._(
      kind: PaymentPurchaseKind.membership,
      membershipInterval: normalized,
    );
  }

  final PaymentPurchaseKind kind;
  final String? courseId;
  final String? membershipInterval;
}

@immutable
class PaymentPathDecision {
  const PaymentPathDecision({
    required this.kind,
    required this.platform,
    required this.target,
    this.reason,
  });

  final PaymentPathKind kind;
  final PaymentRuntimePlatform platform;
  final PaymentPurchaseTarget target;
  final String? reason;

  bool get usesStripeCheckout => kind == PaymentPathKind.stripeCheckout;
  bool get usesNativePrepare => kind == PaymentPathKind.nativePrepare;
  bool get isUnavailable => kind == PaymentPathKind.unavailable;
}

class PaymentPathResolver {
  const PaymentPathResolver();

  PaymentPathDecision resolve({
    required PaymentRuntimePlatform platform,
    required PaymentPurchaseTarget target,
    bool nativePaymentsEnabled = true,
  }) {
    if (platform == PaymentRuntimePlatform.web) {
      return PaymentPathDecision(
        kind: PaymentPathKind.stripeCheckout,
        platform: platform,
        target: target,
      );
    }

    if (platform == PaymentRuntimePlatform.ios ||
        platform == PaymentRuntimePlatform.android) {
      if (!nativePaymentsEnabled) {
        return PaymentPathDecision(
          kind: PaymentPathKind.unavailable,
          platform: platform,
          target: target,
          reason: 'native_payments_disabled',
        );
      }
      return PaymentPathDecision(
        kind: PaymentPathKind.nativePrepare,
        platform: platform,
        target: target,
      );
    }

    return PaymentPathDecision(
      kind: PaymentPathKind.unavailable,
      platform: platform,
      target: target,
      reason: 'unsupported_payment_platform',
    );
  }

  PaymentRuntimePlatform currentPlatform() {
    if (kIsWeb) {
      return PaymentRuntimePlatform.web;
    }
    switch (defaultTargetPlatform) {
      case TargetPlatform.iOS:
        return PaymentRuntimePlatform.ios;
      case TargetPlatform.android:
        return PaymentRuntimePlatform.android;
      case TargetPlatform.fuchsia:
      case TargetPlatform.linux:
      case TargetPlatform.macOS:
      case TargetPlatform.windows:
        return PaymentRuntimePlatform.unsupported;
    }
  }
}
