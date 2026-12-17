import 'dart:async';
import 'dart:convert';

import 'package:crypto/crypto.dart';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:uuid/uuid.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/data/models/text_bundle.dart';
import 'live_background_runtime_platform_stub.dart'
    if (dart.library.js_interop) 'live_background_runtime_platform_web.dart'
    as runtime_platform;

const liveBackgroundTextPrefix = 'media_system.live_background.';
const liveBackgroundRequiredTextSuffixes = <String>{
  'title',
  'action.none',
  'action.camera',
  'action.blur',
  'action.image',
  'action.retry',
  'action.refresh_library',
  'tooltip.none',
  'tooltip.blur',
  'tooltip.image',
  'helper.none',
  'helper.image',
  'status.none',
  'status.library_loading',
  'status.image_loading',
  'status.processor_loading',
  'status.prepared',
  'status.active',
  'status.blur_active',
  'status.image_active',
  'status.failed',
  'status.camera_fallback',
  'status.camera_off',
  'status.unsupported',
  'status.blur_unavailable',
  'status.image_unavailable',
  'status.library_failed',
  'status.surface_failed',
  'status.preparing',
  'status.ready',
  'status.preparation_failed',
  'status.reload_required',
  'state.active',
  'state.selected',
  'state.inactive',
  'state.busy',
  'state.changing',
  'state.unavailable',
};

class LiveBackgroundSurface {
  LiveBackgroundSurface._(this.bundle, this.actions);
  final TextBundle bundle;
  final Map<String, String> actions;

  String text(String suffix) =>
      bundle.texts['$liveBackgroundTextPrefix$suffix']!.value;
  String action(String actionId) => bundle.texts[actions[actionId]]!.value;

  factory LiveBackgroundSurface.fromJson(Map<String, dynamic> data) {
    const bundleId = 'media_system.live_background.v1';
    if (data['surface_id'] != 'media_system.live_background.controls.v1' ||
        data['bundle_id'] != bundleId) {
      throw const FormatException('Invalid live background surface identity');
    }
    final bundles = parseTextBundles(data['text_bundles'], label: bundleId);
    if (bundles.length != 1 ||
        bundles.single.bundleId != bundleId ||
        bundles.single.locale != 'sv-SE' ||
        bundles.single.version != 'catalog_v1' ||
        !RegExp(r'^sha256:[0-9a-f]{64}$').hasMatch(bundles.single.hash)) {
      throw const FormatException('Invalid live background text bundle');
    }
    final bundle = bundles.single;
    for (final suffix in liveBackgroundRequiredTextSuffixes) {
      if (resolveText(
        '$liveBackgroundTextPrefix$suffix',
        bundles,
      ).trim().isEmpty) {
        throw const FormatException('Empty effect text');
      }
    }
    final rawActions = data['actions'];
    if (rawActions is! List) {
      throw const FormatException('Missing effect actions');
    }
    const expectedActions = {
      'retry_effect': '${liveBackgroundTextPrefix}action.retry',
      'retry_surface': '${liveBackgroundTextPrefix}action.retry',
      'refresh_library': '${liveBackgroundTextPrefix}action.refresh_library',
    };
    final actions = <String, String>{};
    for (final action in rawActions) {
      if (action is! Map ||
          action['action_id'] is! String ||
          action['label_text_id'] is! String ||
          actions.containsKey(action['action_id']) ||
          action.length != 2 ||
          expectedActions[action['action_id']] != action['label_text_id']) {
        throw const FormatException('Invalid effect action');
      }
      final id = action['action_id'] as String;
      final textId = action['label_text_id'] as String;
      resolveText(textId, bundles);
      actions[id] = textId;
    }
    if (actions.length != expectedActions.length ||
        !actions.keys.toSet().containsAll(expectedActions.keys)) {
      throw const FormatException('Missing effect recovery actions');
    }
    return LiveBackgroundSurface._(bundle, Map.unmodifiable(actions));
  }
}

const liveBackgroundPreflightTextPrefix =
    'media_system.live_background.preflight.';
