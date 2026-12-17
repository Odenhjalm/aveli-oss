import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:http/http.dart' as http;
import 'package:supabase/supabase.dart';

import 'package:aveli/core/env/env_resolver.dart';

enum SupabaseBootstrapStatus { ready, missingConfig, unsafeKey, failed }

@immutable
class SupabaseBootstrapState {
  const SupabaseBootstrapState._({
    required this.status,
    this.client,
    this.error,
    this.restRootReachable = false,
    this.restRootStatusCode,
  });

  const SupabaseBootstrapState.ready({
    required SupabaseClient client,
    bool restRootReachable = false,
    int? restRootStatusCode,
  }) : this._(
         status: SupabaseBootstrapStatus.ready,
         client: client,
         restRootReachable: restRootReachable,
         restRootStatusCode: restRootStatusCode,
       );

  const SupabaseBootstrapState.missingConfig(Object error)
    : this._(status: SupabaseBootstrapStatus.missingConfig, error: error);

  const SupabaseBootstrapState.unsafeKey(Object error)
    : this._(status: SupabaseBootstrapStatus.unsafeKey, error: error);

  const SupabaseBootstrapState.failed(Object error)
    : this._(status: SupabaseBootstrapStatus.failed, error: error);

  final SupabaseBootstrapStatus status;
  final SupabaseClient? client;
  final Object? error;
  final bool restRootReachable;
  final int? restRootStatusCode;

  bool get isReady => status == SupabaseBootstrapStatus.ready;
}

typedef SupabaseEnvReader = String Function(String key);
typedef SupabaseLogger = void Function(String message);
typedef SupabaseClientFactory =
    SupabaseClient Function(String supabaseUrl, String supabaseKey);

const supabaseBootstrapMissing = SupabaseBootstrapState.missingConfig(
  'Supabase bootstrap has not run.',
);

final supabaseBootstrapStateProvider = Provider<SupabaseBootstrapState>(
  (_) => supabaseBootstrapMissing,
);

final supabaseSafeGatewayProvider = Provider<AveliSupabaseSafeGateway>((ref) {
  return AveliSupabaseSafeGateway(ref.watch(supabaseBootstrapStateProvider));
});

Future<SupabaseBootstrapState> initializeAveliSupabase({
  SupabaseEnvReader? read,
  SupabaseLogger? log,
  SupabaseClientFactory? clientFactory,
  bool probeRestRoot = false,
  http.Client? probeHttpClient,
}) async {
  final writeLog = log ?? debugPrint;
  final resolved = resolveSupabaseBootstrapConfig(read: read);
  if (resolved.missingKeys.isNotEmpty) {
    final message =
        'AveliSupabaseBootstrap: fail_closed missing ${resolved.missingKeys.join(', ')}';
    writeLog(message);
    return SupabaseBootstrapState.missingConfig(message);
  }

  if (_isUnsafeClientKey(resolved.supabaseKey)) {
    const message =
        'AveliSupabaseBootstrap: fail_closed unsafe client key; use a publishable or anon key, never service_role/secret keys';
    writeLog(message);
    return const SupabaseBootstrapState.unsafeKey(message);
  }

  try {
    final client = (clientFactory ?? SupabaseClient.new)(
      resolved.supabaseUrl,
      resolved.supabaseKey,
    );
    var restReachable = false;
    int? restStatusCode;
    if (probeRestRoot) {
      final probe = await probeSupabaseRestRoot(
        supabaseUrl: resolved.supabaseUrl,
        supabaseKey: resolved.supabaseKey,
        httpClient: probeHttpClient,
      );
      restReachable = probe.reachable;
      restStatusCode = probe.statusCode;
    }

    final host = Uri.tryParse(resolved.supabaseUrl)?.host ?? '(invalid-host)';
    writeLog(
      'AveliSupabaseBootstrap: ready host=$host rest_root_reachable=$restReachable',
    );
    return SupabaseBootstrapState.ready(
      client: client,
      restRootReachable: restReachable,
      restRootStatusCode: restStatusCode,
    );
  } catch (error) {
    final message =
        'AveliSupabaseBootstrap: fail_closed initialization failed (${error.runtimeType})';
    writeLog(message);
    return SupabaseBootstrapState.failed(message);
  }
}

