import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/account_deletion/data/account_deletion_repository.dart';

void main() {
  test(
    'execute sends reauthentication only to the account deletion route',
    () async {
      final harness = await _Harness.create(
        handler: (options) => _jsonResponse(
          statusCode: 200,
          body: {
            'status': 'completed',
            'request_id': 'request',
            'target_user_id': 'subject',
            'clear_auth': true,
            'route': 'landing',
            'replay': false,
          },
        ),
      );
      await AccountDeletionRepository(harness.client).execute(
        preflightDigest: _digest('a'),
        premiumAccessRelinquishAcknowledged: false,
        password: 'local-test-password',
      );
      final requests = harness.adapter.requestsFor(
        ApiPaths.accountDeletionExecute,
      );
      expect(requests, hasLength(1));
      expect((requests.single.data as Map)['password'], 'local-test-password');
    },
  );

  test('preflight posts to canonical self-service preflight route', () async {
    final digest = _digest('a');
    final harness = await _Harness.create(
      handler: (options) {
        if (options.path == ApiPaths.accountDeletionPreflight &&
            options.method.toUpperCase() == 'POST') {
          return _jsonResponse(
            statusCode: 200,
            body: {
              'status': 'blocked',
              'can_execute': false,
              'request_id': null,
              'preflight_digest': digest,
              'generated_at': '2026-05-19T08:00:00Z',
              'subject_state': 'active',
              'blockers': [
                {
                  'code': 'membership_active',
                  'surface': 'membership',
                  'severity': 'blocking',
                  'row_count': 1,
                  'authority': 'backend_projection',
                  'resolution': 'support_review',
                  'message':
                      'Du har ett aktivt medlemskap. Avsluta medlemskapet först.',
                },
              ],
              'hard_blockers': [
                {
                  'code': 'membership_active',
                  'surface': 'membership',
                  'severity': 'blocking',
                  'row_count': 1,
                  'authority': 'backend_projection',
                  'resolution': 'support_review',
                  'message':
                      'Du har ett aktivt medlemskap. Avsluta medlemskapet först.',
                },
              ],
              'temporary_blockers': const [],
              'archival_notices': [
                {
                  'code': 'billing_history_retained_legal_notice',
                  'surface': 'commerce_retention',
                  'severity': 'notice',
                  'row_count': null,
                  'authority': 'commerce_membership_contract',
                  'resolution': 'retained_as_legal_accounting_evidence',
                  'message':
                      'Kvitton och betalningshistorik sparas enligt lag och blockerar inte raderingen.',
                },
              ],
              'informational_notices': const [],
              'requires_premium_access_relinquish_acknowledgement': false,
              'dependency_summary': const [],
              'stop_conditions': const [],
              'execution_enabled': false,
              'execution_blockers': ['executor_disabled'],
            },
          );
        }
        return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
      },
    );
    final repository = AccountDeletionRepository(harness.client);

    final preflight = await repository.preflight();

    expect(preflight.status, AccountDeletionPreflightStatus.blocked);
    expect(preflight.canExecute, isFalse);
    expect(preflight.preflightDigest, digest);
    expect(preflight.blockers.single.code, 'membership_active');
    expect(
      preflight.hardBlockers.single.message,
      contains('aktivt medlemskap'),
    );
    expect(preflight.archivalNotices.single.severity, 'notice');
    expect(preflight.requiresPremiumAccessRelinquishAcknowledgement, isFalse);
    expect(preflight.executionBlockers, ['executor_disabled']);
    final requests = harness.adapter.requestsFor(
      ApiPaths.accountDeletionPreflight,
    );
    expect(requests, hasLength(1));
    expect(requests.single.method, 'POST');
    expect(requests.single.data, isNull);
  });

  test('a refused execute surfaces the backend explanation in Swedish', () async {
    const explanation =
        'Prenumerationen kunde inte avslutas hos betalleverantören, så kontot är oförändrat. Försök igen om en stund eller avsluta prenumerationen under Medlemskap först.';
    final harness = await _Harness.create(
      handler: (options) => _jsonResponse(
        statusCode: 409,
        body: {
          'detail': {
            'code': 'stripe_subscription_cancellation_failed',
            'message': explanation,
            'provider_detail': 'Stripe-fel vid avbokningsintention',
          },
        },
      ),
    );
    final repository = AccountDeletionRepository(harness.client);

    await expectLater(
      repository.execute(
        preflightDigest: _digest('c'),
        premiumAccessRelinquishAcknowledged: true,
      ),
      throwsA(
        isA<AppFailure>()
            .having((f) => f.message, 'message', explanation)
            .having(
              (f) => f.code,
              'code',
              'stripe_subscription_cancellation_failed',
            ),
      ),
    );
  });

  test(
    'a refused execute without an explanation keeps the generic mapping',
    () async {
      final harness = await _Harness.create(
        handler: (options) => _jsonResponse(
          statusCode: 409,
          body: {
            'detail': {'code': 'preflight_digest_mismatch'},
          },
        ),
      );
      final repository = AccountDeletionRepository(harness.client);

      await expectLater(
        repository.execute(
          preflightDigest: _digest('d'),
          premiumAccessRelinquishAcknowledged: false,
        ),
        throwsA(
          isA<AppFailure>()
              .having((f) => f.code, 'code', 'preflight_digest_mismatch')
              .having(
                (f) => f.message,
                'message',
                isNot(contains('preflight_digest_mismatch')),
              ),
        ),
      );
    },
  );

  test(
    'execute posts digest plus premium relinquish acknowledgement',
    () async {
      final digest = _digest('b');
      final harness = await _Harness.create(
        handler: (options) {
          if (options.path == ApiPaths.accountDeletionExecute &&
              options.method.toUpperCase() == 'POST') {
            return _jsonResponse(
              statusCode: 200,
              body: {
                'status': 'completed',
                'request_id': '11111111-1111-1111-1111-111111111111',
                'target_user_id': '22222222-2222-2222-2222-222222222222',
                'preflight_digest': digest,
                'clear_auth': true,
                'route': 'landing',
                'replay': true,
                'lifecycle_status': 'completed',
                'request_status': 'executing',
                'request_status_drift': true,
                'subject_state': 'tombstoned',
                'failure_reasons': const [],
                'lifecycle_events': ['completed'],
                'mutations_performed': const [],
                'deletes_performed': false,
                'storage_removal_performed': false,
                'media_lifecycle_cleanup_requested': false,
                'provider_auth_action': 'disabled',
                'verification': {
                  'subject_tombstoned': true,
                  'profile_anonymized': true,
                  'active_refresh_tokens': 0,
                  'active_user_devices': 0,
                  'profile_media_placements': 0,
                  'pending_notification_deliveries': 0,
                  'pending_push_device_deliveries': 0,
                  'media_assets_preserved': true,
                  'storage_references_preserved': true,
                  'auth_events_preserved': true,
                  'media_pipeline_events_preserved': true,
                  'provider_auth_disabled': true,
                  'provider_auth_verified': true,
                  'verified': true,
                  'failures': const [],
                },
              },
            );
          }
          return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
        },
      );
      final repository = AccountDeletionRepository(harness.client);

      final result = await repository.execute(
        preflightDigest: digest,
        premiumAccessRelinquishAcknowledged: true,
      );

      expect(result.status, AccountDeletionResultStatus.completed);
      expect(result.clearAuth, isTrue);
      expect(result.route, 'landing');
      expect(result.replay, isTrue);
      expect(result.isCompleted, isTrue);
      final requests = harness.adapter.requestsFor(
        ApiPaths.accountDeletionExecute,
      );
      expect(requests, hasLength(1));
      expect(requests.single.method, 'POST');
      expect(requests.single.data, {
        'preflight_digest': digest,
        'premium_access_relinquish_acknowledged': true,
      });
    },
  );
}