const liveBackgroundPreflightTextSuffixes = <String>{
  'version.title',
  'version.checking',
  'version.current',
  'version.available',
  'version.unknown',
  'version.defer_live',
  'version.defer_unsaved',
  'version.defer_busy',
  'version.updating',
  'version.reload_failed',
  'action.check_version',
  'action.update_app',
  'action.retry_surface',
  'observation.camera_off',
  'observation.none',
  'observation.checking',
  'observation.observed',
  'observation.stale',
  'observation.failed',
  'observation.stalled',
};

class LiveBackgroundPreflightSurface {
  LiveBackgroundPreflightSurface._(this.bundle, this.actions);
  final TextBundle bundle;
  final Map<String, String> actions;
  String text(String suffix) =>
      bundle.texts['$liveBackgroundPreflightTextPrefix$suffix']!.value;
  String action(String id) => bundle.texts[actions[id]]!.value;
  String get diagnosticsSchema => 'live_background_diagnostics_v2';

  factory LiveBackgroundPreflightSurface.fromJson(Map<String, dynamic> data) {
    const id = 'media_system.live_background.preflight.v1';
    const topKeys = {
      'surface_id',
      'bundle_id',
      'text_bundles',
      'actions',
      'diagnostics_schema',
    };
    const bundleKeys = {'bundle_id', 'locale', 'version', 'texts', 'hash'};
    bool keys(Map value, Set<String> expected) =>
        value.length == expected.length &&
        value.keys.toSet().containsAll(expected);
    final rawBundles = data['text_bundles'];
    if (!keys(data, topKeys) ||
        data['surface_id'] != id ||
        data['bundle_id'] != id ||
        data['diagnostics_schema'] != 'live_background_diagnostics_v2' ||
        rawBundles is! List ||
        rawBundles.length != 1 ||
        rawBundles.single is! Map) {
      throw const FormatException('Invalid preflight surface');
    }
    final raw = rawBundles.single as Map;
    final texts = raw['texts'];
    final requiredIds = liveBackgroundPreflightTextSuffixes
        .map((suffix) => '$liveBackgroundPreflightTextPrefix$suffix')
        .toSet();
    if (!keys(raw, bundleKeys) ||
        raw['bundle_id'] != id ||
        raw['locale'] != 'sv-SE' ||
        raw['version'] != 'catalog_v1' ||
        texts is! Map ||
        !keys(texts, requiredIds) ||
        texts.values.any((value) => value is! String || value.trim().isEmpty)) {
      throw const FormatException('Invalid preflight text bundle');
    }
    Object? sorted(Object? value) {
      if (value is Map) {
        final names = value.keys.cast<String>().toList()..sort();
        return {for (final name in names) name: sorted(value[name])};
      }
      if (value is List) return value.map(sorted).toList();
      return value;
    }

    final unsigned = Map<String, dynamic>.from(raw)..remove('hash');
    final checksum = sha256.convert(utf8.encode(jsonEncode(sorted(unsigned))));
    if (raw['hash'] != 'sha256:$checksum') {
      throw const FormatException('Preflight text checksum mismatch');
    }
    const expectedActions = {
      'check_version':
          '${liveBackgroundPreflightTextPrefix}action.check_version',
      'update_app': '${liveBackgroundPreflightTextPrefix}action.update_app',
      'retry_preflight_surface':
          '${liveBackgroundPreflightTextPrefix}action.retry_surface',
    };
    final rawActions = data['actions'];
    if (rawActions is! List || rawActions.length != expectedActions.length) {
      throw const FormatException('Invalid preflight actions');
    }
    final actions = <String, String>{};
    for (final action in rawActions) {
      if (action is! Map ||
          !keys(action, {'action_id', 'label_text_id'}) ||
          action['action_id'] is! String ||
          !expectedActions.containsKey(action['action_id']) ||
          actions.containsKey(action['action_id']) ||
          expectedActions[action['action_id']] != action['label_text_id']) {
        throw const FormatException('Invalid preflight action');
      }
      actions[action['action_id'] as String] =
          action['label_text_id'] as String;
    }
    return LiveBackgroundPreflightSurface._(
      TextBundle.fromResponse(raw),
      Map.unmodifiable(actions),
    );
  }
}

class LiveBackgroundFallbackWarningSurface {
  LiveBackgroundFallbackWarningSurface._(this.bundle);
  final TextBundle bundle;

  String get rawCameraRoomVisible => bundle
      .texts['media_system.live_background.fallback_warning.raw_camera_room_visible']!
      .value;

