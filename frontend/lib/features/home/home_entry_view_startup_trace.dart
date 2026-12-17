import 'dart:convert';

import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';

import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/core/observability/aveli_observability.dart';

final class HomeEntryViewStartupTrace {
  HomeEntryViewStartupTrace._();

  static const _aveliFlag = bool.fromEnvironment(
    'AVELI_HOME_ENTRY_VIEW_OBSERVABILITY_ENABLED',
  );
  static const _shortFlag = bool.fromEnvironment(
    'HOME_ENTRY_VIEW_OBSERVABILITY_ENABLED',
  );

  static const _runtimeQueryParameter = 'perf';

  static bool _runtimeEnabled = false;
  static bool _runtimeActivationResolved = false;
  static String? _runtimeActivationSource;

  static final Stopwatch _clock = Stopwatch()..start();
  static String? _requestId;
  static String? _authSessionId;
  static bool? _enabledOverrideForTesting;
  static bool _frontendObservabilityConfigReported = false;
  static bool _dashboardReleased = false;
  static bool _providerFirstWatchEmitted = false;
  static bool _timelineDependencyReadyEmitted = false;
  static bool _timelineEligibleEmitted = false;
  static bool _timelineFirstRenderEmitted = false;
  static bool _timelineMeaningfulVisibilityEmitted = false;
  static bool _timelineInteractiveEmitted = false;
  static bool _timelineTerminalEmitted = false;
  static bool _classroomEntryDependencyReadyEmitted = false;
  static bool _classroomListDependencyReadyEmitted = false;
  static bool _classroomEntryEligibleEmitted = false;
  static bool _classroomFirstRenderEmitted = false;
  static bool _classroomEntryMeaningfulVisibilityEmitted = false;
  static bool _classroomEntryInteractiveEmitted = false;
  static bool _classroomEntryTerminalEmitted = false;
  static bool _classroomListEligibleEmitted = false;
  static bool _classroomListFirstRenderEmitted = false;
  static bool _classroomListMeaningfulVisibilityEmitted = false;
  static bool _classroomListInteractiveEmitted = false;
  static bool _classroomListTerminalEmitted = false;

  static bool get enabled {
    final override = _enabledOverrideForTesting;
    if (override != null) return override;
    if (_aveliFlag || _shortFlag) return true;
    return _runtimeEnabled;
  }

  static String get enabledSource {
    if (_enabledOverrideForTesting != null) return 'test_override';
    if (_aveliFlag || _shortFlag) return 'compile_time';
    if (_runtimeEnabled) return _runtimeActivationSource ?? 'query_param';
    return 'off';
  }

  static void resolveRuntimeActivation() {
    if (_runtimeActivationResolved) return;
    _runtimeActivationResolved = true;
    if (!kIsWeb) return;
    try {
      final base = Uri.base;
      if (_isTruthy(base.queryParameters[_runtimeQueryParameter])) {
        _runtimeEnabled = true;
        _runtimeActivationSource = 'query_param';
        return;
      }
      if (_isTruthy(_fragmentQueryValue(base.fragment, _runtimeQueryParameter))) {
        _runtimeEnabled = true;
        _runtimeActivationSource = 'query_param';
      }
    } catch (_) {
      _runtimeEnabled = false;
      _runtimeActivationSource = null;
    }
  }

  static bool _isTruthy(String? value) {
    if (value == null) return false;
    return switch (value.trim().toLowerCase()) {
      '1' || 'true' || 'yes' || 'on' => true,
      _ => false,
    };
  }

  static String? _fragmentQueryValue(String fragment, String key) {
    if (fragment.isEmpty) return null;
    final queryStart = fragment.indexOf('?');
    if (queryStart < 0) return null;
    final query = fragment.substring(queryStart + 1);
    if (query.isEmpty) return null;
    try {
      return Uri.splitQueryString(query)[key];
    } catch (_) {
      return null;
    }
  }

  static void reportFrontendObservabilityConfigForBoot() {
    if (_frontendObservabilityConfigReported) return;
    _frontendObservabilityConfigReported = true;
    resolveRuntimeActivation();
    final enabledState = enabled;
    BootLog.event(
      'boot.home_entry_view.frontend_observability_config',
      <String, Object?>{
        'home_entry_view_frontend_observability_enabled': enabledState,
        'source': enabledSource,
      },
      phase: BootPhase.nativeStartup,
      owner: 'home_entry_view_startup_trace',
      outcome: enabledState ? 'enabled' : 'disabled',
    );
  }

  static String? reserveRequestId() {
    if (!enabled) return null;
    final requestId = AveliObservability.newRequestId();
    _requestId = requestId;
    return requestId;
  }

