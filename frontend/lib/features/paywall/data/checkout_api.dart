import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:dio/dio.dart';
import 'package:http_parser/http_parser.dart' show parseHttpDate;

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/consent/consent_service.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/offers/navigation/special_offer_navigation.dart';
import 'package:aveli/features/offers/data/special_offer_price_quote.dart';

class CheckoutLaunch {
  CheckoutLaunch({
    required this.url,
    required this.sessionId,
    required this.orderId,
    this.priceQuote,
    this.resultPath,
    this.kind = 'hosted',
  });

  final String url;
  final String sessionId;
  final String orderId;
  final SpecialOfferPriceQuote? priceQuote;
  final String? resultPath;
  final String kind;

  factory CheckoutLaunch.fromJson(Map<String, dynamic> payload) {
    if (payload['response_version'] != null) {
      if (payload['response_version'] != 'education_checkout_v1') {
        throw const FormatException('Okänd version av betalningssvaret.');
      }
      final order = payload['order_id'];
      final kind = payload['kind'];
      final attempt = payload['attempt_id'];
      final session = payload['session_id'];
      final url = payload['checkout_url'];
      final result = payload['result_url'];
      final uri = result is String ? Uri.tryParse(result) : null;
      final route = uri == null ? null : Uri.tryParse(uri.fragment);
      if (order is! String ||
          !RegExp(
            r'^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$',
          ).hasMatch(order) ||
          !{'hosted', 'completed', 'pending'}.contains(kind) ||
          uri?.scheme != 'https' ||
          uri!.userInfo.isNotEmpty ||
          route?.path != '/checkout/return' ||
          route?.queryParameters['special_offer_order_id'] != order ||
          route!.hasAuthority ||
          route.hasScheme ||
          route.queryParameters.length != 1 ||
          payload['client_secret'] != null ||
          (attempt != null && (attempt is! String || attempt.trim().isEmpty)) ||
          (kind != 'pending' && attempt == null) ||
          (kind == 'hosted' &&
              (session is! String ||
                  session.isEmpty ||
                  url is! String ||
                  !isVerifiedHostedCheckoutUrl(url))) ||
          (kind != 'hosted' && url != null)) {
        throw const FormatException('Betalningssvaret kunde inte verifieras.');
      }
      final quote = kind == 'pending' && payload['price_quote'] == null
          ? null
          : SpecialOfferPriceQuote.fromResponse(payload['price_quote']);
      if (quote != null && quote.educationDurationMonths == null) {
        throw const FormatException(
          'Utbildningsvillkoren saknas i betalningssvaret.',
        );
      }
      return CheckoutLaunch(
        url: url as String? ?? '',
        sessionId: session as String? ?? '',
        orderId: order,
        priceQuote: quote,
        kind: kind as String,
        resultPath: Uri(
          path: '/checkout/return',
          queryParameters: {'special_offer_order_id': order},
        ).toString(),
      );
    }
    final url = payload['url'];
    final sessionId = payload['session_id'];
    final orderId = payload['order_id'];
    if (url is! String || url.isEmpty) {
      throw UnexpectedFailure(
        message: 'Betalningssvaret saknar betalningsadress.',
      );
    }
    if (sessionId is! String || sessionId.isEmpty) {
      throw UnexpectedFailure(message: 'Betalningssvaret saknar sessions-id.');
    }
    if (orderId is! String || orderId.isEmpty) {
      throw UnexpectedFailure(message: 'Betalningssvaret saknar order-id.');
    }
    return CheckoutLaunch(
      url: url,
      sessionId: sessionId,
      orderId: orderId,
      priceQuote: payload['price_quote'] == null
          ? null
          : SpecialOfferPriceQuote.fromResponse(payload['price_quote']),
    );
  }
}

bool isVerifiedHostedCheckoutUrl(String value) {
  final uri = Uri.tryParse(value);
  return uri != null &&
      uri.scheme == 'https' &&
      uri.host == 'checkout.stripe.com' &&
      uri.userInfo.isEmpty &&
      (!uri.hasPort || uri.port == 443);
}

class MembershipCheckoutLaunch {
  MembershipCheckoutLaunch({
    required this.clientSecret,
    required this.sessionId,
    required this.orderId,
  });