  factory LiveBackgroundFallbackWarningSurface.fromJson(
    Map<String, dynamic> data,
  ) {
    const id = 'media_system.live_background.fallback_warning.v1';
    const textId =
        'media_system.live_background.fallback_warning.raw_camera_room_visible';
    if (data.length != 3 ||
        data.keys.toSet().containsAll({
              'surface_id',
              'bundle_id',
              'text_bundles',
            }) ==
            false ||
        data['surface_id'] != id ||
        data['bundle_id'] != id ||
        data['text_bundles'] is! List ||
        (data['text_bundles'] as List).length != 1 ||
        (data['text_bundles'] as List).single is! Map) {
      throw const FormatException('Invalid fallback warning surface');
    }
    final raw = (data['text_bundles'] as List).single as Map;
    final texts = raw['texts'];
    if (raw.length != 5 ||
        !raw.keys.toSet().containsAll({
          'bundle_id',
          'locale',
          'version',
          'hash',
          'texts',
        }) ||
        raw['bundle_id'] != id ||
        raw['locale'] != 'sv-SE' ||
        raw['version'] != 'catalog_v1' ||
        texts is! Map ||
        texts.length != 1 ||
        texts[textId] is! String ||
        (texts[textId] as String).trim().isEmpty) {
      throw const FormatException('Invalid fallback warning text bundle');
    }
    Object? sorted(Object? value) {
      if (value is Map) {
        final names = value.keys.cast<String>().toList()..sort();
        return {for (final name in names) name: sorted(value[name])};
      }
      if (value is List) return value.map(sorted).toList();
      return value;
    }

    final unsigned = Map<String, dynamic>.from(raw)..remove('hash');
    final checksum = sha256.convert(utf8.encode(jsonEncode(sorted(unsigned))));
    if (raw['hash'] != 'sha256:$checksum') {
      throw const FormatException('Fallback warning text checksum mismatch');
    }
    return LiveBackgroundFallbackWarningSurface._(TextBundle.fromResponse(raw));
  }
}

enum LiveBackgroundFailure {
  network,
  timeout,
  unauthorized,
  validation,
  server,
  unavailable,
  imageLoad,
  processorInit,
  publishSync,
  moduleReloadRequired,
  processorTransform,
  frameStalled,
  trackEnded,
  cleanupFailed,
  unexpected;

  String get wireValue => switch (this) {
    imageLoad => 'image_load',
    processorInit => 'processor_init',
    publishSync => 'publish_sync',
    moduleReloadRequired => 'module_reload_required',
    processorTransform => 'processor_transform',
    frameStalled => 'frame_stalled',
    trackEnded => 'track_ended',
    cleanupFailed => 'cleanup_failed',
    _ => name,
  };
}

class LiveBackgroundRuntimeMetadata {
  LiveBackgroundRuntimeMetadata._(this._fields);
  final Map<String, Object?> _fields;
  Map<String, Object?> toJson() => Map.of(_fields);

  factory LiveBackgroundRuntimeMetadata.fromUserAgent(
    String? userAgent, {
    String buildCommit = BuildProvenance.commitSha,
    String buildNumber = BuildProvenance.buildNumber,
  }) {
    final ua = userAgent != null && userAgent.length <= 4096 ? userAgent : '';
    var browser = ua.isEmpty ? 'unknown' : 'other';
    int? major;
    for (final candidate in <(String, String)>[
      ('edge', r'(?:Edg|EdgA|EdgiOS)/([0-9]+)'),
      ('firefox', r'(?:Firefox|FxiOS)/([0-9]+)'),
      ('chrome', r'(?:Chrome|CriOS)/([0-9]+)'),
      ('safari', r'Version/([0-9]+).*Safari/'),
    ]) {
      final match = RegExp(candidate.$2).firstMatch(ua);
      if (match == null) continue;
      browser = candidate.$1;
      final value = int.tryParse(match.group(1)!);
      major = value != null && value >= 1 && value <= 999 ? value : null;
      break;
    }
    final os = ua.isEmpty
        ? 'unknown'
        : ua.contains('Windows')
        ? 'windows'
        : ua.contains('Android')
        ? 'android'
        : RegExp(r'iPhone|iPad|iPod').hasMatch(ua)
        ? 'ios'
        : ua.contains('Mac OS X') || ua.contains('Macintosh')
        ? 'macos'
        : ua.contains('Linux')
        ? 'linux'
        : 'other';
    return LiveBackgroundRuntimeMetadata._(
      Map.unmodifiable({
        'build_commit': RegExp(r'^[0-9a-f]{40}$').hasMatch(buildCommit)
            ? buildCommit
            : null,
        'build_number': RegExp(r'^[0-9]{1,32}$').hasMatch(buildNumber)
            ? buildNumber
            : null,
        'browser_family': browser,
        'browser_major': major,
        'os_family': os,
        'os_major': null,
      }),
    );
  }

