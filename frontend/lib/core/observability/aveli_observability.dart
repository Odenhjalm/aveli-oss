import 'dart:collection';
import 'dart:convert';
import 'dart:developer' as developer;

import 'package:flutter/foundation.dart';
import 'package:uuid/uuid.dart';

final class ObservabilityCategory {
  const ObservabilityCategory._();

  static const boot = 'BOOT';
  static const auth = 'AUTH';
  static const routing = 'ROUTING';
  static const home = 'HOME';
  static const editor = 'EDITOR';
  static const api = 'API';
  static const media = 'MEDIA';
  static const payment = 'PAYMENT';
  static const runtime = 'RUNTIME';
  static const backgroundTasks = 'BACKGROUND_TASKS';

  static const all = <String>{
    boot,
    auth,
    routing,
    home,
    editor,
    api,
    media,
    payment,
    runtime,
    backgroundTasks,
  };
}

final class ObservabilitySeverity {
  const ObservabilitySeverity._();

  static const debug = 'debug';
  static const info = 'info';
  static const warning = 'warning';
  static const error = 'error';
}

@immutable
final class ObservabilityTraceContext {
  const ObservabilityTraceContext({
    required this.startupTraceId,
    required this.sessionId,
    required this.bootAttemptId,
    this.editorTraceId,
    this.requestId,
    this.correlationId,
    this.parentTraceId,
  });

  final String startupTraceId;
  final String sessionId;
  final String bootAttemptId;
  final String? editorTraceId;
  final String? requestId;
  final String? correlationId;
  final String? parentTraceId;

  Map<String, Object?> toJson() {
    return <String, Object?>{
      'startup_trace_id': startupTraceId,
      'session_id': sessionId,
      'boot_attempt_id': bootAttemptId,
      if (editorTraceId != null) 'editor_trace_id': editorTraceId,
      if (requestId != null) 'request_id': requestId,
      if (correlationId != null) 'correlation_id': correlationId,
      if (parentTraceId != null) 'parent_trace_id': parentTraceId,
    };
  }
}

final class AveliObservability {
  AveliObservability._();

  static const schemaVersion = 'global_observability_v1';
  static const clockSource = 'dart_stopwatch_monotonic_ms';
  static const startupTraceHeader = 'X-Aveli-Startup-Trace-ID';
  static const startupSessionHeader = 'X-Aveli-Startup-Session-ID';
  static const bootAttemptHeader = 'X-Aveli-Boot-Attempt-ID';
  static const editorTraceHeader = 'X-Aveli-Editor-Trace-ID';
  static const correlationIdHeader = 'X-Aveli-Correlation-ID';
  static const requestIdHeader = 'X-Request-ID';
  static const backendDurationHeader = 'X-Aveli-Backend-Duration-Ms';
  static const payloadBytesHeader = 'X-Aveli-Payload-Bytes';

  static const _uuid = Uuid();
  static const _redacted = '<redacted>';

  static final RegExp _safeIdPattern = RegExp(r'^[A-Za-z0-9_.-]+$');
  static final RegExp _jwtLikePattern = RegExp(
    r'^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$',
  );
  static final RegExp _camelBoundaryPattern = RegExp(r'([a-z0-9])([A-Z])');
  static final RegExp _nonAlnumPattern = RegExp(r'[^A-Za-z0-9]+');
  static final RegExp _edgeUnderscoresPattern = RegExp(r'^_+|_+$');
  static const _ringBufferLimit = 500;
  static const _dartDefinedAveliEnv = String.fromEnvironment('AVELI_ENV');
  static const _dartDefinedAppEnv = String.fromEnvironment('APP_ENV');
  static const _dartDefinedAppSurface = String.fromEnvironment(
    'AVELI_APP_SURFACE',
  );

