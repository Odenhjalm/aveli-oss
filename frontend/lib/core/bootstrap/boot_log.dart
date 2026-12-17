import 'package:flutter/foundation.dart';

import 'package:aveli/core/observability/aveli_observability.dart';

final class BootPhase {
  const BootPhase._();

  static const nativeStartup = 'phase_0_native_startup';
  static const securityBootstrap = 'phase_1_security_bootstrap';
  static const routeResolution = 'phase_2_route_resolution';
  static const firstRender = 'phase_3_first_render';
  static const homeReady = 'phase_4_home_ready';
  static const deferredServices = 'phase_5_deferred_services';

  static const all = <String>{
    nativeStartup,
    securityBootstrap,
    routeResolution,
    firstRender,
    homeReady,
    deferredServices,
  };
}

final class BuildProvenance {
  const BuildProvenance._();

  static const commitSha = String.fromEnvironment('BUILD_COMMIT_SHA');
  static const buildNumber = String.fromEnvironment('BUILD_NUMBER');

  static Map<String, Object?> asBootFields() => <String, Object?>{
    'build_commit_sha': commitSha.isEmpty ? null : commitSha,
    'build_number': buildNumber.isEmpty ? null : buildNumber,
  };
}

class BootLog {
  BootLog._();

  static const startupTraceHeader = AveliObservability.startupTraceHeader;
  static const startupSessionHeader = AveliObservability.startupSessionHeader;
  static const bootAttemptHeader = AveliObservability.bootAttemptHeader;

  static String get bootId => AveliObservability.bootId;
  static String get startupTraceId => AveliObservability.startupTraceId;
  static String get sessionId => AveliObservability.sessionId;
  static String get bootAttemptId => AveliObservability.bootAttemptId;
  static String get startType => AveliObservability.startType;
  static String get platform => AveliObservability.platform;

  static Map<String, String> get traceHeaders => <String, String>{
    startupTraceHeader: startupTraceId,
    startupSessionHeader: sessionId,
    bootAttemptHeader: bootAttemptId,
  };

  static void init({
    required String bootId,
    String startType = 'cold',
    String? platform,
    String? startupTraceId,
    String? sessionId,
    String? bootAttemptId,
  }) {
    AveliObservability.initBootTrace(
      bootId: bootId,
      startType: startType,
      platform: platform,
      startupTraceId: startupTraceId,
      sessionId: sessionId,
      bootAttemptId: bootAttemptId,
    );
    event(
      'boot.app_launch',
      BuildProvenance.asBootFields(),
      phase: BootPhase.nativeStartup,
      owner: 'app_bootstrap',
      outcome: 'start',
    );
  }

  static void transition({
    required String from,
    required String to,
    Map<String, Object?> data = const {},
    String phase = BootPhase.nativeStartup,
    String owner = 'boot_log',
  }) {
    event(
      'boot.runtime.transition',
      {'from': from, 'to': to, 'transition_data': data},
      phase: phase,
      owner: owner,
      outcome: 'transition',
    );
  }

  static void event(
    String type,
    Map<String, Object?> data, {
    int level = 800,
    String phase = BootPhase.nativeStartup,
    String owner = 'boot_log',
    String outcome = 'mark',
  }) {
    AveliObservability.emit(
      eventName: _canonicalEventName(type),
      category: ObservabilityCategory.boot,
      phase: BootPhase.all.contains(phase) ? phase : BootPhase.nativeStartup,
      owner: owner,
      outcome: outcome,
      level: level,
      data: data,
      consolePrefix: '[BOOT]',
    );
  }

  static List<Map<String, Object?>> eventsSnapshot() {
    return AveliObservability.eventsSnapshot(
      category: ObservabilityCategory.boot,
    );
  }

  static Map<String, Object?> exportTrace() {
    return <String, Object?>{
      'startup_trace_id': startupTraceId,
      'session_id': sessionId,
      'boot_attempt_id': bootAttemptId,
      'start_type': startType,
      'platform': platform,
      'boot_id': bootId,
      'events': eventsSnapshot(),
    };
  }

  static String exportTraceJsonLines() {
    return AveliObservability.exportJsonLines(
      category: ObservabilityCategory.boot,
    );
  }

  @visibleForTesting
  static void resetForTesting({
    String bootId = 'boot_test',
    String startupTraceId = 'trace_test',
    String sessionId = 'session_test',
    String bootAttemptId = 'attempt_test',
    String startType = 'cold',
    String platform = 'test',
  }) {
    AveliObservability.resetForTesting(
      bootId: bootId,
      startupTraceId: startupTraceId,
      sessionId: sessionId,
      bootAttemptId: bootAttemptId,
      startType: startType,
      platform: platform,
    );
  }

  static String _canonicalEventName(String type) {
    if (type.startsWith('boot.')) return type;
    return 'boot.$type';
  }
}