  static void dashboardRelease({
    required String reason,
    required bool reasonAllowed,
    required DateTime releasedAt,
  }) {
    _dashboardReleased = true;
    _emit(
      'home.dashboard_release',
      fields: <String, Object?>{
        'release_reason': reason,
        'release_reason_allowed': reasonAllowed,
        'released_at': releasedAt.toUtc().toIso8601String(),
      },
    );
  }

  static void providerCreated({String? authSessionCacheKey}) {
    _emit(
      'home.entry_view.provider_created',
      authSessionCacheKey: authSessionCacheKey,
    );
  }

  static void providerFirstWatch({String? authSessionCacheKey}) {
    if (_providerFirstWatchEmitted) return;
    _providerFirstWatchEmitted = true;
    _emit(
      'home.entry_view.provider_first_watch',
      authSessionCacheKey: authSessionCacheKey,
    );
  }

  static void fetchStarted({String? authSessionCacheKey}) {
    _emit(
      'home.entry_view.fetch_started',
      authSessionCacheKey: authSessionCacheKey,
    );
  }

  static void httpRequestStarted({String? requestId}) {
    _rememberRequestId(requestId);
    _emit('home.entry_view.http_request_started', requestId: requestId);
  }

  static void httpResponseReceived({
    String? requestId,
    int? statusCode,
    int? clientElapsedMs,
    double? backendDurationMs,
    Map<String, Object?>? clientPhaseSplit,
  }) {
    _rememberRequestId(requestId);
    _emit(
      'home.entry_view.http_response_received',
      requestId: requestId,
      fields: <String, Object?>{
        if (statusCode != null) 'status_code': statusCode,
        if (clientElapsedMs != null) 'client_elapsed_ms': clientElapsedMs,
        if (backendDurationMs != null) 'backend_duration_ms': backendDurationMs,
        if (clientPhaseSplit != null) 'client_phase_split': clientPhaseSplit,
      },
    );
  }

  static void providerCompleted({
    String? authSessionCacheKey,
    required String outcome,
    int? celestialEventCount,
    int? visibleClassroomCount,
    Object? error,
  }) {
    _emit(
      'home.entry_view.provider_completed',
      authSessionCacheKey: authSessionCacheKey,
      fields: <String, Object?>{
        'outcome': outcome,
        if (celestialEventCount != null)
          'celestial_event_count': celestialEventCount,
        if (visibleClassroomCount != null)
          'visible_classroom_count': visibleClassroomCount,
        if (error != null) 'error_class': error.runtimeType.toString(),
      },
    );
    if (outcome == 'success') {
      final timelineEventCount = celestialEventCount ?? 0;
      final classroomCount = visibleClassroomCount ?? 0;
      celestialDependencyReady(eventCount: timelineEventCount);
      classroomDependencyReady(visibleClassroomCount: classroomCount);
      if (timelineEventCount <= 0) {
        timelineTerminal(outcome: 'empty', eventCount: timelineEventCount);
      }
      if (classroomCount <= 0) {
        classroomEntryTerminal(
          outcome: 'empty',
          visibleClassroomCount: classroomCount,
        );
        classroomListTerminal(
          outcome: 'empty',
          visibleClassroomCount: classroomCount,
        );
      }
    }
  }

  static void celestialDependencyReady({required int eventCount}) {
    if (_timelineDependencyReadyEmitted) return;
    _timelineDependencyReadyEmitted = true;
    _emit(
      'home.timeline.data_ready',
      fields: <String, Object?>{
        'event_count': eventCount,
        'release_gate_state': _releaseGateState,
      },
    );
  }

  static void timelineEligible({required int eventCount}) {
    if (_timelineEligibleEmitted) return;
    _timelineEligibleEmitted = true;
    _emit(
      'home.timeline.eligible',
      fields: <String, Object?>{'event_count': eventCount},
    );
  }

  static void timelineFirstRender({required int eventCount}) {
    if (_timelineFirstRenderEmitted) return;
    _timelineFirstRenderEmitted = true;
    _emit(
      'home.timeline.first_render',
      fields: <String, Object?>{'event_count': eventCount},
    );
  }

  static void timelineMeaningfulVisible({required int eventCount}) {
    if (_timelineMeaningfulVisibilityEmitted) return;
    _timelineMeaningfulVisibilityEmitted = true;
    _emit(
      'home.timeline.meaningful_visible',
      fields: <String, Object?>{'event_count': eventCount},
    );
  }

  static void timelineInteractive({
    required int eventCount,
    required int interactiveEventCount,
  }) {
    if (_timelineInteractiveEmitted) return;
    _timelineInteractiveEmitted = true;
    _emit(
      'home.timeline.interactive',
      fields: <String, Object?>{
        'event_count': eventCount,
        'interactive_event_count': interactiveEventCount,
      },
    );
  }