  static String _bootId = 'unknown';
  static String _startupTraceId = newId('trace');
  static String _sessionId = newId('session');
  static String _bootAttemptId = newId('attempt');
  static String _startType = 'cold';
  static String _platform = resolvePlatform();
  static String _environment = _resolveEnvironment();
  static String _appSurface = _resolveAppSurface();
  static int _sequence = 0;
  static final Stopwatch _monotonic = Stopwatch()..start();
  static final Queue<Map<String, Object?>> _events =
      Queue<Map<String, Object?>>();

  static String get bootId => _bootId;
  static String get startupTraceId => _startupTraceId;
  static String get sessionId => _sessionId;
  static String get bootAttemptId => _bootAttemptId;
  static String get startType => _startType;
  static String get platform => _platform;
  static String get environment => _environment;
  static String get appSurface => _appSurface;
  static double get currentMonotonicMs =>
      _monotonic.elapsedMicroseconds / 1000.0;

  static Map<String, String> get startupTraceHeaders => <String, String>{
    startupTraceHeader: _startupTraceId,
    startupSessionHeader: _sessionId,
    bootAttemptHeader: _bootAttemptId,
  };

  static ObservabilityTraceContext traceContext({
    String? editorTraceId,
    String? requestId,
    String? correlationId,
    String? parentTraceId,
  }) {
    return ObservabilityTraceContext(
      startupTraceId: _startupTraceId,
      sessionId: _sessionId,
      bootAttemptId: _bootAttemptId,
      editorTraceId: _safeOptionalId(editorTraceId),
      requestId: _safeOptionalId(requestId),
      correlationId: _safeOptionalId(correlationId),
      parentTraceId: _safeOptionalId(parentTraceId),
    );
  }

  static void initBootTrace({
    required String bootId,
    String startType = 'cold',
    String? platform,
    String? startupTraceId,
    String? sessionId,
    String? bootAttemptId,
    String? environment,
    String? appSurface,
  }) {
    _bootId = bootId;
    _startupTraceId = startupTraceId ?? newId('trace');
    _sessionId = sessionId ?? newId('session');
    _bootAttemptId = bootAttemptId ?? newId('attempt');
    _startType = startType;
    _platform = platform ?? resolvePlatform();
    _environment = environment ?? _environment;
    _appSurface = appSurface ?? _appSurface;
    _sequence = 0;
    _events.clear();
    _monotonic
      ..stop()
      ..reset()
      ..start();
  }

  static Map<String, Object?> emit({
    required String eventName,
    required String category,
    required String phase,
    required String owner,
    Map<String, Object?> data = const <String, Object?>{},
    String outcome = 'mark',
    String severity = ObservabilitySeverity.info,
    int level = 800,
    ObservabilityTraceContext? trace,
    String? appSurface,
    String consolePrefix = '[OBS]',
  }) {
    final normalizedCategory = _normalizeCategory(category);
    final sanitizedData = _sanitize(data);
    final eventData = <String, Object?>{
      if (normalizedCategory != category)
        'observability_invalid_category': category,
      ...sanitizedData,
    };
    final eventTrace = trace ?? traceContext();
    final monotonicMs = _monotonic.elapsedMicroseconds / 1000.0;
    final payload = <String, Object?>{
      'schema_version': schemaVersion,
      'event_name': eventName,
      'category': normalizedCategory,
      'phase': phase,
      'owner': owner,
      'platform': _platform,
      'environment': _environment,
      'app_surface': appSurface ?? _appSurface,
      'trace': eventTrace.toJson(),
      'startup_trace_id': eventTrace.startupTraceId,
      'session_id': eventTrace.sessionId,
      'boot_attempt_id': eventTrace.bootAttemptId,
      if (eventTrace.editorTraceId != null)
        'editor_trace_id': eventTrace.editorTraceId,
      if (eventTrace.requestId != null) 'request_id': eventTrace.requestId,
      if (eventTrace.correlationId != null)
        'correlation_id': eventTrace.correlationId,
      if (eventTrace.parentTraceId != null)
        'parent_trace_id': eventTrace.parentTraceId,
      'start_type': _startType,
      'monotonic_ms': monotonicMs,
      'wall_time_utc': DateTime.now().toUtc().toIso8601String(),
      'clock_source': clockSource,
      'sequence': ++_sequence,
      'outcome': outcome,
      'severity': _normalizeSeverity(severity),
      'boot_id': _bootId,
      'data': eventData,
    };
    _remember(payload);
    _emitConsole(payload, consolePrefix: consolePrefix, level: level);
    return Map<String, Object?>.unmodifiable(payload);
  }