  factory LiveBackgroundRuntimeMetadata.current() {
    try {
      return LiveBackgroundRuntimeMetadata.fromUserAgent(
        runtime_platform.readLiveBackgroundUserAgent(),
      );
    } catch (_) {
      return LiveBackgroundRuntimeMetadata.fromUserAgent(null);
    }
  }
}

class LiveBackgroundEffectFailure implements Exception {
  const LiveBackgroundEffectFailure(this.failure);
  final LiveBackgroundFailure failure;
}

LiveBackgroundFailure classifyLiveBackgroundFailure(Object error) {
  if (error is LiveBackgroundEffectFailure) return error.failure;
  if (error is TimeoutException || error is TimeoutFailure) {
    return LiveBackgroundFailure.timeout;
  }
  if (error is UnauthorizedFailure) return LiveBackgroundFailure.unauthorized;
  if (error is NetworkFailure) return LiveBackgroundFailure.network;
  if (error is ValidationFailure || error is FormatException) {
    return LiveBackgroundFailure.validation;
  }
  if (error is ServerFailure) return LiveBackgroundFailure.server;
  if (error is DioException) {
    if (const {
      DioExceptionType.connectionTimeout,
      DioExceptionType.sendTimeout,
      DioExceptionType.receiveTimeout,
    }.contains(error.type)) {
      return LiveBackgroundFailure.timeout;
    }
    final status = error.response?.statusCode;
    if (status == 401 || status == 403) {
      return LiveBackgroundFailure.unauthorized;
    }
    if (status != null && status >= 500) return LiveBackgroundFailure.server;
    if (status != null && status >= 400) {
      return LiveBackgroundFailure.validation;
    }
    return LiveBackgroundFailure.network;
  }
  return LiveBackgroundFailure.unexpected;
}

class LiveBackgroundRuntimeRepository {
  LiveBackgroundRuntimeRepository(
    this.client, {
    bool Function()? isCurrent,
    LiveBackgroundRuntimeMetadata Function()? runtimeMetadata,
  }) : _isCurrent = isCurrent ?? _alwaysCurrent,
       _runtimeMetadata =
           runtimeMetadata ?? LiveBackgroundRuntimeMetadata.current;
  final ApiClient client;
  final bool Function() _isCurrent;
  final LiveBackgroundRuntimeMetadata Function() _runtimeMetadata;
  bool _diagnosticsV2 = false;
  bool get supportsDiagnosticsV2 => isCurrent && _diagnosticsV2;
  LiveBackgroundRuntimeMetadata _captureRuntimeMetadata() {
    try {
      return _runtimeMetadata();
    } catch (_) {
      return LiveBackgroundRuntimeMetadata.fromUserAgent(null);
    }
  }

  final Set<CancelToken> _diagnosticRequests = {};
  final Set<CancelToken> _preflightRequests = {};
  bool _closed = false;
  static bool _alwaysCurrent() => true;
  bool get isCurrent {
    if (_closed) return false;
    try {
      return _isCurrent();
    } catch (_) {
      return false;
    }
  }

  void dispose() {
    _closed = true;
    for (final request in _diagnosticRequests.toList()) {
      request.cancel();
    }
    _diagnosticRequests.clear();
    for (final request in _preflightRequests.toList()) {
      request.cancel();
    }
    _preflightRequests.clear();
  }

  static const surfacePath = '/api/teacher-presence/assets/effects/surface';
  static const diagnosticsPath =
      '/api/teacher-presence/assets/effects/diagnostics';
  static const diagnosticsV2Path = '$diagnosticsPath/v2';
  static const preflightSurfacePath =
      '/api/teacher-presence/assets/effects/preflight/surface';
  static const fallbackWarningSurfacePath =
      '/api/teacher-presence/assets/effects/fallback-warning/surface';

