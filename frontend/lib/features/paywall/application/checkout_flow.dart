import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

enum CheckoutItemType {
  membership,
  course,
  lesson,
  bundle,
  service,
  specialOffer,
}

@immutable
class CheckoutContext {
  CheckoutContext({
    required this.type,
    this.courseSlug,
    this.courseTitle,
    this.specialOfferId,
    this.specialOfferTitle,
    this.lessonId,
    this.lessonTitle,
    this.returnPath,
    DateTime? createdAt,
  }) : createdAt = createdAt ?? DateTime.now();

  final CheckoutItemType type;
  final String? courseSlug;
  final String? courseTitle;
  final String? specialOfferId;
  final String? specialOfferTitle;
  final String? lessonId;
  final String? lessonTitle;
  final String? returnPath;
  final DateTime createdAt;
}

enum CheckoutRedirectStatus { idle, processing, success, canceled, error }

@immutable
class CheckoutRedirectState {
  const CheckoutRedirectState({
    required this.status,
    this.sessionId,
    this.orderId,
    this.error,
  });

  final CheckoutRedirectStatus status;
  final String? sessionId;
  final String? orderId;
  final Object? error;

  static const idle = CheckoutRedirectState(
    status: CheckoutRedirectStatus.idle,
  );

  CheckoutRedirectState copyWith({
    CheckoutRedirectStatus? status,
    String? sessionId,
    String? orderId,
    Object? error,
    bool clearOrderId = false,
    bool clearError = false,
  }) {
    return CheckoutRedirectState(
      status: status ?? this.status,
      sessionId: sessionId ?? this.sessionId,
      orderId: clearOrderId ? null : (orderId ?? this.orderId),
      error: clearError ? null : error ?? this.error,
    );
  }
}

final checkoutContextProvider = StateProvider<CheckoutContext?>((_) => null);

final checkoutRedirectStateProvider = StateProvider<CheckoutRedirectState>(
  (_) => CheckoutRedirectState.idle,
);
