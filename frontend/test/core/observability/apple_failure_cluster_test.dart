import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/observability/apple_failure_cluster.dart';

void main() {
  test('classifies Apple IAP failure clusters deterministically', () {
    expect(
      classifyAppleFailureCluster(
        stage: 'FAILED',
        reasonClass: 'jws_missing',
        httpStatusCode: 422,
        environment: 'sandbox',
        hasJws: false,
        hasTransactionId: true,
      ),
      AppleFailureClusterType.jwsMissing,
    );
    expect(
      classifyAppleFailureCluster(
        stage: 'FAILED',
        reasonClass: 'apple_response_failed',
        httpStatusCode: 422,
        environment: 'sandbox',
        hasJws: true,
        hasTransactionId: true,
      ),
      AppleFailureClusterType.appleRejected,
    );
    expect(
      classifyAppleFailureCluster(
        stage: 'FAILED',
        reasonClass: 'mapping_missing',
        httpStatusCode: 409,
        environment: 'sandbox',
        hasJws: true,
        hasTransactionId: true,
      ),
      AppleFailureClusterType.validationMismatch,
    );
    expect(
      classifyAppleFailureCluster(
        stage: 'FAILED',
        reasonClass: 'provider_disabled',
        httpStatusCode: 503,
        environment: 'sandbox',
        hasJws: false,
        hasTransactionId: false,
      ),
      AppleFailureClusterType.networkFailure,
    );
  });
}
