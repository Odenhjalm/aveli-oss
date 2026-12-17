import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/features/classrooms/data/live_classroom_transport_authority_repository.dart';

class _TestTokenStorage extends TokenStorage {
  const _TestTokenStorage() : super();

  @override
  Future<String?> readAccessToken() async => 'access';

  @override
  Future<String?> readRefreshToken() async => 'refresh';

  @override
  Future<void> clear({int? expectedSessionRevision}) async {}

  @override
  Future<void> saveTokens({
    required String accessToken,
    required String refreshToken,
    bool Function()? shouldAcceptSession,
    int? expectedSessionRevision,
  }) async {}
}

class _StubAdapter implements HttpClientAdapter {
  _StubAdapter(this._handler);

  final Future<ResponseBody> Function(RequestOptions options) _handler;

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future<void>? cancelFuture,
  ) {
    return _handler(options);
  }
}

void main() {
  group('LiveClassroomTransportCredentials', () {
    test('parses backend-issued transport authority', () {
      final now = DateTime.utc(2026, 7, 3, 12);

      final credentials = LiveClassroomTransportCredentials.fromJson(
        _authorityJson(expiresAt: now.add(const Duration(minutes: 10))),
        now: now,
      );

      expect(credentials.endpoint, 'wss://livekit.test');
      expect(credentials.authorization, 'provider-token');
      expect(credentials.role, LiveClassroomTransportAuthorityRole.host);
      expect(credentials.isExpired(now), false);
    });

    test('fails closed for expired authority', () {
      final now = DateTime.utc(2026, 7, 3, 12);

      expect(
        () => LiveClassroomTransportCredentials.fromJson(
          _authorityJson(expiresAt: now.subtract(const Duration(seconds: 1))),
          now: now,
        ),
        throwsA(
          isA<LiveClassroomTransportAuthorityException>().having(
            (error) => error.reasonCode,
            'reasonCode',
            'live_classroom_transport.authority_expired',
          ),
        ),
      );
    });

    test('fails closed for non-provider transport payload', () {
      final now = DateTime.utc(2026, 7, 3, 12);
      final json = _authorityJson(
        expiresAt: now.add(const Duration(minutes: 5)),
      )..['provider'] = 'other';

      expect(
        () => LiveClassroomTransportCredentials.fromJson(json, now: now),
        throwsA(
          isA<LiveClassroomTransportAuthorityException>().having(
            (error) => error.reasonCode,
            'reasonCode',
            'live_classroom_transport.invalid_authority',
          ),
        ),
      );
    });
  });

  group('LiveClassroomTransportAuthorityRepository', () {
    test(
      'requests backend authority from the canonical token endpoint',
      () async {
        final client = ApiClient(
          baseUrl: 'http://localhost',
          tokenStorage: const _TestTokenStorage(),
        );
        RequestOptions? capturedOptions;
        client.raw.httpClientAdapter = _StubAdapter((options) async {
          capturedOptions = options;
          return ResponseBody.fromString(
            jsonEncode(
              _authorityJson(
                expiresAt: DateTime.now().toUtc().add(
                  const Duration(minutes: 10),
                ),
              ),
            ),
            200,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        });
        final repository = LiveClassroomTransportAuthorityRepository(client);

        final credentials = await repository.requestTransportAuthority(
          ' classroom 1 ',
        );

        expect(capturedOptions?.method, 'POST');
        expect(capturedOptions?.path, '/classrooms/classroom%201/live/token');
        expect(capturedOptions?.data, const <String, Object?>{});
        expect(credentials.endpoint, 'wss://livekit.test');
        expect(credentials.authorization, 'provider-token');
      },
    );

    for (final refusal in <({String name, Object body, String reason})>[
      for (final detail in {
        'provider_room_mapping_missing':
            liveClassroomTransportLiveNotReadyReason,
        'live_lifecycle_not_token_eligible':
            liveClassroomTransportLiveNotReadyReason,
        'live_lifecycle_terminal_not_token_eligible':
            liveClassroomTransportLiveEndedReason,
        'live_lifecycle_closing_not_token_eligible':
            liveClassroomTransportLiveClosingReason,
        'free_live_lesson_upgrade_required':
            liveClassroomTransportUpgradeRequiredReason,
        'provider_token_denied': 'live_classroom_transport.authority_denied',
        'gathering_audience_not_eligible':
            'live_classroom_transport.authority_denied',
        'canonical_app_entry_required':
            'live_classroom_transport.authority_denied',
        'unknown_token_refusal': 'live_classroom_transport.authority_denied',
      }.entries)
        (name: detail.key, body: {'detail': detail.key}, reason: detail.value),
      (
        name: 'structured detail',
        body: {
          'detail': {'code': 'provider_token_denied'},
        },
        reason: 'live_classroom_transport.authority_denied',
      ),
      (
        name: 'missing detail',
        body: <String, Object?>{},
        reason: 'live_classroom_transport.authority_denied',
      ),
      (
        name: 'non-map response',
        body: 'Forbidden',
        reason: 'live_classroom_transport.authority_denied',
      ),
    ]) {
      test(
        'keeps token 403 local with its typed reason: ${refusal.name}',
        () async {
          final observer = AuthHttpObserver();
          addTearDown(observer.dispose);
          final events = <AuthHttpEvent>[];
          final subscription = observer.events.listen(events.add);
          addTearDown(subscription.cancel);
          final client = ApiClient(
            baseUrl: 'http://localhost',
            tokenStorage: const _TestTokenStorage(),
            authObserver: observer,
          );
          addTearDown(() => client.raw.close(force: true));
          client.raw.httpClientAdapter = _StubAdapter((options) async {
            expect(options.headers['Authorization'], 'Bearer access');
            return ResponseBody.fromString(
              jsonEncode(refusal.body),
              403,
              headers: {
                Headers.contentTypeHeader: ['application/json'],
              },
            );
          });
          final repository = LiveClassroomTransportAuthorityRepository(client);

          await expectLater(
            () => repository.requestTransportAuthority('classroom-1'),
            throwsA(
              isA<LiveClassroomTransportAuthorityException>()
                  .having(
                    (error) => error.reasonCode,
                    'reasonCode',
                    refusal.reason,
                  )
                  .having(
                    (error) => error.httpStatusClass,
                    'httpStatusClass',
                    '4xx',
                  ),
            ),
          );
          await Future<void>.delayed(Duration.zero);
          expect(events, isEmpty);
        },
      );
    }

    test(
      'still refreshes and reports an expired session for token 401',
      () async {
        final observer = AuthHttpObserver();
        addTearDown(observer.dispose);
        final events = <AuthHttpEvent>[];
        final subscription = observer.events.listen(events.add);
        addTearDown(subscription.cancel);
        final client = ApiClient(
          baseUrl: 'http://localhost',
          tokenStorage: const _TestTokenStorage(),
          authObserver: observer,
        );
        addTearDown(() => client.raw.close(force: true));
        final paths = <String>[];
        client.raw.httpClientAdapter = _StubAdapter((options) async {
          paths.add(options.path);
          final refreshing = options.path == '/auth/refresh';
          return ResponseBody.fromString(
            jsonEncode(
              refreshing
                  ? {
                      'recovery_version': AuthSessionRecoveryDecision.version,
                      'outcome': 'reauthentication_required',
                      'authentication_state': 'reauthentication_required',
                      'retry_permitted': false,
                      'reauthentication_required': true,
                      'next_action': 'reauthenticate',
                      'error_code': 'unauthenticated',
                      'clear_local_session': true,
                      'reread_entry_state': false,
                    }
                  : {'detail': 'unauthenticated'},
            ),
            refreshing ? 200 : 401,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        });

        await expectLater(
          LiveClassroomTransportAuthorityRepository(
            client,
          ).requestTransportAuthority('classroom-1'),
          throwsA(
            isA<LiveClassroomTransportAuthorityException>().having(
              (error) => error.reasonCode,
              'reasonCode',
              'live_classroom_transport.authority_request_failed',
            ),
          ),
        );
        await Future<void>.delayed(Duration.zero);
        expect(paths, ['/classrooms/classroom-1/live/token', '/auth/refresh']);
        expect(events, contains(AuthHttpEvent.sessionExpired));
        expect(events, isNot(contains(AuthHttpEvent.forbidden)));
      },
    );
  });
}

Map<String, dynamic> _authorityJson({required DateTime expiresAt}) {
  return <String, dynamic>{
    'provider': 'livekit',
    'token_type': 'provider_transport',
    'token': 'provider-token',
    'ws_url': 'wss://livekit.test',
    'expires_at': expiresAt.toIso8601String(),
    'role': 'host',
  };
}