  static List<Map<String, Object?>> eventsSnapshot({String? category}) {
    final normalizedCategory = category == null
        ? null
        : _normalizeCategory(category);
    return List<Map<String, Object?>>.unmodifiable(
      _events
          .where(
            (event) =>
                normalizedCategory == null ||
                event['category'] == normalizedCategory,
          )
          .map((event) => Map<String, Object?>.unmodifiable(event)),
    );
  }

  static String exportJsonLines({String? category}) {
    return eventsSnapshot(category: category).map(jsonEncode).join('\n');
  }

  static String newId(String prefix) => '${prefix}_${_uuid.v4()}';

  static String newRequestId() => newId('req');

  static String newCorrelationId() => newId('corr');

  static String newEditorTraceId() => newId('editor');

  static String httpStatusClass(int? statusCode) {
    if (statusCode == null) return 'no_status';
    if (statusCode < 100 || statusCode > 599) return 'invalid_status';
    return '${statusCode ~/ 100}xx';
  }

  static String failureClass(Object error) {
    return _toSnakeCase(error.runtimeType.toString());
  }

  static void resetForTesting({
    String bootId = 'boot_test',
    String startupTraceId = 'trace_test',
    String sessionId = 'session_test',
    String bootAttemptId = 'attempt_test',
    String startType = 'cold',
    String platform = 'test',
    String environment = 'test',
    String appSurface = 'test_app',
  }) {
    _bootId = bootId;
    _startupTraceId = startupTraceId;
    _sessionId = sessionId;
    _bootAttemptId = bootAttemptId;
    _startType = startType;
    _platform = platform;
    _environment = environment;
    _appSurface = appSurface;
    _sequence = 0;
    _events.clear();
    _monotonic
      ..stop()
      ..reset()
      ..start();
  }

  static String resolvePlatform() {
    if (kIsWeb) return 'web';
    return switch (defaultTargetPlatform) {
      TargetPlatform.android => 'android',
      TargetPlatform.iOS => 'ios',
      TargetPlatform.macOS => 'macos',
      TargetPlatform.windows => 'windows',
      TargetPlatform.linux => 'linux',
      TargetPlatform.fuchsia => 'fuchsia',
    };
  }

  static void _remember(Map<String, Object?> payload) {
    _events.add(Map<String, Object?>.unmodifiable(payload));
    while (_events.length > _ringBufferLimit) {
      _events.removeFirst();
    }
  }

  static void _emitConsole(
    Map<String, Object?> payload, {
    required String consolePrefix,
    required int level,
  }) {
    final text = '$consolePrefix ${jsonEncode(payload)}';
    if (!kReleaseMode) {
      developer.log(text, name: 'aveli_observability', level: level);
    }
    if (kDebugMode) {
      debugPrint(text);
    } else {
      // ignore: avoid_print
      print(text);
    }
  }

  static String _normalizeCategory(String category) {
    return ObservabilityCategory.all.contains(category)
        ? category
        : ObservabilityCategory.backgroundTasks;
  }

  static String _normalizeSeverity(String severity) {
    const allowed = <String>{
      ObservabilitySeverity.debug,
      ObservabilitySeverity.info,
      ObservabilitySeverity.warning,
      ObservabilitySeverity.error,
    };
    return allowed.contains(severity) ? severity : ObservabilitySeverity.info;
  }

  static String? _safeOptionalId(String? value) {
    if (value == null) return null;
    final trimmed = value.trim();
    if (trimmed.isEmpty || trimmed.length > 128) return null;
    return _safeIdPattern.hasMatch(trimmed) ? trimmed : null;
  }

