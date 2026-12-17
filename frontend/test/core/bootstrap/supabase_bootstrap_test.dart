import 'package:aveli/core/bootstrap/supabase_bootstrap.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:supabase/supabase.dart';

void main() {
  group('initializeAveliSupabase', () {
    test('missing keys fail closed with deterministic log', () async {
      final logs = <String>[];

      final state = await initializeAveliSupabase(
        read: (_) => '',
        log: logs.add,
      );

      expect(state.status, SupabaseBootstrapStatus.missingConfig);
      expect(state.client, isNull);
      expect(
        logs.single,
        'AveliSupabaseBootstrap: fail_closed missing SUPABASE_URL, SUPABASE_KEY',
      );
    });

    test(
      'service-role shaped key fails closed before client creation',
      () async {
        final logs = <String>[];

        final state = await initializeAveliSupabase(
          read: (key) => switch (key) {
            'SUPABASE_URL' => 'https://local.example.invalid',
            'SUPABASE_KEY' => 'sb_secret_example_only',
            _ => '',
          },
          log: logs.add,
        );

        expect(state.status, SupabaseBootstrapStatus.unsafeKey);
        expect(state.client, isNull);
        expect(logs.single, contains('fail_closed unsafe client key'));
      },
    );

    test('valid client-safe keys initialize SupabaseClient', () async {
      final logs = <String>[];

      final state = await initializeAveliSupabase(
        read: (key) => switch (key) {
          'SUPABASE_URL' => 'https://local.example.invalid',
          'SUPABASE_KEY' => 'sb_publishable_safe_client_key',
          _ => '',
        },
        log: logs.add,
      );

      expect(state.status, SupabaseBootstrapStatus.ready);
      expect(state.client, isA<SupabaseClient>());
      expect(logs.single, contains('AveliSupabaseBootstrap: ready'));
      expect(logs.single, contains('host=local.example.invalid'));
    });

    test(
      'REST root probe is deterministic with injected HTTP client',
      () async {
        final httpClient = MockClient((request) async {
          expect(request.url.scheme, 'https');
          expect(request.url.host, 'local.example.invalid');
          expect(request.url.path, '/rest/v1/');
          expect(request.headers['apikey'], 'sb_publishable_safe_client_key');
          return http.Response('{}', 200);
        });

        final state = await initializeAveliSupabase(
          read: (key) => switch (key) {
            'SUPABASE_URL' => 'https://local.example.invalid',
            'SUPABASE_KEY' => 'sb_publishable_safe_client_key',
            _ => '',
          },
          log: (_) {},
          probeRestRoot: true,
          probeHttpClient: httpClient,
        );

        expect(state.status, SupabaseBootstrapStatus.ready);
        expect(state.restRootReachable, isTrue);
        expect(state.restRootStatusCode, 200);
      },
    );
  });

  group('AveliSupabaseSafeGateway', () {
    test('returns empty/default values before initialization', () async {
      const gateway = AveliSupabaseSafeGateway(supabaseBootstrapMissing);

      expect(gateway.clientOrNull, isNull);
      expect(gateway.currentUserOrNull, isNull);
      await expectLater(
        gateway.listStorageBucketsOrEmpty(),
        completion(isEmpty),
      );
    });
  });
}