  final String clientSecret;
  final String sessionId;
  final String orderId;

  factory MembershipCheckoutLaunch.fromJson(Map<String, dynamic> payload) {
    final clientSecret = payload['client_secret'];
    final sessionId = payload['session_id'];
    final orderId = payload['order_id'];
    if (clientSecret is! String || clientSecret.isEmpty) {
      throw UnexpectedFailure(
        message: 'Betalningssvaret saknar klienthemlighet.',
      );
    }
    if (sessionId is! String || sessionId.isEmpty) {
      throw UnexpectedFailure(message: 'Betalningssvaret saknar sessions-id.');
    }
    if (orderId is! String || orderId.isEmpty) {
      throw UnexpectedFailure(message: 'Betalningssvaret saknar order-id.');
    }
    return MembershipCheckoutLaunch(
      clientSecret: clientSecret,
      sessionId: sessionId,
      orderId: orderId,
    );
  }
}

enum MembershipCheckoutRecoveryAction {
  none,
  resumeCheckout,
  restartCheckout,
  waitForSettlement,
  contactSupport,
}

class MembershipCheckoutRecovery {
  MembershipCheckoutRecovery({
    required this.action,
    this.reason,
    this.launch,
    this.retryAfterMs,
    this.entryStateRefreshRequired = false,
  });

  final MembershipCheckoutRecoveryAction action;
  final String? reason;
  final MembershipCheckoutLaunch? launch;
  final int? retryAfterMs;
  final bool entryStateRefreshRequired;

  Duration get retryDelay => Duration(milliseconds: retryAfterMs ?? 1500);

  factory MembershipCheckoutRecovery.fromJson(Map<String, dynamic> payload) {
    final rawAction = payload['action'];
    if (rawAction is! String || rawAction.isEmpty) {
      throw UnexpectedFailure(
        message: 'Betalningssvaret saknar återställningsstatus.',
      );
    }
    final rawLaunch = payload['launch'];
    return MembershipCheckoutRecovery(
      action: _parseRecoveryAction(rawAction),
      reason: payload['reason'] is String ? payload['reason'] as String : null,
      launch: rawLaunch is Map<String, dynamic>
          ? MembershipCheckoutLaunch.fromJson(rawLaunch)
          : null,
      retryAfterMs: payload['retry_after_ms'] is int
          ? payload['retry_after_ms'] as int
          : null,
      entryStateRefreshRequired:
          payload['entry_state_refresh_required'] == true,
    );
  }

  static MembershipCheckoutRecoveryAction _parseRecoveryAction(String action) {
    switch (action) {
      case 'none':
        return MembershipCheckoutRecoveryAction.none;
      case 'resume_checkout':
        return MembershipCheckoutRecoveryAction.resumeCheckout;
      case 'restart_checkout':
        return MembershipCheckoutRecoveryAction.restartCheckout;
      case 'wait_for_settlement':
        return MembershipCheckoutRecoveryAction.waitForSettlement;
      case 'contact_support':
        return MembershipCheckoutRecoveryAction.contactSupport;
      default:
        throw UnexpectedFailure(
          message: 'Betalningssvaret har okänd återställningsstatus.',
        );
    }
  }
}

enum CheckoutResolutionStatus {
  resolved,
  alreadyResolved,
  expired,
  canceled,
  pending,
}

class CheckoutResolution {
  CheckoutResolution({
    required this.status,
    required this.sessionId,
    required this.orderId,
    this.entryStateRefreshRequired = false,
    this.retryAfterMs,
    this.amountTotalMinorUnits,
    this.currency,
  });

  final CheckoutResolutionStatus status;
  final String sessionId;
  final String orderId;
  final bool entryStateRefreshRequired;
  final int? retryAfterMs;

  final int? amountTotalMinorUnits;

  final String? currency;

  bool get isPending => status == CheckoutResolutionStatus.pending;
  bool get isTerminal => !isPending;
  bool get isCanceledLike =>
      status == CheckoutResolutionStatus.expired ||
      status == CheckoutResolutionStatus.canceled;

