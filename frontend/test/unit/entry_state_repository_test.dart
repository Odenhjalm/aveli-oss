import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/auth/data/entry_state_repository.dart';

void main() {
  test(
    'entry-state boot completion includes backend correlation timings',
    () async {
      BootLog.resetForTesting();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: const _FakeTokenStorage(),
      );
      client.raw.httpClientAdapter = _StubAdapter((options) async {
        expect(options.path, ApiPaths.entryState);
        return ResponseBody.fromString(
          jsonEncode({
            'can_enter_app': true,
            'onboarding_state': 'completed',
            'onboarding_completed': true,
            'membership_active': true,
            'needs_onboarding': false,
            'needs_payment': false,
            'role': 'learner',
            'membership': {
              'is_active': true,
              'lifecycle_state': 'active',
              'future_billing_state': 'none',
            },
          }),
          200,
          headers: {
            Headers.contentTypeHeader: [Headers.jsonContentType],
            AveliObservability.requestIdHeader: ['backend-entry-state-1'],
            AveliObservability.backendDurationHeader: ['42.75'],
          },
        );
      });

      final entryState = await EntryStateRepository(client).fetchEntryState();

      expect(entryState.canEnterApp, isTrue);
      final events = BootLog.eventsSnapshot();
      final completeEvent = events.lastWhere(
        (event) => event['event_name'] == 'boot.entry_state_request_complete',
      );
      final data = completeEvent['data']! as Map<String, Object?>;
      expect(data['backend_request_id'], 'backend-entry-state-1');
      expect(data['backend_duration_ms'], 42.75);
      expect(data['client_elapsed_ms'], isA<int>());
      expect(data['client_elapsed_ms'] as int, greaterThanOrEqualTo(0));
    },
  );
}

class _FakeTokenStorage extends TokenStorage {
  const _FakeTokenStorage();

  @override
  Future<String?> readAccessToken() async => 'access-token';

  @override
  Future<String?> readRefreshToken() async => 'refresh-token';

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
  const _StubAdapter(this._handler);

  final Future<ResponseBody> Function(RequestOptions options) _handler;

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) {
    return _handler(options);
  }
}