  static void timelineTerminal({
    required String outcome,
    required int eventCount,
    String? reason,
  }) {
    if (_timelineTerminalEmitted) return;
    _timelineTerminalEmitted = true;
    _emit(
      _terminalEventName('home.timeline', outcome),
      fields: <String, Object?>{
        'outcome': _terminalOutcome(outcome),
        'event_count': eventCount,
        if (reason != null) 'reason_code': reason,
      },
    );
  }

  static void classroomDependencyReady({required int visibleClassroomCount}) {
    if (!_classroomEntryDependencyReadyEmitted) {
      _classroomEntryDependencyReadyEmitted = true;
      _emit(
        'home.classroom.entry.data_ready',
        fields: <String, Object?>{
          'visible_classroom_count': visibleClassroomCount,
          'release_gate_state': _releaseGateState,
        },
      );
    }
    if (!_classroomListDependencyReadyEmitted) {
      _classroomListDependencyReadyEmitted = true;
      _emit(
        'home.classroom.list.data_ready',
        fields: <String, Object?>{
          'visible_classroom_count': visibleClassroomCount,
          'release_gate_state': _releaseGateState,
        },
      );
    }
  }

  static void classroomEntryEligible({required int visibleClassroomCount}) {
    if (_classroomEntryEligibleEmitted) return;
    _classroomEntryEligibleEmitted = true;
    _emit(
      'home.classroom.entry.eligible',
      fields: <String, Object?>{
        'visible_classroom_count': visibleClassroomCount,
      },
    );
  }

  static void classroomFirstRender({required int visibleClassroomCount}) {
    if (_classroomFirstRenderEmitted) return;
    _classroomFirstRenderEmitted = true;
    _emit(
      'home.classroom.first_render',
      fields: <String, Object?>{
        'visible_classroom_count': visibleClassroomCount,
      },
    );
  }

  static void classroomEntryMeaningfulVisible({
    required int visibleClassroomCount,
  }) {
    if (_classroomEntryMeaningfulVisibilityEmitted) return;
    _classroomEntryMeaningfulVisibilityEmitted = true;
    _emit(
      'home.classroom.entry.meaningful_visible',
      fields: <String, Object?>{
        'visible_classroom_count': visibleClassroomCount,
      },
    );
  }

  static void classroomEntryInteractive({required int visibleClassroomCount}) {
    if (_classroomEntryInteractiveEmitted) return;
    _classroomEntryInteractiveEmitted = true;
    _emit(
      'home.classroom.entry.interactive',
      fields: <String, Object?>{
        'visible_classroom_count': visibleClassroomCount,
      },
    );
  }

  static void classroomEntryTerminal({
    required String outcome,
    required int visibleClassroomCount,
    String? reason,
  }) {
    if (_classroomEntryTerminalEmitted) return;
    _classroomEntryTerminalEmitted = true;
    _emit(
      _terminalEventName('home.classroom.entry', outcome),
      fields: <String, Object?>{
        'outcome': _terminalOutcome(outcome),
        'visible_classroom_count': visibleClassroomCount,
        if (reason != null) 'reason_code': reason,
      },
    );
  }

  static void classroomListEligible({required int visibleClassroomCount}) {
    if (_classroomListEligibleEmitted) return;
    _classroomListEligibleEmitted = true;
    _emit(
      'home.classroom.list.eligible',
      fields: <String, Object?>{
        'visible_classroom_count': visibleClassroomCount,
      },
    );
  }

  static void classroomListFirstRender({required int visibleClassroomCount}) {
    if (_classroomListFirstRenderEmitted) return;
    _classroomListFirstRenderEmitted = true;
    _emit(
      'home.classroom.list.first_render',
      fields: <String, Object?>{
        'visible_classroom_count': visibleClassroomCount,
      },
    );
  }

  static void classroomListMeaningfulVisible({
    required int visibleClassroomCount,
  }) {
    if (_classroomListMeaningfulVisibilityEmitted) return;
    _classroomListMeaningfulVisibilityEmitted = true;
    _emit(
      'home.classroom.list.meaningful_visible',
      fields: <String, Object?>{
        'visible_classroom_count': visibleClassroomCount,
      },
    );
  }

  static void classroomListInteractive({
    required int visibleClassroomCount,
    required int interactiveClassroomCount,
  }) {
    if (_classroomListInteractiveEmitted) return;
    _classroomListInteractiveEmitted = true;
    _emit(
      'home.classroom.list.interactive',
      fields: <String, Object?>{
        'visible_classroom_count': visibleClassroomCount,
        'interactive_classroom_count': interactiveClassroomCount,
      },
    );
  }

