import 'package:flutter/foundation.dart';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/observability/aveli_observability.dart';

const nativeAppleVerifyFlowIdHeader = 'X-Aveli-Apple-Verify-Flow-ID';
const nativeAppleVerifyStageHeader = 'X-Aveli-Apple-Verify-Stage';
const nativeAppleVerifyDetailHeader = 'X-Aveli-Apple-Verify-Detail';

enum NativePaymentPlatform {
  ios('ios'),
  android('android');

  const NativePaymentPlatform(this.value);

  final String value;
}

enum NativeApplePurchaseEventType {
  purchase('purchase'),
  restore('restore');

  const NativeApplePurchaseEventType(this.value);

  final String value;
}

@immutable
class NativePurchasePrepareRequest {
  const NativePurchasePrepareRequest._({
    required this.platform,
    this.courseId,
    this.membershipInterval,
  });

  factory NativePurchasePrepareRequest.course({
    required String courseId,
    required NativePaymentPlatform platform,
  }) {
    final normalized = courseId.trim();
    if (normalized.isEmpty) {
      throw UnexpectedFailure(message: 'Kurs saknas for kop.');
    }
    return NativePurchasePrepareRequest._(
      platform: platform,
      courseId: normalized,
    );
  }

  factory NativePurchasePrepareRequest.membership({
    required String interval,
    required NativePaymentPlatform platform,
  }) {
    final normalized = interval.trim();
    if (normalized.isEmpty) {
      throw UnexpectedFailure(message: 'Medlemskapsperiod saknas for kop.');
    }
    return NativePurchasePrepareRequest._(
      platform: platform,
      membershipInterval: normalized,
    );
  }

  final NativePaymentPlatform platform;
  final String? courseId;
  final String? membershipInterval;

  Map<String, dynamic> toJson() {
    return {
      if (courseId != null) 'course_id': courseId,
      if (membershipInterval != null) 'membership_interval': membershipInterval,
      'platform': platform.value,
    };
  }
}

@immutable
class NativePurchasePrepareResponse {
  const NativePurchasePrepareResponse({
    required this.productKey,
    required this.providerProductId,
    this.appAccountToken,
    this.obfuscatedExternalAccountId,
    this.purchaseContextId,
  });

  final String productKey;
  final String providerProductId;
  final String? appAccountToken;
  final String? obfuscatedExternalAccountId;
  final String? purchaseContextId;

  factory NativePurchasePrepareResponse.fromJson(Map<String, dynamic> payload) {
    final productKey = _requiredString(payload, 'product_key');
    final providerProductId = _requiredString(payload, 'provider_product_id');
    return NativePurchasePrepareResponse(
      productKey: productKey,
      providerProductId: providerProductId,
      appAccountToken: _optionalString(payload, 'app_account_token'),
      obfuscatedExternalAccountId: _optionalString(
        payload,
        'obfuscated_external_account_id',
      ),
      purchaseContextId: _optionalString(payload, 'purchase_context_id'),
    );
  }
}

@immutable
class NativeApplePurchaseEvidence {
  NativeApplePurchaseEvidence({
    required this.eventType,
    this.flowId,
    this.productId,
    this.appAccountToken,
    this.rawPayloadReference,
    this.transactionId,
    this.originalTransactionId,
    this.signedTransactionJws,
    this.receiptData,
  }) {
    if (signedTransactionJws == null && receiptData == null) {
      throw ArgumentError('signedTransactionJws or receiptData is required');
    }
    final normalizedFlowId = flowId?.trim();
    if (normalizedFlowId != null &&
        normalizedFlowId.isNotEmpty &&
        !_isUuidV4(normalizedFlowId)) {
      throw ArgumentError.value(flowId, 'flowId', 'must be a UUID v4');
    }
    if (signedTransactionJws == null) {
      final missingLegacyFields = <String>[
        if (_blank(productId)) 'productId',
        if (_blank(transactionId)) 'transactionId',
        if (_blank(appAccountToken)) 'appAccountToken',
        if (_blank(rawPayloadReference)) 'rawPayloadReference',
      ];
      if (missingLegacyFields.isNotEmpty) {
        throw ArgumentError(
          '${missingLegacyFields.join(', ')} required for receiptData evidence',
        );
      }
    }
  }

  final String? flowId;
  final String? productId;
  final String? transactionId;
  final String? originalTransactionId;
  final String? appAccountToken;
  final String? signedTransactionJws;
  final String? receiptData;
  final String? rawPayloadReference;
  final NativeApplePurchaseEventType eventType;

