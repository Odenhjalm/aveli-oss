final class AppleFailureClusterType {
  const AppleFailureClusterType._();

  static const jwsMissing = 'JWS_MISSING';
  static const appleRejected = 'APPLE_REJECTED';
  static const networkFailure = 'NETWORK_FAILURE';
  static const validationMismatch = 'VALIDATION_MISMATCH';
  static const unknownEdgeCase = 'UNKNOWN_EDGE_CASE';
}

String classifyAppleFailureCluster({
  required String? stage,
  required String? reasonClass,
  required int? httpStatusCode,
  required String? environment,
  required bool? hasJws,
  required bool? hasTransactionId,
}) {
  final normalizedReason = _normalize(reasonClass);
  final normalizedStage = _normalize(stage);
  final normalizedEnvironment = _normalize(environment);
  final statusCode = httpStatusCode ?? 0;

  if (normalizedReason == 'jws_missing') {
    return AppleFailureClusterType.jwsMissing;
  }
  if (_networkFailureReasons.contains(normalizedReason) ||
      statusCode == 503 ||
      statusCode == 504) {
    return AppleFailureClusterType.networkFailure;
  }
  if (_validationMismatchReasons.contains(normalizedReason) ||
      statusCode == 409 ||
      hasTransactionId == false) {
    return AppleFailureClusterType.validationMismatch;
  }
  if (_appleRejectedReasons.contains(normalizedReason) ||
      (statusCode == 422 && hasJws == true)) {
    return AppleFailureClusterType.appleRejected;
  }
  if (hasJws == false) {
    return AppleFailureClusterType.jwsMissing;
  }
  if ((normalizedStage == 'failed' || normalizedStage == 'verify_failure') &&
      normalizedEnvironment.isEmpty) {
    return AppleFailureClusterType.unknownEdgeCase;
  }
  return AppleFailureClusterType.unknownEdgeCase;
}

const _appleRejectedReasons = <String>{
  'apple_response_failed',
  'jws_parse_failed',
  'verification_failed',
};

const _networkFailureReasons = <String>{
  'configuration_missing',
  'network_failure',
  'provider_disabled',
};

const _validationMismatchReasons = <String>{
  'account_binding_mismatch',
  'mapping_missing',
  'settlement_failed',
  'transaction_mismatch',
  'validation_rejected',
};

String _normalize(String? value) => (value ?? '').trim().toLowerCase();
