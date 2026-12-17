import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/config/beta_flags.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/core/observability/aveli_observability.dart';

class _MockTokenStorage extends Mock implements TokenStorage {}

class _StubAdapter implements HttpClientAdapter {
  _StubAdapter(this._handler);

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
  setUpAll(() {
    registerFallbackValue(<String, dynamic>{});
  });

  group('ApiClient auth handling', () {
    late _MockTokenStorage tokenStorage;
    late ApiClient client;
    late String currentAccessToken;
    late String currentRefreshToken;
    late AuthHttpObserver observer;
    int refreshCalls = 0;

    setUp(() {
      BootLog.resetForTesting();
      tokenStorage = _MockTokenStorage();
      currentAccessToken = 'old_access';
      currentRefreshToken = 'refresh_token';
      refreshCalls = 0;
      observer = AuthHttpObserver();

      when(tokenStorage.clear).thenAnswer((_) async {});
      when(
        () => tokenStorage.clear(
          expectedSessionRevision: any(named: 'expectedSessionRevision'),
        ),
      ).thenAnswer((_) async {});
      when(
        () => tokenStorage.readAccessToken(),
      ).thenAnswer((_) async => currentAccessToken);
      when(
        () => tokenStorage.readRefreshToken(),
      ).thenAnswer((_) async => currentRefreshToken);
      when(
        () => tokenStorage.saveTokens(
          accessToken: any(named: 'accessToken'),
          refreshToken: any(named: 'refreshToken'),
          expectedSessionRevision: any(named: 'expectedSessionRevision'),
        ),
      ).thenAnswer((invocation) async {
        currentAccessToken =
            invocation.namedArguments[#accessToken] as String? ?? '';
        currentRefreshToken =
            invocation.namedArguments[#refreshToken] as String? ?? '';
      });

      client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
        authObserver: observer,
      );
    });

    tearDown(() {
      observer.dispose();
    });

    test('retries request after successful token refresh', () async {
      var firstProtectedCall = true;
      client.raw.httpClientAdapter = _StubAdapter((options) async {
        if (options.path == '/auth/refresh') {
          refreshCalls += 1;
          final payload = jsonEncode(
            _refreshedRecovery(
              accessToken: 'new_access',
              refreshToken: 'new_refresh',
            ),
          );
          return ResponseBody.fromString(
            payload,
            200,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        }

        if (options.path == '/protected') {
          if (firstProtectedCall) {
            firstProtectedCall = false;
            return ResponseBody.fromString(
              'Unauthorized',
              401,
              headers: {
                Headers.contentTypeHeader: ['text/plain'],
              },
            );
          }
          return ResponseBody.fromString(
            jsonEncode({'ok': true}),
            200,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        }

        return ResponseBody.fromString(
          'Not Found',
          404,
          headers: {
            Headers.contentTypeHeader: ['text/plain'],
          },
        );
      });

      final response = await client.get<Map<String, dynamic>>('/protected');

      expect(response['ok'], true);
      expect(refreshCalls, 1);
      verify(
        () => tokenStorage.saveTokens(
          accessToken: 'new_access',
          refreshToken: 'new_refresh',
          expectedSessionRevision: any(named: 'expectedSessionRevision'),
        ),
      ).called(1);
    });

    test(
      'retries stale GET 401 when recovery confirms the current session is valid',
      () async {
        var protectedCalls = 0;
        final events = <AuthHttpEvent>[];
        final sub = observer.events.listen(events.add);
        addTearDown(sub.cancel);
        client.raw.httpClientAdapter = _StubAdapter((options) async {
          if (options.path == '/auth/refresh') {
            refreshCalls += 1;
            expect(options.headers['Authorization'], 'Bearer new_access');
            return _jsonResponse(_validRecovery());
          }

          expect(options.path, '/classrooms/classroom-1/live-state');
          protectedCalls += 1;
          if (protectedCalls == 1) {
            expect(options.headers['Authorization'], 'Bearer old_access');
            currentAccessToken = 'new_access';
            currentRefreshToken = 'new_refresh';
            return _jsonResponse({'detail': 'unauthorized'}, statusCode: 401);
          }
          expect(options.headers['Authorization'], 'Bearer new_access');
          expect(options.extra['retried'], isTrue);
          return _jsonResponse({'state': 'live'});
        });

        final response = await client.get<Map<String, dynamic>>(
          '/classrooms/classroom-1/live-state',
        );

        expect(response['state'], 'live');
        expect(protectedCalls, 2);
        expect(refreshCalls, 1);
        expect(events, isEmpty);
        verifyNever(
          () => tokenStorage.saveTokens(
            accessToken: any(named: 'accessToken'),
            refreshToken: any(named: 'refreshToken'),
            expectedSessionRevision: any(named: 'expectedSessionRevision'),
          ),
        );
        verifyNever(
          () => tokenStorage.clear(
            expectedSessionRevision: any(named: 'expectedSessionRevision'),
          ),
        );
      },
    );

    test('does not loop when GET remains 401 after session_valid', () async {
      var protectedCalls = 0;
      client.raw.httpClientAdapter = _StubAdapter((options) async {
        if (options.path == '/auth/refresh') {
          refreshCalls += 1;
          return _jsonResponse(_validRecovery());
        }
        protectedCalls += 1;
        return _jsonResponse({'detail': 'unauthorized'}, statusCode: 401);
      });

      await expectLater(
        client.get<Map<String, dynamic>>('/classrooms/classroom-1/live-state'),
        throwsA(
          isA<DioException>()
              .having((error) => error.response?.statusCode, 'statusCode', 401)
              .having(
                (error) => error
                    .requestOptions
                    .extra[kApiAuthRecoveryRetryableExtraKey],
                'retryable recovery hint',
                isNot(true),
              ),
        ),
      );
      expect(protectedCalls, 2);
      expect(refreshCalls, 1);
    });

    for (final recoveryFailure in ['retryable_decision', 'timeout', '503']) {
      test(
        'marks original 401 after $recoveryFailure recovery without replay',
        () async {
          var protectedCalls = 0;
          final events = <AuthHttpEvent>[];
          final sub = observer.events.listen(events.add);
          addTearDown(sub.cancel);
          client.raw.httpClientAdapter = _StubAdapter((options) async {
            if (options.path == '/auth/refresh') {
              refreshCalls += 1;
              if (recoveryFailure == 'timeout') {
                throw DioException(
                  requestOptions: options,
                  type: DioExceptionType.receiveTimeout,
                );
              }
              if (recoveryFailure == '503') {
                return _jsonResponse({
                  'detail': 'unavailable',
                }, statusCode: 503);
              }
              return _jsonResponse(_temporarilyUnavailableRecovery());
            }
            protectedCalls += 1;
            return _jsonResponse({'detail': 'unauthorized'}, statusCode: 401);
          });

          await expectLater(
            client.get<Map<String, dynamic>>(
              '/classrooms/classroom-1/entry-view',
            ),
            throwsA(
              isA<DioException>()
                  .having(
                    (error) => error.response?.statusCode,
                    'statusCode',
                    401,
                  )
                  .having(
                    (error) => error
                        .requestOptions
                        .extra[kApiAuthRecoveryRetryableExtraKey],
                    'retryable recovery hint',
                    isTrue,
                  ),
            ),
          );
          expect(protectedCalls, 1);
          expect(refreshCalls, 1);
          expect(events, isEmpty);
          verifyNever(
            () => tokenStorage.clear(
              expectedSessionRevision: any(named: 'expectedSessionRevision'),
            ),
          );
        },
      );
    }

    test('malformed recovery does not mark 401 as retryable', () async {
      client.raw.httpClientAdapter = _StubAdapter((options) async {
        if (options.path == '/auth/refresh') {
          return _jsonResponse({'outcome': 'unknown'});
        }
        return _jsonResponse({'detail': 'unauthorized'}, statusCode: 401);
      });
      await expectLater(
        client.get<Map<String, dynamic>>('/classrooms/classroom-1/entry-view'),
        throwsA(
          isA<DioException>().having(
            (error) =>
                error.requestOptions.extra[kApiAuthRecoveryRetryableExtraKey],
            'retryable recovery hint',
            isNot(true),
          ),
        ),
      );
    });

    for (final method in ['POST', 'PUT', 'PATCH', 'DELETE']) {
      test('does not replay $method after session_valid', () async {
        var protectedCalls = 0;
        client.raw.httpClientAdapter = _StubAdapter((options) async {
          if (options.path == '/auth/refresh') {
            refreshCalls += 1;
            return _jsonResponse(_validRecovery());
          }
          protectedCalls += 1;
          expect(options.method, method);
          return _jsonResponse({'detail': 'unauthorized'}, statusCode: 401);
        });

        await expectLater(
          client.raw.request<Map<String, dynamic>>(
            '/protected-mutation',
            data: {'value': 1},
            options: Options(method: method),
          ),
          throwsA(
            isA<DioException>().having(
              (error) => error.response?.statusCode,
              'statusCode',
              401,
            ),
          ),
        );
        expect(protectedCalls, 1);
        expect(refreshCalls, 1);
      });
    }

    for (final status in [401, 403, 500]) {
      test(
        'optional onboarding diagnostic $status cannot mutate auth',
        () async {
          final events = <AuthHttpEvent>[];
          final sub = observer.events.listen(events.add);
          var calls = 0;
          client.raw.httpClientAdapter = _StubAdapter((options) async {
            calls++;
            expect(options.headers['Authorization'], 'Bearer old_access');
            return ResponseBody.fromString('Failure', status);
          });
          await expectLater(
            client.post<Object?>(
              '/auth/onboarding/diagnostics',
              body: {},
              extra: {'onboardingDiagnostic': true},
            ),
            throwsA(isA<DioException>()),
          );
          await Future<void>.delayed(Duration.zero);
          expect(calls, 1);
          expect(events, isEmpty);
          expect(currentAccessToken, 'old_access');
          verifyNever(() => tokenStorage.clear());
          await sub.cancel();
        },
      );
    }

    test('emits forbidden event for 403 responses', () async {
      final events = <AuthHttpEvent>[];
      final sub = observer.events.listen(events.add);
      client.raw.httpClientAdapter = _StubAdapter((options) async {
        if (options.path == '/auth/refresh') {
          return ResponseBody.fromString(
            jsonEncode(_reauthenticationRequiredRecovery()),
            200,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        }
        return ResponseBody.fromString(
          'Forbidden',
          403,
          headers: {
            Headers.contentTypeHeader: ['text/plain'],
          },
        );
      });

      await expectLater(
        () => client.get<Map<String, dynamic>>('/protected'),
        throwsA(isA<DioException>()),
      );
      expect(refreshCalls, 0);
      await Future<void>.delayed(Duration.zero);
      expect(events, [AuthHttpEvent.forbidden]);
      await sub.cancel();
    });

    test(
      'keeps locally handled 403 out of global observer without dropping auth',
      () async {
        final events = <AuthHttpEvent>[];
        final sub = observer.events.listen(events.add);
        client.raw.httpClientAdapter = _StubAdapter((options) async {
          expect(options.headers['Authorization'], 'Bearer old_access');
          return ResponseBody.fromString(
            jsonEncode({
              'detail': {'code': 'INVITATION_EMAIL_MISMATCH'},
            }),
            403,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        });

        await expectLater(
          () => client.post<Map<String, dynamic>>(
            '/auth/invitations/activate',
            body: const {'token': 'INV123', 'password': 'secret-password'},
            extra: const {kApiHandleForbiddenLocallyExtraKey: true},
          ),
          throwsA(isA<DioException>()),
        );
        await Future<void>.delayed(Duration.zero);
        expect(events, isEmpty);
        await sub.cancel();
      },
    );

    test('emits sessionExpired when refresh token missing', () async {
      currentRefreshToken = '';
      final events = <AuthHttpEvent>[];
      final sub = observer.events.listen(events.add);
      client.raw.httpClientAdapter = _StubAdapter((options) async {
        if (options.path == '/auth/refresh') {
          refreshCalls += 1;
          return ResponseBody.fromString(
            jsonEncode(_reauthenticationRequiredRecovery()),
            200,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        }
        return ResponseBody.fromString(
          'Unauthorized',
          401,
          headers: {
            Headers.contentTypeHeader: ['text/plain'],
          },
        );
      });

      await expectLater(
        () => client.get<Map<String, dynamic>>('/protected'),
        throwsA(
          isA<DioException>().having(
            (error) =>
                error.requestOptions.extra[kApiAuthRecoveryRetryableExtraKey],
            'retryable recovery hint',
            isNot(true),
          ),
        ),
      );
      await Future<void>.delayed(Duration.zero);
      expect(refreshCalls, 1);
      expect(
        events.where((event) => event == AuthHttpEvent.sessionExpired).length,
        greaterThanOrEqualTo(1),
      );
      verify(
        () => tokenStorage.clear(
          expectedSessionRevision: any(named: 'expectedSessionRevision'),
        ),
      ).called(1);
      await sub.cancel();
    });
    test('skipAuth omits Authorization header', () async {
      client.raw.httpClientAdapter = _StubAdapter((options) async {
        if (options.path == '/public') {
          expect(options.headers.containsKey('Authorization'), isFalse);
          return ResponseBody.fromString(
            jsonEncode({'ok': true}),
            200,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        }
        return ResponseBody.fromString('Not Found', 404, headers: {});
      });

      final response = await client.get<Map<String, dynamic>>(
        '/public',
        skipAuth: true,
      );
      expect(response['ok'], true);
    });

    test(
      'empty token storage removes stale default identity after logout',
      () async {
        currentAccessToken = '';
        currentRefreshToken = '';
        client.raw.options.headers['Authorization'] =
            'Bearer stale-session-fixture';
        client.raw.httpClientAdapter = _StubAdapter((options) async {
          expect(
            options.headers.keys.any(
              (name) => name.toLowerCase() == 'authorization',
            ),
            isFalse,
          );
          return ResponseBody.fromString(
            jsonEncode({'next_action': 'authenticate'}),
            200,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        });
        await client.get<Map<String, dynamic>>('/invitations/INV123/entry');
        expect(refreshCalls, 0);
      },
    );

    test('propagates startup trace headers without attaching auth', () async {
      client.raw.httpClientAdapter = _StubAdapter((options) async {
        expect(options.headers[BootLog.startupTraceHeader], 'trace_test');
        expect(options.headers[BootLog.startupSessionHeader], 'session_test');
        expect(options.headers[BootLog.bootAttemptHeader], 'attempt_test');
        expect(
          options.headers[AveliObservability.requestIdHeader],
          isA<String>().having(
            (value) => value.startsWith('req_'),
            'prefix',
            isTrue,
          ),
        );
        expect(options.headers.containsKey('Authorization'), isFalse);
        return ResponseBody.fromString(
          jsonEncode({'ok': true}),
          200,
          headers: {
            Headers.contentTypeHeader: ['application/json'],
          },
        );
      });

      final response = await client.get<Map<String, dynamic>>(
        '/public',
        skipAuth: true,
      );

      expect(response['ok'], true);
    });

    test('can return data with status and backend request metadata', () async {
      client.raw.httpClientAdapter = _StubAdapter((options) async {
        return ResponseBody.fromString(
          jsonEncode({'ok': true}),
          200,
          headers: {
            Headers.contentTypeHeader: ['application/json'],
            AveliObservability.requestIdHeader: ['backend-request-1'],
            AveliObservability.backendDurationHeader: ['12.5'],
            AveliObservability.payloadBytesHeader: ['27'],
            Headers.contentLengthHeader: ['31'],
          },
        );
      });

      final response = await client.getWithMetadata<Map<String, dynamic>>(
        '/public',
        skipAuth: true,
      );

      expect(response.data['ok'], true);
      expect(response.statusCode, 200);
      expect(response.backendRequestId, 'backend-request-1');
      expect(response.backendDurationMs, 12.5);
      expect(response.dioRoundTripMs, greaterThanOrEqualTo(0));
      expect(response.payloadBytes, 27);
      expect(response.contentLengthBytes, 31);
      expect(response.transferSizeBytes, 31);
      expect(response.transferSizeSource, 'content_length_header');
    });

    test('preserves explicit request id on metadata reads', () async {
      client.raw.httpClientAdapter = _StubAdapter((options) async {
        expect(
          options.headers[AveliObservability.requestIdHeader],
          'frontend-request-lesson-1',
        );
        return ResponseBody.fromString(
          jsonEncode({'ok': true}),
          200,
          headers: {
            Headers.contentTypeHeader: ['application/json'],
            AveliObservability.requestIdHeader: ['frontend-request-lesson-1'],
          },
        );
      });

      final response = await client.getWithMetadata<Map<String, dynamic>>(
        '/public',
        skipAuth: true,
        headers: {
          AveliObservability.requestIdHeader: 'frontend-request-lesson-1',
        },
      );

      expect(response.backendRequestId, 'frontend-request-lesson-1');
    });

    test(
      'injects TestFlight beta build channel header on every request',
      () async {
        final betaClient = ApiClient(
          baseUrl: 'http://localhost',
          tokenStorage: tokenStorage,
          betaFlags: const AveliBetaFlags(
            buildChannel: AveliBetaFlags.testFlightBetaChannel,
            iosBeta: true,
            purchasesEnabled: false,
            premiumContentEnabled: false,
            teacherToolsEnabled: false,
            adminToolsEnabled: false,
            betaApiBaseUrl: 'https://beta-readonly.test',
          ),
        );
        betaClient.raw.httpClientAdapter = _StubAdapter((options) async {
          expect(
            options.headers[AveliBetaFlags.buildChannelHeader],
            AveliBetaFlags.testFlightBetaChannel,
          );
          expect(
            options.extra['aveliBetaArtifactGuard'],
            contains('AVELI_BUILD_CHANNEL=testflight_beta'),
          );
          return ResponseBody.fromString(
            jsonEncode({'ok': true}),
            200,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        });

        final response = await betaClient.get<Map<String, dynamic>>(
          '/public',
          skipAuth: true,
        );

        expect(response['ok'], true);
      },
    );
    test('performs single refresh for concurrent 401 responses', () async {
      var protectedCalls = 0;
      client.raw.httpClientAdapter = _StubAdapter((options) async {
        if (options.path == '/auth/refresh') {
          refreshCalls += 1;
          final payload = jsonEncode(
            _refreshedRecovery(
              accessToken: 'new_access',
              refreshToken: 'new_refresh',
            ),
          );
          return ResponseBody.fromString(
            payload,
            200,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        }

        if (options.path == '/protected') {
          final authHeader = options.headers['Authorization'] as String?;
          if (authHeader == 'Bearer new_access') {
            return ResponseBody.fromString(
              jsonEncode({'ok': true}),
              200,
              headers: {
                Headers.contentTypeHeader: ['application/json'],
              },
            );
          }
          expect(authHeader, 'Bearer old_access');
          protectedCalls += 1;
          return ResponseBody.fromString(
            'Unauthorized',
            401,
            headers: {
              Headers.contentTypeHeader: ['text/plain'],
            },
          );
        }

        return ResponseBody.fromString('Not Found', 404, headers: {});
      });

      final results = await Future.wait([
        client.get<Map<String, dynamic>>('/protected'),
        client.get<Map<String, dynamic>>('/protected'),
      ]);

      expect(results, everyElement(containsPair('ok', true)));
      expect(refreshCalls, 1);
      expect(protectedCalls, 2);
      verify(
        () => tokenStorage.saveTokens(
          accessToken: 'new_access',
          refreshToken: 'new_refresh',
          expectedSessionRevision: any(named: 'expectedSessionRevision'),
        ),
      ).called(1);
    });
  });
}

ResponseBody _jsonResponse(Map<String, dynamic> body, {int statusCode = 200}) =>
    ResponseBody.fromString(
      jsonEncode(body),
      statusCode,
      headers: {
        Headers.contentTypeHeader: ['application/json'],
      },
    );

Map<String, dynamic> _validRecovery() => {
  'recovery_version': AuthSessionRecoveryDecision.version,
  'outcome': 'session_valid',
  'authentication_state': 'authenticated',
  'retry_permitted': false,
  'reauthentication_required': false,
  'next_action': 'read_entry_state',
  'error_code': null,
  'clear_local_session': false,
  'reread_entry_state': true,
};

Map<String, dynamic> _temporarilyUnavailableRecovery() => {
  'recovery_version': AuthSessionRecoveryDecision.version,
  'outcome': 'provider_temporarily_unavailable',
  'authentication_state': 'unchanged',
  'retry_permitted': true,
  'reauthentication_required': false,
  'next_action': 'retry_recovery',
  'error_code': 'auth_provider_temporarily_unavailable',
  'clear_local_session': false,
  'reread_entry_state': false,
};

Map<String, dynamic> _refreshedRecovery({
  required String accessToken,
  required String refreshToken,
}) => {
  'recovery_version': AuthSessionRecoveryDecision.version,
  'outcome': 'session_refreshed',
  'authentication_state': 'authenticated',
  'retry_permitted': false,
  'reauthentication_required': false,
  'next_action': 'read_entry_state',
  'error_code': null,
  'clear_local_session': false,
  'reread_entry_state': true,
  'access_token': accessToken,
  'token_type': 'bearer',
  'refresh_token': refreshToken,
};

Map<String, dynamic> _reauthenticationRequiredRecovery() => {
  'recovery_version': AuthSessionRecoveryDecision.version,
  'outcome': 'reauthentication_required',
  'authentication_state': 'reauthentication_required',
  'retry_permitted': false,
  'reauthentication_required': true,
  'next_action': 'reauthenticate',
  'error_code': 'unauthenticated',
  'clear_local_session': true,
  'reread_entry_state': false,
};