  static void classroomListTerminal({
    required String outcome,
    required int visibleClassroomCount,
    String? reason,
  }) {
    if (_classroomListTerminalEmitted) return;
    _classroomListTerminalEmitted = true;
    _emit(
      _terminalEventName('home.classroom.list', outcome),
      fields: <String, Object?>{
        'outcome': _terminalOutcome(outcome),
        'visible_classroom_count': visibleClassroomCount,
        if (reason != null) 'reason_code': reason,
      },
    );
  }

  @visibleForTesting
  static void overrideEnabledForTesting(bool? enabled) {
    _enabledOverrideForTesting = enabled;
  }

  @visibleForTesting
  static void overrideRuntimeActivationForTesting(bool? enabled) {
    _runtimeActivationResolved = enabled != null;
    _runtimeEnabled = enabled ?? false;
    _runtimeActivationSource = enabled == true ? 'query_param' : null;
  }

  @visibleForTesting
  static bool debugResolvePerfParameter(Uri base) {
    if (_isTruthy(base.queryParameters[_runtimeQueryParameter])) return true;
    return _isTruthy(
      _fragmentQueryValue(base.fragment, _runtimeQueryParameter),
    );
  }

  @visibleForTesting
  static void resetForTesting() {
    _runtimeEnabled = false;
    _runtimeActivationResolved = false;
    _runtimeActivationSource = null;
    _clock
      ..stop()
      ..reset()
      ..start();
    _requestId = null;
    _authSessionId = null;
    _frontendObservabilityConfigReported = false;
    _dashboardReleased = false;
    _providerFirstWatchEmitted = false;
    _timelineDependencyReadyEmitted = false;
    _timelineEligibleEmitted = false;
    _timelineFirstRenderEmitted = false;
    _timelineMeaningfulVisibilityEmitted = false;
    _timelineInteractiveEmitted = false;
    _timelineTerminalEmitted = false;
    _classroomEntryDependencyReadyEmitted = false;
    _classroomListDependencyReadyEmitted = false;
    _classroomEntryEligibleEmitted = false;
    _classroomFirstRenderEmitted = false;
    _classroomEntryMeaningfulVisibilityEmitted = false;
    _classroomEntryInteractiveEmitted = false;
    _classroomEntryTerminalEmitted = false;
    _classroomListEligibleEmitted = false;
    _classroomListFirstRenderEmitted = false;
    _classroomListMeaningfulVisibilityEmitted = false;
    _classroomListInteractiveEmitted = false;
    _classroomListTerminalEmitted = false;
  }

  static String get _releaseGateState => _dashboardReleased ? 'open' : 'closed';

  static String _terminalOutcome(String outcome) {
    final normalized = outcome.trim().toLowerCase();
    return switch (normalized) {
      'empty' ||
      'hidden' ||
      'unavailable' ||
      'degraded' ||
      'terminal' => normalized,
      _ => 'terminal',
    };
  }

  static String _terminalEventName(String prefix, String outcome) {
    return '$prefix.${_terminalOutcome(outcome)}';
  }

  static void _emit(
    String event, {
    String? authSessionCacheKey,
    String? requestId,
    Map<String, Object?> fields = const <String, Object?>{},
  }) {
    if (!enabled) return;
    _rememberRequestId(requestId);
    final authSessionId = _authSessionFingerprint(authSessionCacheKey);
    if (authSessionId != null) {
      _authSessionId = authSessionId;
    }
    final payload = <String, Object?>{
      'event': event,
      'startup_trace_id': AveliObservability.startupTraceId,
      'boot_attempt_id': AveliObservability.bootAttemptId,
      'startup_session_id': AveliObservability.sessionId,
      if (_authSessionId != null) 'auth_session_id': _authSessionId,
      if (_requestId != null) 'request_id': _requestId,
      'timestamp_ms': _clock.elapsedMicroseconds / 1000.0,
      'clock_source': 'dart_stopwatch_monotonic_ms',
      'wall_time_utc': DateTime.now().toUtc().toIso8601String(),
      ..._withoutNulls(fields),
    };
    final encoded = jsonEncode(payload);
    if (kDebugMode) {
      debugPrint(encoded);
    } else {
      // ignore: avoid_print
      print(encoded);
    }
  }

  static void _rememberRequestId(String? requestId) {
    final normalized = requestId?.trim();
    if (normalized == null || normalized.isEmpty) return;
    _requestId = normalized;
  }

  static String? _authSessionFingerprint(String? cacheKey) {
    final normalized = cacheKey?.trim();
    if (normalized == null || normalized.isEmpty) return null;
    final digest = sha256.convert(utf8.encode(normalized)).toString();
    return 'auth_${digest.substring(0, 16)}';
  }

  static Map<String, Object?> _withoutNulls(Map<String, Object?> values) {
    return <String, Object?>{
      for (final entry in values.entries)
        if (entry.value != null) entry.key: entry.value,
    };
  }
}
