import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/bootstrap/boot_log.dart';

const _mandatoryColdStartMetrics = <String>[
  'boot.app_launch',
  'boot.framework_ready',
  'boot.run_app_complete',
  'boot.auth_start',
  'boot.token_read_start',
  'boot.token_read_complete',
  'boot.entry_state_request_start',
  'boot.entry_state_request_complete',
  'boot.route_resolution_start',
  'boot.route_resolution_complete',
  'boot.first_render',
  'boot.home_mount',
  'boot.home_audio_request_start',
  'boot.home_audio_request_complete',
  'boot.queue_hydration',
  'boot.first_player_visible',
  'boot.dashboard_release',
  'boot.push_registration_start',
  'boot.push_registration_complete',
];

void main() {
  group('BootLog trace contract', () {
    setUp(() {
      BootLog.resetForTesting();
    });

    test('initializes canonical trace identity and app launch envelope', () {
      BootLog.init(
        bootId: 'boot_contract',
        startupTraceId: 'trace_contract',
        sessionId: 'session_contract',
        bootAttemptId: 'attempt_contract',
        platform: 'test',
      );

      final events = BootLog.eventsSnapshot();
      expect(events, hasLength(1));
      expect(events.single['event_name'], 'boot.app_launch');
      expect(events.single['startup_trace_id'], 'trace_contract');
      expect(events.single['session_id'], 'session_contract');
      expect(events.single['boot_attempt_id'], 'attempt_contract');
      expect(events.single['start_type'], 'cold');
      expect(events.single['platform'], 'test');
      expect(events.single['schema_version'], 'global_observability_v1');
      expect(events.single['category'], 'BOOT');
      expect(events.single['environment'], 'test');
      expect(events.single['app_surface'], 'test_app');
      expect(events.single['clock_source'], 'dart_stopwatch_monotonic_ms');
      expect(events.single['severity'], 'info');
      expect(events.single['phase'], BootPhase.nativeStartup);
      expect(events.single['owner'], 'app_bootstrap');
      expect(events.single['sequence'], 1);
      expect(events.single['trace'], {
        'startup_trace_id': 'trace_contract',
        'session_id': 'session_contract',
        'boot_attempt_id': 'attempt_contract',
      });
      expect(events.single['data'], isA<Map<String, Object?>>());
    });

    test('keeps sequence monotonic and payload privacy-safe', () {
      BootLog.event(
        'boot.token_read_complete',
        {
          'token_kind': 'access',
          'token_present': true,
          'raw_token': 'header.payload.signature',
          'profile_id': 'profile-123',
          'email': 'demo-9beb1ed@example.invalid',
          'display_name': 'Teacher Name',
          'signed_url':
              'https://storage.example.test/audio.mp3?token=abc&expires=1',
        },
        phase: BootPhase.securityBootstrap,
        owner: 'token_storage',
        outcome: 'complete',
      );
      BootLog.event(
        'boot.entry_state_request_complete',
        {'can_enter_app': true},
        phase: BootPhase.securityBootstrap,
        owner: 'entry_state_repository',
        outcome: 'complete',
      );

      final events = BootLog.eventsSnapshot();
      expect(events.map((event) => event['sequence']), [1, 2]);
      expect(
        (events.first['data']! as Map<String, Object?>)['raw_token'],
        '<redacted>',
      );
      expect(
        (events.first['data']! as Map<String, Object?>)['profile_id'],
        '<redacted>',
      );
      expect(
        (events.first['data']! as Map<String, Object?>)['email'],
        '<redacted>',
      );
      expect(
        (events.first['data']! as Map<String, Object?>)['display_name'],
        '<redacted>',
      );
      expect(
        (events.first['data']! as Map<String, Object?>)['signed_url'],
        '<redacted>',
      );
    });

    test('can export mandatory Cold Start Evidence Report v1 metrics', () {
      for (final metric in _mandatoryColdStartMetrics) {
        BootLog.event(
          metric,
          const <String, Object?>{},
          phase: _phaseFor(metric),
          owner: 'contract_test',
          outcome: metric.endsWith('start') ? 'start' : 'complete',
        );
      }

      final events = BootLog.eventsSnapshot();
      expect(
        events.map((event) => event['event_name']),
        _mandatoryColdStartMetrics,
      );
      expect(BootLog.exportTraceJsonLines().split('\n'), hasLength(19));
      expect(
        jsonDecode(BootLog.exportTraceJsonLines().split('\n').first),
        containsPair('startup_trace_id', 'trace_test'),
      );
    });

    test('exposes startup correlation headers', () {
      expect(BootLog.traceHeaders, {
        BootLog.startupTraceHeader: 'trace_test',
        BootLog.startupSessionHeader: 'session_test',
        BootLog.bootAttemptHeader: 'attempt_test',
      });
    });
  });
}

String _phaseFor(String metric) {
  if (metric == 'boot.app_launch' || metric == 'boot.framework_ready') {
    return BootPhase.nativeStartup;
  }
  if (metric == 'boot.run_app_complete') {
    return BootPhase.nativeStartup;
  }
  if (metric.startsWith('boot.token_') ||
      metric.startsWith('boot.entry_state_') ||
      metric == 'boot.auth_start') {
    return BootPhase.securityBootstrap;
  }
  if (metric.startsWith('boot.route_resolution_')) {
    return BootPhase.routeResolution;
  }
  if (metric == 'boot.first_render') {
    return BootPhase.firstRender;
  }
  if (metric.startsWith('boot.push_registration_')) {
    return BootPhase.deferredServices;
  }
  return BootPhase.homeReady;
}