@visibleForTesting
SupabaseBootstrapConfig resolveSupabaseBootstrapConfig({
  SupabaseEnvReader? read,
}) {
  final reader = read ?? _defaultRead;
  final url = _firstNonEmpty(reader, const [
    'SUPABASE_URL',
    'NEXT_PUBLIC_SUPABASE_URL',
  ]);
  final key = _firstNonEmpty(reader, const [
    'SUPABASE_KEY',
    'SUPABASE_PUBLISHABLE_API_KEY',
    'SUPABASE_PUBLIC_API_KEY',
    'SUPABASE_ANON_KEY',
    'NEXT_PUBLIC_SUPABASE_ANON_KEY',
  ]);
  final missing = <String>[
    if (url.isEmpty) 'SUPABASE_URL',
    if (key.isEmpty) 'SUPABASE_KEY',
  ];
  return SupabaseBootstrapConfig(
    supabaseUrl: url,
    supabaseKey: key,
    missingKeys: missing,
  );
}

@visibleForTesting
Future<SupabaseRestRootProbeResult> probeSupabaseRestRoot({
  required String supabaseUrl,
  required String supabaseKey,
  http.Client? httpClient,
}) async {
  final client = httpClient ?? http.Client();
  final closeClient = httpClient == null;
  try {
    final base = Uri.parse(supabaseUrl);
    final response = await client
        .get(
          base.replace(path: '/rest/v1/', query: ''),
          headers: {
            'apikey': supabaseKey,
            'authorization': 'Bearer $supabaseKey',
          },
        )
        .timeout(const Duration(seconds: 10));
    return SupabaseRestRootProbeResult(
      statusCode: response.statusCode,
      reachable: response.statusCode < 500,
    );
  } catch (error) {
    return const SupabaseRestRootProbeResult(
      statusCode: null,
      reachable: false,
    );
  } finally {
    if (closeClient) client.close();
  }
}

@immutable
class SupabaseBootstrapConfig {
  const SupabaseBootstrapConfig({
    required this.supabaseUrl,
    required this.supabaseKey,
    required this.missingKeys,
  });

  final String supabaseUrl;
  final String supabaseKey;
  final List<String> missingKeys;
}

@immutable
class SupabaseRestRootProbeResult {
  const SupabaseRestRootProbeResult({
    required this.statusCode,
    required this.reachable,
  });

  final int? statusCode;
  final bool reachable;
}

class AveliSupabaseSafeGateway {
  const AveliSupabaseSafeGateway(this.state);

  final SupabaseBootstrapState state;

  SupabaseClient? get clientOrNull => state.client;

  User? get currentUserOrNull {
    final client = state.client;
    if (client == null) return null;
    return client.auth.currentUser;
  }

  Future<List<Object>> listStorageBucketsOrEmpty() async {
    final client = state.client;
    if (client == null) return const <Object>[];
    try {
      return await client.storage.listBuckets();
    } catch (_) {
      return const <Object>[];
    }
  }
}

String _defaultRead(String key) {
  return switch (key) {
    'SUPABASE_URL' || 'NEXT_PUBLIC_SUPABASE_URL' => EnvResolver.supabaseUrl,
    'SUPABASE_KEY' ||
    'SUPABASE_PUBLISHABLE_API_KEY' ||
    'SUPABASE_PUBLIC_API_KEY' ||
    'SUPABASE_ANON_KEY' ||
    'NEXT_PUBLIC_SUPABASE_ANON_KEY' => EnvResolver.supabaseClientKey,
    _ => '',
  };
}

String _firstNonEmpty(SupabaseEnvReader read, Iterable<String> keys) {
  for (final key in keys) {
    final value = read(key).trim();
    if (value.isNotEmpty) return value;
  }
  return '';
}

bool _isUnsafeClientKey(String key) {
  final normalized = key.trim();
  if (normalized.startsWith('sb_secret_')) return true;
  final parts = normalized.split('.');
  if (parts.length < 2) return false;
  try {
    final payload = utf8.decode(
      base64Url.decode(base64Url.normalize(parts[1])),
      allowMalformed: true,
    );
    return payload.contains('"role":"service_role"') ||
        payload.contains('"role": "service_role"');
  } catch (_) {
    return false;
  }
}