  static Map<String, Object?> _sanitize(Map<String, Object?> data) {
    return <String, Object?>{
      for (final entry in data.entries)
        entry.key: _sanitizeValue(entry.value, key: entry.key),
    };
  }

  static Object? _sanitizeValue(Object? value, {String? key}) {
    if (_isSensitiveValueKey(key)) {
      return _redacted;
    }
    if (value is Map) {
      return <String, Object?>{
        for (final entry in value.entries)
          entry.key.toString(): _sanitizeValue(
            entry.value,
            key: entry.key.toString(),
          ),
      };
    }
    if (value is Iterable) {
      return value.map((item) => _sanitizeValue(item)).toList(growable: false);
    }
    if (value is String) {
      if (_looksLikeSecret(value) || _looksLikeSignedUrl(value)) {
        return _redacted;
      }
      return value;
    }
    if (value is num || value is bool || value == null) {
      return value;
    }
    return value.toString();
  }

  static bool _isSensitiveValueKey(String? key) {
    if (key == null) return false;
    final normalized = key.toLowerCase();
    const allowedBuckets = <String>{
      'access_token_present',
      'refresh_token_present',
      'token_kind',
      'token_present',
      'token_registered',
      'token_read_ms',
      'authorization_attached',
      'authorization_header_bucket',
      'first_ready_media_id_present',
      'backend_request_id',
      'request_id',
      'correlation_id',
      'parent_trace_id',
      'status_class',
      'endpoint_id',
      'route_class',
    };
    if (allowedBuckets.contains(normalized)) {
      return false;
    }
    return normalized.contains('token') ||
        normalized.contains('password') ||
        normalized.contains('secret') ||
        normalized.contains('authorization') ||
        normalized.contains('cookie') ||
        normalized == 'email' ||
        normalized.endsWith('_email') ||
        normalized == 'name' ||
        normalized.endsWith('_name') ||
        normalized == 'profile_id' ||
        normalized == 'user_id' ||
        normalized.endsWith('_user_id') ||
        normalized.contains('checkout_session') ||
        normalized.contains('provider_payload') ||
        normalized.contains('signed_url') ||
        normalized.contains('storage_path') ||
        normalized.contains('object_path') ||
        normalized.contains('photo_url') ||
        normalized.contains('avatar_url') ||
        normalized.contains('lesson_text') ||
        normalized.contains('raw_content');
  }

  static bool _looksLikeSecret(String value) {
    final trimmed = value.trim();
    if (trimmed.startsWith('Bearer ')) return true;
    if (_jwtLikePattern.hasMatch(trimmed)) {
      return true;
    }
    return false;
  }

  static bool _looksLikeSignedUrl(String value) {
    final uri = Uri.tryParse(value.trim());
    if (uri == null || !uri.hasScheme) return false;
    final scheme = uri.scheme.toLowerCase();
    if (scheme != 'http' && scheme != 'https') return false;
    final queryKeys = uri.queryParameters.keys.map((key) => key.toLowerCase());
    return queryKeys.any(
      (key) =>
          key.contains('token') ||
          key.contains('signature') ||
          key == 'sig' ||
          key == 'expires' ||
          key == 'x-amz-signature',
    );
  }

  static String _resolveEnvironment() {
    if (_dartDefinedAveliEnv.isNotEmpty) return _dartDefinedAveliEnv;
    if (_dartDefinedAppEnv.isNotEmpty) return _dartDefinedAppEnv;
    if (kReleaseMode) return 'release';
    if (kProfileMode) return 'profile';
    return 'debug';
  }

  static String _resolveAppSurface() {
    if (_dartDefinedAppSurface.isNotEmpty) {
      return _dartDefinedAppSurface;
    }
    return 'app';
  }

  static String _toSnakeCase(String value) {
    final normalized = value
        .replaceAllMapped(
          _camelBoundaryPattern,
          (match) => '${match.group(1)}_${match.group(2)}',
        )
        .replaceAll(_nonAlnumPattern, '_')
        .toLowerCase();
    return normalized.replaceAll(_edgeUnderscoresPattern, '');
  }
}