  Duration get retryDelay => Duration(milliseconds: retryAfterMs ?? 1500);

  factory CheckoutResolution.fromJson(Map<String, dynamic> payload) {
    final rawStatus = payload['resolution_status'];
    final sessionId = payload['session_id'];
    final orderId = payload['order_id'];
    if (rawStatus is! String || rawStatus.isEmpty) {
      throw UnexpectedFailure(
        message: 'Betalningssvaret saknar verifieringsstatus.',
      );
    }
    if (sessionId is! String || sessionId.isEmpty) {
      throw UnexpectedFailure(message: 'Betalningssvaret saknar sessions-id.');
    }
    if (orderId is! String || orderId.isEmpty) {
      throw UnexpectedFailure(message: 'Betalningssvaret saknar order-id.');
    }
    return CheckoutResolution(
      status: _parseResolutionStatus(rawStatus),
      sessionId: sessionId,
      orderId: orderId,
      entryStateRefreshRequired:
          payload['entry_state_refresh_required'] == true,
      retryAfterMs: payload['retry_after_ms'] is int
          ? payload['retry_after_ms'] as int
          : null,
      amountTotalMinorUnits: payload['amount_total'] is int
          ? payload['amount_total'] as int
          : null,
      currency: payload['currency'] is String
          ? payload['currency'] as String
          : null,
    );
  }

  static CheckoutResolutionStatus _parseResolutionStatus(String status) {
    switch (status) {
      case 'resolved':
        return CheckoutResolutionStatus.resolved;
      case 'already_resolved':
        return CheckoutResolutionStatus.alreadyResolved;
      case 'expired':
        return CheckoutResolutionStatus.expired;
      case 'canceled':
        return CheckoutResolutionStatus.canceled;
      case 'pending':
        return CheckoutResolutionStatus.pending;
      default:
        throw UnexpectedFailure(
          message: 'Betalningssvaret har okand verifieringsstatus.',
        );
    }
  }
}

class PendingCourseReceipt extends ValidationFailure {
  PendingCourseReceipt._(this.orderId, String message)
    : super(message: message, code: 'course_checkout_payment_processing');
  final String orderId;

  static PendingCourseReceipt? fromResponse(int? status, Object? data) {
    if (status != 409 ||
        data is! Map ||
        data['status'] != 'error' ||
        data['error_code'] != 'course_checkout_payment_processing') {
      return null;
    }
    final id = data['order_id'];
    final message = data['message'];
    if (id is! String ||
        id.length != 36 ||
        !RegExp(
          r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$',
        ).hasMatch(id) ||
        message is! String ||
        message.trim().isEmpty ||
        data.containsKey('special_offer_order_id') ||
        data.containsKey('bundle_id')) {
      return null;
    }
    return PendingCourseReceipt._(id, message);
  }
}

enum PurchaseReceiptStatus {
  pending,
  fulfilled,
  refunded,
  failed,
  canceled,
  review,
}

class PurchaseReceipt {
  const PurchaseReceipt({
    required this.orderId,
    required this.status,
    required this.amountCents,
    required this.currency,
    this.courseSlug,
  });
  final String orderId;
  final PurchaseReceiptStatus status;
  final int amountCents;
  final String currency;
  final String? courseSlug;
}

class CheckoutResolutionException implements Exception {
  CheckoutResolutionException({
    required this.statusCode,
    required this.detail,
    required this.failure,
    this.retryAfter,
  });

  final Duration? retryAfter;
  final int statusCode;
  final String? detail;
  final AppFailure failure;

  bool get isUnsupportedCheckoutType =>
      statusCode == 409 && detail == 'unsupported_checkout_type';
  bool get isStripeUnavailable =>
      statusCode == 503 && detail == 'stripe_unavailable';

  String get message => failure.message;

  @override
  String toString() => 'CheckoutResolutionException($statusCode, $detail)';
}

typedef MarketingSignalSource = MarketingConversionSignal? Function();

class CheckoutApi {
  CheckoutApi(
    this._client, {
    bool purchasesEnabled = true,
    MarketingSignalSource? marketingSignalSource,
  }) : _purchasesEnabled = purchasesEnabled,
       _marketingSignalSource = marketingSignalSource;

