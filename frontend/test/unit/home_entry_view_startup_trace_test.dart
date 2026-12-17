import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/home/home_entry_view_startup_trace.dart';

void main() {
  group('Home Entry View startup trace', () {
    late DebugPrintCallback originalDebugPrint;
    late List<Map<String, Object?>> events;

    setUp(() {
      originalDebugPrint = debugPrint;
      events = <Map<String, Object?>>[];
      debugPrint = (String? message, {int? wrapWidth}) {
        if (message == null || message.trim().isEmpty) return;
        final normalized = _stripConsolePrefix(message);
        events.add(Map<String, Object?>.from(jsonDecode(normalized) as Map));
      };
      AveliObservability.resetForTesting(
        startupTraceId: 'trace_home',
        sessionId: 'session_home',
        bootAttemptId: 'attempt_home',
      );
      HomeEntryViewStartupTrace.resetForTesting();
      HomeEntryViewStartupTrace.overrideEnabledForTesting(true);
    });

    tearDown(() {
      HomeEntryViewStartupTrace.overrideEnabledForTesting(null);
      HomeEntryViewStartupTrace.resetForTesting();
      debugPrint = originalDebugPrint;
    });

    test('emits dependency-ready evidence before release gate opens', () {
      HomeEntryViewStartupTrace.providerCompleted(
        authSessionCacheKey: 'auth-session',
        outcome: 'success',
        celestialEventCount: 2,
        visibleClassroomCount: 1,
      );

      expect(
        _event(events, 'home.timeline.data_ready')['release_gate_state'],
        'closed',
      );
      expect(
        _event(events, 'home.classroom.entry.data_ready')['release_gate_state'],
        'closed',
      );
      expect(
        _event(events, 'home.classroom.list.data_ready')['release_gate_state'],
        'closed',
      );
      expect(events.map((event) => event['startup_trace_id']).toSet(), {
        'trace_home',
      });
    });

    test('emits dependency-ready evidence after release gate opens', () {
      HomeEntryViewStartupTrace.dashboardRelease(
        reason: 'first_player_visible',
        reasonAllowed: true,
        releasedAt: DateTime.utc(2026, 7, 10),
      );
      HomeEntryViewStartupTrace.providerCompleted(
        authSessionCacheKey: 'auth-session',
        outcome: 'success',
        celestialEventCount: 1,
        visibleClassroomCount: 1,
      );

      expect(
        _event(events, 'home.timeline.data_ready')['release_gate_state'],
        'open',
      );
      expect(
        _event(events, 'home.classroom.entry.data_ready')['release_gate_state'],
        'open',
      );
    });

    test('emits terminal empty outcomes without visibility claims', () {
      HomeEntryViewStartupTrace.providerCompleted(
        authSessionCacheKey: 'auth-session',
        outcome: 'success',
        celestialEventCount: 0,
        visibleClassroomCount: 0,
      );

      expect(_event(events, 'home.timeline.empty')['outcome'], 'empty');
      expect(_event(events, 'home.classroom.entry.empty')['outcome'], 'empty');
      expect(_event(events, 'home.classroom.list.empty')['outcome'], 'empty');
      expect(
        events.map((event) => event['event']),
        isNot(contains('home.timeline.meaningful_visible')),
      );
    });

    test('reports disabled frontend observability config once per boot', () {
      HomeEntryViewStartupTrace.overrideEnabledForTesting(false);

      HomeEntryViewStartupTrace.reportFrontendObservabilityConfigForBoot();
      HomeEntryViewStartupTrace.reportFrontendObservabilityConfigForBoot();

      final configEvents = events
          .where(
            (event) =>
                event['event_name'] ==
                'boot.home_entry_view.frontend_observability_config',
          )
          .toList();
      expect(configEvents, hasLength(1));
      expect(configEvents.single['data'], <String, Object?>{
        'home_entry_view_frontend_observability_enabled': false,
        'source': 'test_override',
      });
      expect(configEvents.single['outcome'], 'disabled');
      expect(configEvents.single['startup_trace_id'], 'trace_home');
      expect(configEvents.single['session_id'], 'session_home');
      expect(configEvents.single['boot_attempt_id'], 'attempt_home');
    });

    test('reports enabled frontend observability config once per boot', () {
      HomeEntryViewStartupTrace.overrideEnabledForTesting(true);

      HomeEntryViewStartupTrace.reportFrontendObservabilityConfigForBoot();
      HomeEntryViewStartupTrace.reportFrontendObservabilityConfigForBoot();

      final configEvents = events
          .where(
            (event) =>
                event['event_name'] ==
                'boot.home_entry_view.frontend_observability_config',
          )
          .toList();
      expect(configEvents, hasLength(1));
      expect(configEvents.single['data'], <String, Object?>{
        'home_entry_view_frontend_observability_enabled': true,
        'source': 'test_override',
      });
      expect(configEvents.single['outcome'], 'enabled');
    });
  });
}

Map<String, Object?> _event(
  List<Map<String, Object?>> events,
  String eventName,
) {
  return events.singleWhere((event) => event['event'] == eventName);
}

String _stripConsolePrefix(String message) {
  var normalized = message.trim();
  if (normalized.startsWith('[BOOT]')) {
    normalized = normalized.substring('[BOOT]'.length).trim();
  }
  if (normalized.startsWith('[OBS]')) {
    normalized = normalized.substring('[OBS]'.length).trim();
  }
  return normalized;
}
