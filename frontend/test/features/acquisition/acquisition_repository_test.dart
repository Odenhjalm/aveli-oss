import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/features/acquisition/data/acquisition_repository.dart';

class _FakeTokenStorage implements TokenStorage {
  @override
  Future<void> clear({int? expectedSessionRevision}) async {}

  @override
  Future<String?> readAccessToken() async => null;

  @override
  Future<String?> readRefreshToken() async => null;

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
  test('createIntent sends opaque offer link token when provided', () async {
    final requests = <RequestOptions>[];
    final client = ApiClient(
      baseUrl: 'https://api.test',
      tokenStorage: _FakeTokenStorage(),
    );
    client.raw.httpClientAdapter = _RecordingAdapter((options) async {
      requests.add(options);
      return ResponseBody.fromString(
        jsonEncode({
          'acquisition_intent_id': 'intent-id',
          'acquisition_intent_token': 'intent-token',
          'status': 'created',
          'destination_path': '/offers/offer-id',
          'expires_at': '2026-06-30T00:00:00Z',
        }),
        201,
        headers: {
          Headers.contentTypeHeader: ['application/json'],
        },
      );
    });

    final launch = await AcquisitionRepository(client: client).createIntent(
      offerId: 'offer-id',
      packageId: 'offer-id',
      offerLinkToken: 'opaque-share-token',
      originatingPath: '/offers/offer-id',
      destinationPath: '/offers/offer-id',
    );

    expect(launch.id, 'intent-id');
    expect(requests, hasLength(1));
    final request = requests.single;
    expect(request.method, 'POST');
    expect(request.path, ApiPaths.acquisitionIntents);
    expect(request.data, {
      'offer_id': 'offer-id',
      'package_id': 'offer-id',
      'offer_link_token': 'opaque-share-token',
      'originating_path': '/offers/offer-id',
      'destination_path': '/offers/offer-id',
    });
  });

  test('createIntent omits absent offer link and attribution fields', () async {
    final requests = <RequestOptions>[];
    final client = ApiClient(
      baseUrl: 'https://api.test',
      tokenStorage: _FakeTokenStorage(),
    );
    client.raw.httpClientAdapter = _RecordingAdapter((options) async {
      requests.add(options);
      return ResponseBody.fromString(
        jsonEncode({
          'acquisition_intent_id': 'intent-id',
          'acquisition_intent_token': 'intent-token',
          'status': 'created',
          'destination_path': '/journey',
          'expires_at': '2026-06-30T00:00:00Z',
        }),
        201,
        headers: {
          Headers.contentTypeHeader: ['application/json'],
        },
      );
    });

    await AcquisitionRepository(
      client: client,
    ).createIntent(destinationPath: '/journey');

    expect(requests.single.data, {'destination_path': '/journey'});
  });
}