  Future<LiveBackgroundSurface> fetchSurface() =>
      client.get<LiveBackgroundSurface>(
        surfacePath,
        parser: LiveBackgroundSurface.fromJson,
      );

  Future<LiveBackgroundFallbackWarningSurface> fetchFallbackWarningSurface({
    CancelToken? cancelToken,
  }) async {
    if (!isCurrent) {
      throw const LiveBackgroundEffectFailure(
        LiveBackgroundFailure.unavailable,
      );
    }
    final token = cancelToken ?? CancelToken();
    _preflightRequests.add(token);
    try {
      final response = await client.raw
          .get<Object?>(
            fallbackWarningSurfacePath,
            cancelToken: token,
            options: Options(
              receiveTimeout: const Duration(seconds: 5),
              extra: {
                'liveBackgroundFallbackWarning': true,
                'liveBackgroundFallbackWarningIsCurrent': () =>
                    isCurrent && !token.isCancelled,
              },
            ),
          )
          .timeout(
            const Duration(seconds: 5),
            onTimeout: () {
              token.cancel();
              throw TimeoutException('Optional warning surface expired');
            },
          );
      if (!isCurrent ||
          token.isCancelled ||
          response.data is! Map<String, dynamic>) {
        throw const FormatException('Fallback warning surface unavailable');
      }
      return LiveBackgroundFallbackWarningSurface.fromJson(
        response.data! as Map<String, dynamic>,
      );
    } finally {
      _preflightRequests.remove(token);
    }
  }

  Future<LiveBackgroundPreflightSurface> fetchPreflightSurface({
    CancelToken? cancelToken,
  }) async {
    if (!isCurrent) {
      throw const LiveBackgroundEffectFailure(
        LiveBackgroundFailure.unavailable,
      );
    }
    final token = cancelToken ?? CancelToken();
    _preflightRequests.add(token);
    try {
      final response = await client.raw
          .get<Object?>(
            preflightSurfacePath,
            cancelToken: token,
            options: Options(
              receiveTimeout: const Duration(seconds: 5),
              extra: {
                'liveBackgroundPreflight': true,
                'liveBackgroundPreflightIsCurrent': () =>
                    isCurrent && !token.isCancelled,
              },
            ),
          )
          .timeout(
            const Duration(seconds: 5),
            onTimeout: () {
              token.cancel();
              throw TimeoutException('Optional preflight surface expired');
            },
          );
      if (!isCurrent ||
          token.isCancelled ||
          response.data is! Map<String, dynamic>) {
        throw const FormatException('Preflight surface unavailable');
      }
      final surface = LiveBackgroundPreflightSurface.fromJson(
        response.data! as Map<String, dynamic>,
      );
      _diagnosticsV2 = true;
      return surface;
    } finally {
      _preflightRequests.remove(token);
    }
  }

  Future<void> sendDiagnostic(Map<String, Object?> event) =>
      _sendDiagnostic(diagnosticsPath, event);

  Future<void> sendDiagnosticV2(Map<String, Object?> event) =>
      _sendDiagnostic(diagnosticsV2Path, event);

  Future<void> _sendDiagnostic(String path, Map<String, Object?> event) async {
    if (!isCurrent) return;
    final cancelToken = CancelToken();
    _diagnosticRequests.add(cancelToken);
    try {
      await client.raw
          .post<void>(
            path,
            data: event,
            cancelToken: cancelToken,
            options: Options(
              sendTimeout: const Duration(seconds: 5),
              receiveTimeout: const Duration(seconds: 5),
              extra: {
                'liveBackgroundDiagnostic': true,
                'liveBackgroundDiagnosticIsCurrent': () =>
                    isCurrent && !cancelToken.isCancelled,
              },
            ),
          )
          .timeout(
            const Duration(seconds: 5),
            onTimeout: () {
              cancelToken.cancel();
              throw TimeoutException('Optional diagnostic expired');
            },
          );
    } catch (_) {
    } finally {
      _diagnosticRequests.remove(cancelToken);
    }
  }