  final ApiClient _client;
  final bool _purchasesEnabled;
  final MarketingSignalSource? _marketingSignalSource;

  Map<String, Object?> _marketingSignalField() {
    final source = _marketingSignalSource;
    if (source == null) return const <String, Object?>{};
    MarketingConversionSignal? signal;
    try {
      signal = source();
    } catch (_) {
      return const <String, Object?>{};
    }
    if (signal == null) return const <String, Object?>{};
    return <String, Object?>{'marketing_signal': signal.toJson()};
  }

  Future<MembershipCheckoutRecovery> getOnboardingCheckoutState({
    required String interval,
  }) async {
    _ensurePurchasesEnabled();
    try {
      final response = await _client.get<Map<String, dynamic>>(
        ApiPaths.billingOnboardingCheckoutState,
        queryParameters: {'interval': interval},
      );
      return MembershipCheckoutRecovery.fromJson(response);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<MembershipCheckoutLaunch> createMembershipCheckout({
    required String interval,
    String? acquisitionIntentId,
    String? acquisitionIntentToken,
  }) async {
    _ensurePurchasesEnabled();
    try {
      final normalizedIntentId = acquisitionIntentId?.trim();
      final normalizedIntentToken = acquisitionIntentToken?.trim();
      final response = await _client.post<Map<String, dynamic>>(
        ApiPaths.billingCreateSubscription,
        body: {
          'interval': interval,
          if (normalizedIntentId != null && normalizedIntentId.isNotEmpty)
            'acquisition_intent_id': normalizedIntentId,
          if (normalizedIntentToken != null && normalizedIntentToken.isNotEmpty)
            'acquisition_intent_token': normalizedIntentToken,
          ..._marketingSignalField(),
        },
      );
      return MembershipCheckoutLaunch.fromJson(response);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<MembershipCheckoutLaunch>
  createMembershipReactivationCheckout() async {
    _ensurePurchasesEnabled();
    try {
      final response = await _client.post<Map<String, dynamic>>(
        ApiPaths.billingReactivateMembership,
      );
      return MembershipCheckoutLaunch.fromJson(response);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<CheckoutResolution> resolveMembershipCheckout({
    required String sessionId,
    String? orderId,
  }) async {
    try {
      final response = await _client.post<Map<String, dynamic>>(
        ApiPaths.billingResolveCheckoutSession,
        body: {
          'session_id': sessionId,
          if (orderId != null && orderId.isNotEmpty) 'order_id': orderId,
        },
      );
      return CheckoutResolution.fromJson(response);
    } on DioException catch (error, stackTrace) {
      throw CheckoutResolutionException(
        statusCode: error.response?.statusCode ?? 0,
        retryAfter: _retryAfter(error),
        detail: _extractErrorDetail(error.response?.data),
        failure: AppFailure.from(error, stackTrace),
      );
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Duration? _retryAfter(DioException error) {
    final value = error.response?.headers.value('retry-after');
    if (value == null) return null;
    final seconds = int.tryParse(value);
    if (seconds != null) {
      return seconds < 0 ? null : Duration(seconds: seconds);
    }
    try {
      final delay = parseHttpDate(value).difference(DateTime.now().toUtc());
      return delay.isNegative ? Duration.zero : delay;
    } on FormatException {
      return null;
    }
  }

  Future<PurchaseReceipt> readPurchaseReceipt({
    String? orderId,
    String? sessionId,
  }) async {
    try {
      final data = await _client.get<Map<String, dynamic>>(
        '/api/checkout/result',
        queryParameters: {
          if (orderId != null) 'order_id': orderId,
          if (sessionId != null) 'session_id': sessionId,
        },
      );
      final id = data['order_id'];
      final cents = data['amount_cents'];
      final currency = data['currency'];
      if (id is! String ||
          id.isEmpty ||
          (orderId != null && id != orderId) ||
          cents is! int ||
          cents < 0 ||
          currency is! String ||
          currency.isEmpty) {
        throw const FormatException('Köpets status kunde inte verifieras.');
      }
      return PurchaseReceipt(
        orderId: id,
        amountCents: cents,
        currency: currency,
        status: PurchaseReceiptStatus.values.byName(data['status'] as String),
        courseSlug: data['course_slug'] as String?,
      );
    } on DioException catch (error, stackTrace) {
      throw CheckoutResolutionException(
        statusCode: error.response?.statusCode ?? 0,
        detail: _extractErrorDetail(error.response?.data),
        failure: AppFailure.from(error, stackTrace),
        retryAfter: _retryAfter(error),
      );
    }
  }

  Future<CheckoutLaunch> createCourseCheckout({required String slug}) async {
    _ensurePurchasesEnabled();
    try {
      final response = await _client.post<Map<String, dynamic>>(
        ApiPaths.checkoutCreate,
        body: {'slug': slug, ..._marketingSignalField()},
      );
      return CheckoutLaunch.fromJson(response);
    } on DioException catch (error, stackTrace) {
      final pending = PendingCourseReceipt.fromResponse(
        error.response?.statusCode,
        error.response?.data,
      );
      if (pending != null) throw pending;
      throw AppFailure.from(error, stackTrace);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<CheckoutLaunch> createSpecialOfferCheckout({
    required String specialOfferId,
  }) async {
    _ensurePurchasesEnabled();
    try {
      final response = await _client.post<Map<String, dynamic>>(
        ApiPaths.specialOfferCheckoutSession(specialOfferId),
      );
      return CheckoutLaunch.fromJson(response);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<CheckoutLaunch> createSpecialOfferAcquisitionCheckout({
    required String specialOfferId,
    required String acquisitionIntentId,
    required String acquisitionIntentToken,
    SpecialOfferAuthorityContext? authorityContext,
    String? expectedQuoteId,
  }) async {
    _ensurePurchasesEnabled();
    final normalizedIntentId = acquisitionIntentId.trim();
    final normalizedIntentToken = acquisitionIntentToken.trim();
    if (normalizedIntentId.isEmpty || normalizedIntentToken.isEmpty) {
      throw ValidationFailure(
        message: 'Köpets avsikt kunde inte verifieras. Öppna paketet igen.',
        code: 'acquisition_intent_required',
      );
    }
    try {
      final response = await _client.post<Map<String, dynamic>>(
        ApiPaths.specialOfferAcquisitionCheckoutSession(specialOfferId),
        body: {
          'acquisition_intent_id': normalizedIntentId,
          'acquisition_intent_token': normalizedIntentToken,
          if (expectedQuoteId?.trim().isNotEmpty == true)
            'expected_quote_id': expectedQuoteId!.trim(),
          if (authorityContext != null) ...authorityContext.toBackendPayload(),
          ..._marketingSignalField(),
        },
      );
      return CheckoutLaunch.fromJson(response);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<Map<String, dynamic>> specialOfferResult(String orderId) =>
      _client.get<Map<String, dynamic>>(
        '/special-offers/orders/${Uri.encodeComponent(orderId)}/result',
      );

  Future<Map<String, dynamic>> recheckSpecialOffer(
    String orderId,
    int revision,
  ) => _client.post<Map<String, dynamic>>(
    '/special-offers/orders/${Uri.encodeComponent(orderId)}/recheck',
    body: {'revision': revision},
  );

  void _ensurePurchasesEnabled() {
    if (_purchasesEnabled) return;
    throw ConfigurationFailure(
      message: 'Betalningar är inte tillgängliga i betaversionen.',
      code: 'beta_purchases_disabled',
    );
  }
}

String? _extractErrorDetail(dynamic payload) {
  if (payload is Map) {
    final detail = payload['detail'];
    if (detail is String && detail.trim().isNotEmpty) {
      final code = detail.trim();
      if (code == 'unsupported_checkout_type' || code == 'stripe_unavailable') {
        return code;
      }
    }
  }
  return null;
}

final checkoutApiProvider = Provider<CheckoutApi>((ref) {
  final client = ref.watch(apiClientProvider);
  final config = ref.watch(appConfigProvider);
  return CheckoutApi(
    client,
    purchasesEnabled: config.stripePurchaseInitiationEnabled,
    marketingSignalSource: () =>
        ref.read(consentServiceProvider.notifier).marketingSignal(),
  );
});