class _Harness {
  _Harness({required this.client, required this.adapter});

  final ApiClient client;
  final _RecordingAdapter adapter;

  static Future<_Harness> create({
    required ResponseBody Function(RequestOptions options) handler,
  }) async {
    final storage = _MemoryFlutterSecureStorage();
    final tokens = TokenStorage(storage: storage);
    await tokens.saveTokens(
      accessToken: _jwtWithExpSeconds(4102444800),
      refreshToken: 'rt-1',
    );

    final client = ApiClient(
      baseUrl: 'http://127.0.0.1:1',
      tokenStorage: tokens,
    );
    final adapter = _RecordingAdapter(handler);
    client.raw.httpClientAdapter = adapter;
    return _Harness(client: client, adapter: adapter);
  }
}

ResponseBody _jsonResponse({
  required int statusCode,
  required Map<String, Object?> body,
}) {
  return ResponseBody.fromString(
    json.encode(body),
    statusCode,
    headers: {
      Headers.contentTypeHeader: [Headers.jsonContentType],
    },
  );
}

String _digest(String char) => List<String>.filled(64, char).join();

String _jwtWithExpSeconds(int expSeconds) {
  final header = base64Url.encode(utf8.encode(json.encode({'alg': 'HS256'})));
  final payload = base64Url.encode(
    utf8.encode(json.encode({'exp': expSeconds})),
  );
  return '$header.$payload.signature';
}

class _RecordingAdapter implements HttpClientAdapter {
  _RecordingAdapter(this._handler);

  final ResponseBody Function(RequestOptions options) _handler;
  final List<_RecordedRequest> _requests = <_RecordedRequest>[];

  List<_RecordedRequest> requestsFor(String path) => _requests
      .where((request) => request.path == path)
      .toList(growable: false);

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    _requests.add(
      _RecordedRequest(
        path: options.path,
        method: options.method.toUpperCase(),
        data: options.data,
      ),
    );
    return _handler(options);
  }
}

class _RecordedRequest {
  const _RecordedRequest({
    required this.path,
    required this.method,
    required this.data,
  });

  final String path;
  final String method;
  final Object? data;
}

class _MemoryFlutterSecureStorage extends FlutterSecureStorage {
  final Map<String, String> _values = <String, String>{};

  @override
  Future<void> delete({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    _values.remove(key);
  }

  @override
  Future<void> deleteAll({
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    _values.clear();
  }

  @override
  Future<Map<String, String>> readAll({
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    return Map<String, String>.from(_values);
  }

  @override
  Future<String?> read({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    return _values[key];
  }

  @override
  Future<void> write({
    required String key,
    required String? value,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    if (value == null) {
      _values.remove(key);
      return;
    }
    _values[key] = value;
  }
}