  LiveBackgroundDiagnosticAttempt beginAttempt({
    required String mode,
    required String stage,
    bool retry = false,
    bool Function()? isCurrent,
  }) {
    return LiveBackgroundDiagnosticAttempt(
      this,
      mode: mode,
      stage: stage,
      retry: retry,
      isCurrent: isCurrent,
    );
  }
}

class LiveBackgroundDiagnosticAttempt {
  LiveBackgroundDiagnosticAttempt(
    this.repository, {
    required this.mode,
    required this.stage,
    bool retry = false,
    this.isCurrent,
  }) : usesV2 = repository.supportsDiagnosticsV2,
       _runtime = repository.supportsDiagnosticsV2
           ? repository._captureRuntimeMetadata()
           : null {
    if (retry) _send('retry');
    _send('started');
  }
  final LiveBackgroundRuntimeRepository repository;
  final String mode;
  final String stage;
  final bool Function()? isCurrent;
  final bool usesV2;
  final LiveBackgroundRuntimeMetadata? _runtime;
  final String id = const Uuid().v4();
  final Stopwatch _clock = Stopwatch()..start();
  int _sequence = 0;
  bool _finished = false;
  bool get isFinished => _finished;
  Map<String, Object?>? _firstFailure;
  Map<String, Object?>? get firstFailure => _firstFailure;

  void record(
    String event, {
    required String stage,
    String? mode,
    LiveBackgroundFailure? failure,
  }) {
    if (_finished) return;
    _send(event, stage: stage, mode: mode, failure: failure);
  }

  void finish(
    String event, {
    String? stage,
    String? mode,
    LiveBackgroundFailure? failure,
  }) {
    if (_finished) return;
    _finished = true;
    _send(event, stage: stage, mode: mode, failure: failure);
  }

  void _send(
    String event, {
    String? stage,
    String? mode,
    LiveBackgroundFailure? failure,
  }) {
    try {
      if (isCurrent != null && !isCurrent!()) return;
    } catch (_) {
      return;
    }
    final selectedStage = stage ?? this.stage;
    final selectedMode = mode ?? this.mode;
    const v1Stages = {
      'surface',
      'library',
      'image',
      'processor',
      'publish',
      'effect',
      'preparation',
    };
    const v2Stages = {
      ...v1Stages,
      'version',
      'support',
      'module',
      'wasm',
      'model',
      'segmentation',
      'composition',
      'output',
      'sender',
      'cleanup',
      'fallback',
    };
    const v1Events = {
      'started',
      'succeeded',
      'failed',
      'retry',
      'prepared',
      'superseded',
      'view_left',
    };
    const v2Failures = {
      LiveBackgroundFailure.processorTransform,
      LiveBackgroundFailure.frameStalled,
      LiveBackgroundFailure.trackEnded,
      LiveBackgroundFailure.cleanupFailed,
    };
    if (!repository.isCurrent ||
        _sequence >= 100 ||
        !(usesV2 ? v2Stages : v1Stages).contains(selectedStage) ||
        !(usesV2 ? {...v1Events, 'deferred'} : v1Events).contains(event) ||
        !{'none', 'blur', 'image'}.contains(selectedMode) ||
        (event == 'failed') != (failure != null) ||
        (!usesV2 && v2Failures.contains(failure))) {
      return;
    }
    final sequence = ++_sequence;
    final elapsed = _clock.elapsedMilliseconds.clamp(0, 86400000);
    if (usesV2 && failure != null && _firstFailure == null) {
      _firstFailure = Map.unmodifiable({
        'stage': selectedStage,
        'failure': failure.wireValue,
        'sequence': sequence,
        'elapsed_ms': elapsed,
      });
    }
    final payload = <String, Object?>{
      'attempt_id': id,
      'sequence': sequence,
      'elapsed_ms': elapsed,
      'stage': selectedStage,
      'event': event,
      'mode': selectedMode,
      if (failure != null) 'failure': failure.wireValue,
      if (usesV2) 'schema_version': 'live_background_diagnostics_v2',
      if (usesV2) 'runtime': _runtime!.toJson(),
      if (usesV2 && _firstFailure != null) 'first_failure': _firstFailure,
    };
    unawaited(
      usesV2
          ? repository.sendDiagnosticV2(payload)
          : repository.sendDiagnostic(payload),
    );
  }
}

