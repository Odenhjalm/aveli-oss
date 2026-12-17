import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/features/payments/data/billing_api.dart';

class _FakeTokenStorage implements TokenStorage {
  @override
  Future<void> clear({int? expectedSessionRevision}) async {}

  @override
  Future<String?> readAccessToken() async => 'access-token';

  @override
  Future<String?> readRefreshToken() async => 'refresh-token';

  @override
  Future<void> saveTokens({
    required String accessToken,
    required String refreshToken,
    bool Function()? shouldAcceptSession,
    int? expectedSessionRevision,
  }) async {}

  @override
  Future<void> updateAccessToken(String accessToken) async {}
}

class _RecordingAdapter implements HttpClientAdapter {
  _RecordingAdapter(this._handler);

  final Future<ResponseBody> Function(RequestOptions options) _handler;

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future? cancelFuture,
  ) {
    return _handler(options);
  }
}

void main() {
  test(
    'cancelSubscription posts empty body to canonical backend endpoint',
    () async {
      final requests = <RequestOptions>[];
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: _FakeTokenStorage(),
      );
      client.raw.httpClientAdapter = _RecordingAdapter((options) async {
        requests.add(options);
        return ResponseBody.fromString(
          jsonEncode({
            'ok': true,
            'provider': 'stripe',
            'subscription_id': 'sub_test',
            'cancel_at_period_end': true,
            'current_period_end': '2026-06-01T00:00:00Z',
            'no_op': true,
            'no_op_reason': 'stripe_subscription_already_canceling',
            'provider_mutation_performed': false,
            'message': 'Begäran registrerades.',
          }),
          202,
          headers: {
            Headers.contentTypeHeader: ['application/json'],
          },
        );
      });

      final result = await BillingApi(client).cancelSubscription();

      expect(requests, hasLength(1));
      final request = requests.single;
      expect(request.method, 'POST');
      expect(request.path, ApiPaths.billingCancelSubscriptionIntent);
      expect(request.data, isA<Map<String, dynamic>>());
      expect(request.data as Map<String, dynamic>, isEmpty);
      expect(request.headers['Authorization'], 'Bearer access-token');
      expect(result.provider, 'stripe');
      expect(result.subscriptionId, 'sub_test');
      expect(result.cancelAtPeriodEnd, isTrue);
      expect(result.currentPeriodEnd, DateTime.utc(2026, 6, 1));
      expect(result.noOp, isTrue);
      expect(result.noOpReason, 'stripe_subscription_already_canceling');
      expect(result.providerMutationPerformed, isFalse);
      expect(result.isStripePeriodEndIntent, isTrue);
    },
  );

  test('cancel result fallback message is user-facing', () {
    final result = SubscriptionCancelResult.fromJson(const {
      'ok': true,
      'provider': 'stripe',
      'cancel_at_period_end': true,
    });

    expect(
      result.message,
      'Avslutningen är mottagen. Medlemsstatusen uppdateras automatiskt.',
    );
    expect(result.message.toLowerCase(), isNot(contains('webhook')));
    expect(result.message.toLowerCase(), isNot(contains('provider')));
    expect(result.message.toLowerCase(), isNot(contains('backend')));
  });
}
