import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/consent/marketing_signal_api.dart';

class _Api extends Fake implements ApiClient {
  bool fail = false;
  String status = 'recorded';
  String? path;
  Map<String, dynamic>? payload;

  @override
  Future<T> post<T>(
    String path, {
    Map<String, dynamic>? body,
    T Function(Map<String, dynamic>)? parser,
    bool skipAuth = false,
    Map<String, dynamic>? extra,
  }) async {
    this.path = path;
    payload = body;
    if (fail) throw StateError('offline');
    return <String, dynamic>{'status': status} as T;
  }

  @override
  Future<T?> delete<T>(
    String path, {
    Map<String, dynamic>? body,
    T Function(Map<String, dynamic>)? parser,
    bool skipAuth = false,
    Map<String, dynamic>? extra,
  }) async {
    this.path = path;
    if (fail) throw StateError('offline');
    return <String, dynamic>{'status': status} as T;
  }
}

void main() {
  late _Api api;
  late ProviderContainer container;
  final at = DateTime.utc(2026, 10, 9);
  setUp(() {
    api = _Api();
    container = ProviderContainer(
      overrides: [apiClientProvider.overrideWithValue(api)],
    );
  });
  tearDown(() => container.dispose());

  test(
    'recorder binds the original decision to expected account',
    () async {
      await container.read(consentDecisionRecorderProvider)!(
        'declined',
        4,
        'a',
        at,
      );
      expect(api.path, '/api/marketing/consent-decision');
      expect(api.payload, {
        'choice': 'declined',
        'consent_version': 4,
        'expected_user_id': 'a',
        'decided_at': at.toIso8601String(),
      });
    },
  );
  test(
    'recorder exposes network failure to retry owner',
    () async {
      api.fail = true;
      await expectLater(
        container.read(consentDecisionRecorderProvider)!(
          'declined',
          4,
          'a',
          at,
        ),
        throwsStateError,
      );
    },
  );
  test('ignored is not a persisted decision', () async {
    api.status = 'ignored';
    await expectLater(
      container.read(consentDecisionRecorderProvider)!('declined', 4, 'a', at),
      throwsStateError,
    );
  });
  test('revoker carries expected account', () async {
    api.status = 'revoked';
    await container.read(marketingSignalRevokerProvider)!('a');
    expect(api.path, '/api/marketing/conversion-signal?expected_user_id=a');
  });
  test(
    'revoker exposes network failure to retry owner',
    () async {
      api.fail = true;
      await expectLater(
        container.read(marketingSignalRevokerProvider)!('a'),
        throwsStateError,
      );
    },
  );
  test('disabled is not an acknowledged cleanup', () async {
    api.status = 'disabled';
    await expectLater(
      container.read(marketingSignalRevokerProvider)!('a'),
      throwsStateError,
    );
  });
}