final liveBackgroundRuntimeRepositoryProvider =
    Provider.autoDispose<LiveBackgroundRuntimeRepository>((ref) {
      final key = ref.watch(
        authSessionScopeProvider.select((scope) => scope.cacheKey),
      );
      final repository = LiveBackgroundRuntimeRepository(
        ref.watch(apiClientProvider),
        isCurrent: () => ref.read(authSessionScopeProvider).cacheKey == key,
      );
      ref.onDispose(repository.dispose);
      return repository;
    });

final liveBackgroundFallbackWarningSurfaceProvider =
    FutureProvider.autoDispose<LiveBackgroundFallbackWarningSurface>((
      ref,
    ) async {
      final sessionKey = ref.watch(
        authSessionScopeProvider.select((scope) => scope.cacheKey),
      );
      if (sessionKey == null) {
        throw const LiveBackgroundEffectFailure(
          LiveBackgroundFailure.unauthorized,
        );
      }
      final repository = ref.watch(liveBackgroundRuntimeRepositoryProvider);
      final surface = await repository.fetchFallbackWarningSurface();
      if (ref.read(authSessionScopeProvider).cacheKey != sessionKey) {
        throw const LiveBackgroundEffectFailure(
          LiveBackgroundFailure.unavailable,
        );
      }
      return surface;
    });

final liveBackgroundSurfaceProvider =
    StateNotifierProvider.autoDispose<
      LiveBackgroundSurfaceController,
      AsyncValue<LiveBackgroundSurface>
    >((ref) {
      final scope = ref.watch(authSessionScopeProvider);
      final repository = ref.watch(liveBackgroundRuntimeRepositoryProvider);
      final controller = LiveBackgroundSurfaceController(
        repository,
        sessionKey: scope.cacheKey,
        isCurrent: () =>
            ref.read(authSessionScopeProvider).cacheKey == scope.cacheKey,
      );
      return controller;
    });

class LiveBackgroundSurfaceController
    extends StateNotifier<AsyncValue<LiveBackgroundSurface>> {
  LiveBackgroundSurfaceController(
    this.repository, {
    required this.sessionKey,
    required this.isCurrent,
  }) : super(const AsyncLoading()) {
    _start();
  }
  final LiveBackgroundRuntimeRepository repository;
  final String? sessionKey;
  final bool Function() isCurrent;
  late Future<LiveBackgroundSurface> _future;
  LiveBackgroundDiagnosticAttempt? _surfaceAttempt;
  bool _closed = false;
  Future<LiveBackgroundSurface> get future => _future;

  void _start({bool retry = false}) {
    final previous = state;
    state = const AsyncLoading<LiveBackgroundSurface>().copyWithPrevious(
      previous,
    );
    _future = _fetch(retry: retry);
    _future.then(
      (surface) {
        if (!_closed && isCurrent()) state = AsyncData(surface);
      },
      onError: (Object error, StackTrace stack) {
        if (!_closed && isCurrent()) {
          state = AsyncError<LiveBackgroundSurface>(
            error,
            stack,
          ).copyWithPrevious(previous);
        }
      },
    );
  }

  Future<LiveBackgroundSurface> _fetch({required bool retry}) async {
    if (sessionKey == null) {
      throw const LiveBackgroundEffectFailure(
        LiveBackgroundFailure.unauthorized,
      );
    }
    final attempt = _surfaceAttempt = repository.beginAttempt(
      mode: 'none',
      stage: 'surface',
      retry: retry,
      isCurrent: () => !_closed && isCurrent(),
    );
    try {
      final surface = await repository.fetchSurface();
      if (_closed || !isCurrent()) {
        throw const LiveBackgroundEffectFailure(
          LiveBackgroundFailure.unavailable,
        );
      }
      attempt.finish('succeeded');
      return surface;
    } catch (error) {
      attempt.finish('failed', failure: classifyLiveBackgroundFailure(error));
      rethrow;
    }
  }

  Future<void> reload() async {
    if (_closed || state.isLoading || !isCurrent()) return;
    _start(retry: true);
    try {
      await _future;
    } catch (_) {
      /* Failure is rendered from state. */
    }
  }

  @override
  void dispose() {
    _surfaceAttempt?.finish('view_left');
    _closed = true;
    super.dispose();
  }
}