  Map<String, dynamic> toJson() {
    final normalizedFlowId = _payloadString(flowId);
    final normalizedProductId = _payloadString(productId);
    final normalizedTransactionId = _payloadString(transactionId);
    final normalizedOriginalTransactionId = _payloadString(
      originalTransactionId,
    );
    final normalizedAppAccountToken = _payloadString(appAccountToken);
    final normalizedSignedTransactionJws = _payloadString(signedTransactionJws);
    final normalizedReceiptData = _payloadString(receiptData);
    final normalizedRawPayloadReference = _payloadString(rawPayloadReference);
    return {
      if (normalizedFlowId != null) 'flow_id': normalizedFlowId,
      if (normalizedProductId != null) 'product_id': normalizedProductId,
      if (normalizedTransactionId != null)
        'transaction_id': normalizedTransactionId,
      if (normalizedOriginalTransactionId != null)
        'original_transaction_id': normalizedOriginalTransactionId,
      if (normalizedAppAccountToken != null)
        'app_account_token': normalizedAppAccountToken,
      if (normalizedSignedTransactionJws != null)
        'signed_transaction_jws': normalizedSignedTransactionJws,
      if (normalizedReceiptData != null) 'receipt_data': normalizedReceiptData,
      if (normalizedRawPayloadReference != null)
        'raw_payload_reference': normalizedRawPayloadReference,
      'event_type': eventType.value,
    };
  }
}

@immutable
class NativePurchaseVerificationResponse {
  const NativePurchaseVerificationResponse({
    required this.provider,
    required this.status,
    required this.detail,
    required this.settleable,
    this.membershipId,
    this.orderId,
    this.paymentId,
    this.introEnrollmentCount,
  });

  final String provider;
  final String status;
  final String detail;
  final bool settleable;
  final String? membershipId;
  final String? orderId;
  final String? paymentId;
  final int? introEnrollmentCount;

  bool get accepted => status == 'settled' || status == 'replayed';

  factory NativePurchaseVerificationResponse.fromJson(
    Map<String, dynamic> payload,
  ) {
    return NativePurchaseVerificationResponse(
      provider: _requiredString(payload, 'provider'),
      status: _requiredString(payload, 'status'),
      detail: _requiredString(payload, 'detail'),
      settleable: payload['settleable'] == true,
      membershipId: _optionalString(payload, 'membership_id'),
      orderId: _optionalString(payload, 'order_id'),
      paymentId: _optionalString(payload, 'payment_id'),
      introEnrollmentCount: payload['intro_enrollment_count'] is int
          ? payload['intro_enrollment_count'] as int
          : null,
    );
  }
}

@immutable
class NativeAppleVerifyFailureDiagnostics {
  const NativeAppleVerifyFailureDiagnostics({
    this.httpStatusCode,
    this.detail,
    this.flowId,
    this.verificationStage,
    this.requestId,
  });

  final int? httpStatusCode;
  final String? detail;
  final String? flowId;
  final String? verificationStage;
  final String? requestId;

  bool get hasEvidence =>
      httpStatusCode != null ||
      detail != null ||
      flowId != null ||
      verificationStage != null ||
      requestId != null;
}

abstract interface class NativePurchasePrepareClient {
  Future<NativePurchasePrepareResponse> preparePurchase(
    NativePurchasePrepareRequest request,
  );
}

abstract interface class NativeApplePurchaseVerificationClient {
  Future<NativePurchaseVerificationResponse> verifyApplePurchase(
    NativeApplePurchaseEvidence evidence,
  );
}

class NativePaymentApi
    implements
        NativePurchasePrepareClient,
        NativeApplePurchaseVerificationClient {
  NativePaymentApi(this._client, {bool purchasesEnabled = true})
    : _purchasesEnabled = purchasesEnabled;

  final ApiClient _client;
  final bool _purchasesEnabled;

  @override
  Future<NativePurchasePrepareResponse> preparePurchase(
    NativePurchasePrepareRequest request,
  ) async {
    if (!_purchasesEnabled) {
      throw ConfigurationFailure(
        message: 'Betalningar är inte tillgängliga i betaversionen.',
        code: 'beta_purchases_disabled',
      );
    }
    try {
      final response = await _client.post<Map<String, dynamic>>(
        ApiPaths.nativePaymentsPrepare,
        body: request.toJson(),
      );
      return NativePurchasePrepareResponse.fromJson(response);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<NativePurchasePrepareResponse> prepareMembershipPurchase({
    required String interval,
    required NativePaymentPlatform platform,
  }) {
    return preparePurchase(
      NativePurchasePrepareRequest.membership(
        interval: interval,
        platform: platform,
      ),
    );
  }

  @override
  Future<NativePurchaseVerificationResponse> verifyApplePurchase(
    NativeApplePurchaseEvidence evidence,
  ) async {
    if (!_purchasesEnabled) {
      throw ConfigurationFailure(
        message: 'Betalningar är inte tillgängliga i betaversionen.',
        code: 'beta_purchases_disabled',
      );
    }
    try {
      final response = await _client.post<Map<String, dynamic>>(
        ApiPaths.nativePaymentsAppleVerify,
        body: evidence.toJson(),
      );
      return NativePurchaseVerificationResponse.fromJson(response);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }
}

NativeAppleVerifyFailureDiagnostics? nativeAppleVerifyFailureDiagnosticsFrom(
  Object error,
) {
  final dioError = _dioExceptionFrom(error);
  if (dioError == null) return null;
  final response = dioError.response;
  final data = response?.data;
  final diagnostics = NativeAppleVerifyFailureDiagnostics(
    httpStatusCode: response?.statusCode,
    detail: _safeDiagnosticDetail(
      _extractErrorDetail(data) ??
          response?.headers.value(nativeAppleVerifyDetailHeader),
    ),
    flowId: _safeDiagnosticIdentifier(
      response?.headers.value(nativeAppleVerifyFlowIdHeader) ??
          _extractErrorField(data, const ['flow_id', 'flowId']),
    ),
    verificationStage: _safeDiagnosticIdentifier(
      response?.headers.value(nativeAppleVerifyStageHeader) ??
          _extractErrorField(data, const [
            'verification_stage',
            'stage',
            'verificationStage',
          ]),
    ),
    requestId: _safeDiagnosticIdentifier(
      response?.headers.value(AveliObservability.requestIdHeader),
    ),
  );
  return diagnostics.hasEvidence ? diagnostics : null;
}

DioException? _dioExceptionFrom(Object error) {
  if (error is DioException) return error;
  if (error is AppFailure && error.original is DioException) {
    return error.original as DioException;
  }
  return null;
}

String? _extractErrorDetail(Object? data) {
  if (data is String && data.trim().isNotEmpty) return data.trim();
  if (data is Map) {
    final nestedDetail = data['detail'];
    if (nestedDetail is Map) {
      final nested = _extractErrorDetail(nestedDetail);
      if (nested != null) return nested;
    }
    for (final key in ['detail', 'error_code', 'code', 'message']) {
      final value = data[key];
      if (value is String && value.trim().isNotEmpty) {
        return value.trim();
      }
    }
  }
  return null;
}

String? _extractErrorField(Object? data, List<String> keys) {
  if (data is Map) {
    for (final key in keys) {
      final value = data[key];
      if (value is String && value.trim().isNotEmpty) {
        return value.trim();
      }
    }
    final nestedDetail = data['detail'];
    if (nestedDetail is Map) {
      return _extractErrorField(nestedDetail, keys);
    }
  }
  return null;
}

String? _safeDiagnosticDetail(String? value) {
  final normalized = value?.trim();
  if (normalized == null || normalized.isEmpty) return null;
  if (RegExp(
    r'^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$',
  ).hasMatch(normalized)) {
    return 'redacted_signed_payload';
  }
  if (normalized.contains('@')) return 'redacted_unsafe_detail';
  final safeCharacters = RegExp(r'^[A-Za-z0-9_.: -]+$');
  if (!safeCharacters.hasMatch(normalized)) return 'redacted_unsafe_detail';
  return normalized.length <= 160 ? normalized : normalized.substring(0, 160);
}

String? _safeDiagnosticIdentifier(String? value) {
  final normalized = value?.trim();
  if (normalized == null || normalized.isEmpty || normalized.length > 128) {
    return null;
  }
  return RegExp(r'^[A-Za-z0-9_.-]+$').hasMatch(normalized) ? normalized : null;
}

bool _blank(String? value) => value == null || value.trim().isEmpty;

bool _isUuidV4(String value) {
  return RegExp(
    r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-4[0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$',
  ).hasMatch(value.trim());
}

String? _payloadString(String? value) {
  final normalized = value?.trim();
  if (normalized == null || normalized.isEmpty) return null;
  return normalized;
}

String _requiredString(Map<String, dynamic> payload, String key) {
  final value = payload[key];
  if (value is String && value.trim().isNotEmpty) {
    return value.trim();
  }
  throw UnexpectedFailure(message: 'Betalningsforberedelsen saknar $key.');
}

String? _optionalString(Map<String, dynamic> payload, String key) {
  final value = payload[key];
  if (value is String && value.trim().isNotEmpty) {
    return value.trim();
  }
  return null;
}

final nativePaymentApiProvider = Provider<NativePaymentApi>((ref) {
  final client = ref.watch(apiClientProvider);
  final config = ref.watch(appConfigProvider);
  return NativePaymentApi(client, purchasesEnabled: config.purchasesEnabled);
});
