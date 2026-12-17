import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/features/home/observability/home_rendering_observatory.dart';
import 'package:aveli/features/home/observability/home_rendering_waterfall_foundation.dart';

void main() {
  group('Home Rendering Observatory', () {
    test('derives the Home Entry View waterfall from existing evidence', () {
      final report = HomeRenderingObservatory().investigate(
        _representativeTrace(),
      );

      expect(report.verification.passed, isTrue);
      expect(report.evidenceSplit.isDerived, isFalse);
      expect(report.criticalPath.isDerived, isFalse);

      final providerCreation = _dependency(
        report,
        'home_entry_provider_creation',
      );
      final httpTransport = _dependency(report, 'home_entry_http_transport');
      final frontendReady = _dependency(report, 'home_entry_frontend_ready');

      expect(providerCreation.provenDurationMs, 2);
      expect(
        providerCreation.bucket,
        HomeRenderingAttributionBucket.frontendProvider,
      );
      expect(httpTransport.provenDurationMs, 85);
      expect(
        httpTransport.bucket,
        HomeRenderingAttributionBucket.httpTransport,
      );
      expect(frontendReady.provenDurationMs, 5);

      final entryView = report.componentById(
        HomeRenderingComponentIds.entryViewArea,
      );
      expect(
        entryView.attributions.map((attribution) => attribution.bucket).toSet(),
        containsAll(<HomeRenderingAttributionBucket>{
          HomeRenderingAttributionBucket.frontendProvider,
          HomeRenderingAttributionBucket.httpTransport,
        }),
      );
      expect(entryView.hasMeaningfulVisibilityEvidence, isFalse);
    });

    test(
      'attributes Celestial Timeline projection and visibility evidence',
      () {
        final report = HomeRenderingObservatory().investigate(
          _representativeTrace(),
        );

        expect(
          _dependency(report, 'celestial_projection').provenDurationMs,
          32,
        );
        expect(
          _dependency(report, 'celestial_special_offers').bucket,
          HomeRenderingAttributionBucket.backendProjection,
        );

        final timeline = report.componentById(
          HomeRenderingComponentIds.celestialTimeline,
        );
        final entry = report.componentById(
          HomeRenderingComponentIds.celestialTimelineEntry,
        );

        expect(timeline.hasMeaningfulVisibilityEvidence, isTrue);
        expect(
          timeline.attributions.map((attribution) => attribution.boundary),
          containsAll(<HomeRenderingBoundary>[
            HomeRenderingBoundary.dependencyReady,
            HomeRenderingBoundary.constructionBegin,
            HomeRenderingBoundary.firstWidgetBuild,
            HomeRenderingBoundary.meaningfulVisibility,
            HomeRenderingBoundary.interactiveOrTerminal,
          ]),
        );
        expect(entry.evidence, isEmpty);
        expect(entry.hasMeaningfulVisibilityEvidence, isFalse);
        expect(
          timeline.dependencies.map((dependency) => dependency.id),
          containsAll(<String>[
            'celestial_projection',
            'celestial_next_lesson_release',
            'celestial_intro_explore',
            'celestial_intro_selection',
            'celestial_gatherings',
            'celestial_special_offers',
          ]),
        );
      },
    );

    test('attributes Classroom Entry and Classroom List evidence', () {
      final report = HomeRenderingObservatory().investigate(
        _representativeTrace(),
      );

      expect(_dependency(report, 'classrooms_projection').provenDurationMs, 20);
      expect(
        _dependency(report, 'classrooms_candidate_discovery').provenDurationMs,
        5,
      );
      expect(
        _dependency(report, 'classrooms_access_evaluation').provenDurationMs,
        9,
      );

      final classroomEntry = report.componentById(
        HomeRenderingComponentIds.classroomEntry,
      );
      final classroomList = report.componentById(
        HomeRenderingComponentIds.classroomList,
      );
      final classroomListEntry = report.componentById(
        HomeRenderingComponentIds.classroomListEntry,
      );

      expect(classroomEntry.hasMeaningfulVisibilityEvidence, isTrue);
      expect(
        classroomEntry.attributions.map((attribution) => attribution.boundary),
        containsAll(<HomeRenderingBoundary>[
          HomeRenderingBoundary.dependencyReady,
          HomeRenderingBoundary.constructionBegin,
          HomeRenderingBoundary.firstWidgetBuild,
          HomeRenderingBoundary.meaningfulVisibility,
          HomeRenderingBoundary.interactiveOrTerminal,
        ]),
      );
      expect(classroomList.hasMeaningfulVisibilityEvidence, isTrue);
      expect(
        classroomList.attributions.map((attribution) => attribution.boundary),
        containsAll(<HomeRenderingBoundary>[
          HomeRenderingBoundary.dependencyReady,
          HomeRenderingBoundary.constructionBegin,
          HomeRenderingBoundary.firstWidgetBuild,
          HomeRenderingBoundary.meaningfulVisibility,
          HomeRenderingBoundary.interactiveOrTerminal,
        ]),
      );
      expect(classroomListEntry.evidence, isEmpty);
      expect(classroomListEntry.hasMeaningfulVisibilityEvidence, isFalse);
    });

    test('represents every Home Presentation Component with explicit gaps', () {
      final report = HomeRenderingObservatory().investigate(
        _representativeTrace(),
      );
      final registryIds = HomePresentationComponentRegistry.canonical.ids;

      expect(
        report.components.map((component) => component.component.id),
        registryIds,
      );

      final background = report.componentById(
        HomeRenderingComponentIds.background,
      );
      expect(
        background.gaps.map((gap) => gap.boundary),
        isNot(contains(HomeRenderingBoundary.interactiveOrTerminal)),
      );

      final navigation = report.componentById(
        HomeRenderingComponentIds.navigationControls,
      );
      expect(
        navigation.gaps.map((gap) => gap.boundary),
        contains(HomeRenderingBoundary.interactiveOrTerminal),
      );

      final discoveryCard = report.componentById(
        HomeRenderingComponentIds.discoveryCard,
      );
      expect(discoveryCard.evidence, isEmpty);
      expect(
        discoveryCard.gaps.map((gap) => gap.boundary),
        contains(HomeRenderingBoundary.meaningfulVisibility),
      );
    });

    test('keeps Home Ready separate from Presentation Complete', () {
      final report = HomeRenderingObservatory().investigate(
        _representativeTrace(),
      );

      expect(
        report.homeReadyVersusPresentationComplete.homeReadyEvidence?.eventName,
        'boot.dashboard_release',
      );
      expect(
        report
            .homeReadyVersusPresentationComplete
            .presentationCompleteEvidence
            ?.eventName,
        isNull,
      );
      expect(report.homeReadyVersusPresentationComplete.deltaMs, isNull);
      expect(
        report.homeReadyVersusPresentationComplete.gaps.map(
          (gap) => gap.reason,
        ),
        contains('presentation_complete_not_proven'),
      );
      expect(report.blockingDependencies, isEmpty);
      expect(report.slowestComponents, isEmpty);
    });

    test(
      'reports terminal Home Entry View branches without inventing success',
      () {
        final report = HomeRenderingObservatory().investigate(
          <Map<String, Object?>>[
            _bootEvent('boot.app_launch', sequence: 1, monotonicMs: 0),
            _bootEvent('boot.dashboard_release', sequence: 2, monotonicMs: 10),
            _traceEvent(
              'home.entry_view.provider_completed',
              timestampMs: 15,
              outcome: 'error',
            ),
          ],
        );

        final terminal = report.componentById(
          HomeRenderingComponentIds.entryViewTerminalState,
        );

        expect(terminal.evidence, hasLength(1));
        expect(
          terminal.attributions.map((attribution) => attribution.state),
          contains(HomeRenderingPresentationState.terminal),
        );
      },
    );

    test('keeps first build distinct from meaningful visibility', () {
      final report = HomeRenderingObservatory()
          .investigate(<Map<String, Object?>>[
            _bootEvent('boot.app_launch', sequence: 1, monotonicMs: 0),
            _bootEvent('boot.dashboard_release', sequence: 2, monotonicMs: 10),
            _traceEvent('home.timeline.first_render', timestampMs: 20),
            _traceEvent('home.classroom.first_render', timestampMs: 21),
          ]);

      final timeline = report.componentById(
        HomeRenderingComponentIds.celestialTimeline,
      );
      final classroomEntry = report.componentById(
        HomeRenderingComponentIds.classroomEntry,
      );

      expect(timeline.hasMeaningfulVisibilityEvidence, isFalse);
      expect(classroomEntry.hasMeaningfulVisibilityEvidence, isFalse);
      expect(
        timeline.gaps.map((gap) => gap.boundary),
        contains(HomeRenderingBoundary.meaningfulVisibility),
      );
      expect(
        classroomEntry.gaps.map((gap) => gap.boundary),
        contains(HomeRenderingBoundary.meaningfulVisibility),
      );
    });

    test(
      'keeps Classroom Entry evidence distinct from Classroom List evidence',
      () {
        final report = HomeRenderingObservatory().investigate(
          <Map<String, Object?>>[
            _bootEvent('boot.app_launch', sequence: 1, monotonicMs: 0),
            _bootEvent('boot.dashboard_release', sequence: 2, monotonicMs: 10),
            _traceEvent('home.classroom.first_render', timestampMs: 20),
            _traceEvent(
              'home.classroom.entry.meaningful_visible',
              timestampMs: 21,
            ),
          ],
        );

        expect(
          report
              .componentById(HomeRenderingComponentIds.classroomEntry)
              .hasMeaningfulVisibilityEvidence,
          isTrue,
        );
        expect(
          report
              .componentById(HomeRenderingComponentIds.classroomList)
              .hasMeaningfulVisibilityEvidence,
          isFalse,
        );
      },
    );

    test('reconstructs report from JSONL evidence deterministically', () {
      final rawEvents = _representativeTrace();
      final jsonLines = rawEvents.map(jsonEncode).join('\n');

      final rawReport = HomeRenderingObservatory().investigate(rawEvents);
      final jsonReport = HomeRenderingObservatory().investigateJsonLines(
        jsonLines,
      );

      expect(
        jsonReport.dependencyWaterfall.map((row) => row.id),
        rawReport.dependencyWaterfall.map((row) => row.id),
      );
      expect(
        jsonReport.blockingDependencies.map((row) => row.id),
        rawReport.blockingDependencies.map((row) => row.id),
      );
      expect(
        jsonReport.observabilityGaps.map((gap) => gap.reason),
        rawReport.observabilityGaps.map((gap) => gap.reason),
      );
    });

    test('fails verification when supplied evidence contains private keys', () {
      final rawEvents = <Map<String, Object?>>[
        ..._representativeTrace(),
        _traceEvent(
          'home.entry_view.provider_completed',
          timestampMs: 200,
          fields: const <String, Object?>{'authorization_header': 'redacted'},
        ),
      ];

      final report = HomeRenderingObservatory().investigate(rawEvents);

      expect(report.verification.passed, isFalse);
      expect(
        report.verification.checks
            .singleWhere((check) => check.id == 'privacy_payload_keys')
            .passed,
        isFalse,
      );
      expect(
        report.productionValidationProcedure.privacyConstraints.join(' '),
        contains('tokens'),
      );
    });

    test('rejects mixed traces instead of pairing cross-trace evidence', () {
      final report = HomeRenderingObservatory()
          .investigate(<Map<String, Object?>>[
            _bootEvent('boot.app_launch', sequence: 1, monotonicMs: 0),
            _bootEvent('boot.dashboard_release', sequence: 2, monotonicMs: 5),
            _traceEvent(
              'home.entry_view.provider_first_watch',
              timestampMs: 10,
              startupTraceId: 'trace_a',
            ),
            _traceEvent(
              'home.entry_view.provider_created',
              timestampMs: 12,
              startupTraceId: 'trace_b',
            ),
          ]);

      expect(report.verification.passed, isFalse);
      expect(report.dependencyWaterfall, isEmpty);
      expect(
        report.observabilityGaps.map((gap) => gap.reason),
        contains('mixed_startup_trace_id'),
      );
      expect(
        report.verification.checks
            .singleWhere((check) => check.id == 'single_trace_scope')
            .passed,
        isFalse,
      );
    });

    test('rejects missing trace identity before deriving report evidence', () {
      final report = HomeRenderingObservatory().investigate(
        <Map<String, Object?>>[
          <String, Object?>{
            'event': 'home.entry_view.provider_first_watch',
            'timestamp_ms': 10,
            'clock_source': 'dart_stopwatch_monotonic_ms',
          },
        ],
      );

      expect(report.verification.passed, isFalse);
      expect(report.dependencyWaterfall, isEmpty);
      expect(
        report.observabilityGaps.map((gap) => gap.reason),
        contains('missing_trace_identity'),
      );
    });

    test('does not measure dependencies across incompatible clocks', () {
      final report = HomeRenderingObservatory()
          .investigate(<Map<String, Object?>>[
            _bootEvent('boot.app_launch', sequence: 1, monotonicMs: 0),
            _bootEvent('boot.dashboard_release', sequence: 2, monotonicMs: 5),
            _traceEvent(
              'home.entry_view.provider_first_watch',
              timestampMs: 10,
              clockSource: 'frontend_clock',
            ),
            _traceEvent(
              'home.entry_view.provider_created',
              timestampMs: 12,
              clockSource: 'backend_clock',
            ),
          ]);

      final providerCreation = _dependency(
        report,
        'home_entry_provider_creation',
      );
      expect(providerCreation.provenDurationMs, isNull);
      expect(
        providerCreation.gaps.map((gap) => gap.reason),
        contains('clock_alignment_gap'),
      );
    });

    test(
      'leaves Critical Path and Evidence Split not derived for HRO repair',
      () {
        final report = HomeRenderingObservatory().investigate(
          _representativeTrace(),
        );

        expect(report.criticalPath.isDerived, isFalse);
        expect(report.criticalPath.totalProvenDurationMs, isNull);
        expect(report.criticalPath.evidence, isEmpty);
        expect(report.evidenceSplit.isDerived, isFalse);
        expect(report.evidenceSplit.entries, isEmpty);
        expect(
          report.observabilityGaps.map((gap) => gap.reason),
          containsAll(<String>[
            'critical_path_not_derived',
            'evidence_split_not_derived',
          ]),
        );
      },
    );

    test(
      'does not infer Presentation Complete from provider or first render',
      () {
        final report = HomeRenderingObservatory().investigate(
          _representativeTrace(),
        );

        expect(
          report
              .homeReadyVersusPresentationComplete
              .presentationCompleteEvidence,
          isNull,
        );
        expect(report.homeReadyVersusPresentationComplete.isMeasured, isFalse);
      },
    );

    test('keeps dashboard release as ready evidence, not terminal state', () {
      final report = HomeRenderingObservatory().investigate(
        _representativeTrace(),
      );
      final gate = report.componentById(
        HomeRenderingComponentIds.dashboardReleaseGate,
      );
      final dashboardReleaseAttribution = gate.attributions.singleWhere(
        (attribution) =>
            attribution.evidence.eventName == 'boot.dashboard_release',
      );

      expect(
        dashboardReleaseAttribution.boundary,
        HomeRenderingBoundary.dependencyReady,
      );
      expect(
        dashboardReleaseAttribution.state,
        HomeRenderingPresentationState.ready,
      );
    });

    test('keeps evidence local to explicitly mapped components', () {
      final report = HomeRenderingObservatory()
          .investigate(<Map<String, Object?>>[
            ..._representativeTrace(),
            _traceEvent('home.unknown.prefix_match_complete', timestampMs: 150),
          ]);

      expect(
        report.componentById(HomeRenderingComponentIds.background).evidence,
        isEmpty,
      );
      expect(
        report.componentById(HomeRenderingComponentIds.audioLogoImage).evidence,
        isEmpty,
      );
      expect(
        report.componentById(HomeRenderingComponentIds.audioTrackList).evidence,
        isEmpty,
      );
      expect(
        report
            .componentById(HomeRenderingComponentIds.classroomListEntry)
            .evidence,
        isEmpty,
      );
      expect(
        report.components.any(
          (component) => component.evidence.any(
            (event) => event.eventName == 'home.unknown.prefix_match_complete',
          ),
        ),
        isFalse,
      );
    });

    test('detects private values under payload-shaped keys', () {
      final payloadFields = <String, Object?>{
        'value': 'student private value',
        'body': 'private body',
        'message': 'private message',
        'url': 'https://example.test/private-student-path',
        'metadata': const <String, Object?>{'value': 'nested private value'},
        'data': 'raw private payload',
      };

      for (final entry in payloadFields.entries) {
        final report = HomeRenderingObservatory().investigate(
          <Map<String, Object?>>[
            ..._representativeTrace(),
            _traceEvent(
              'home.entry_view.provider_completed',
              timestampMs: 200,
              fields: <String, Object?>{entry.key: entry.value},
            ),
          ],
        );

        expect(
          report.verification.checks
              .singleWhere((check) => check.id == 'privacy_payload_keys')
              .passed,
          isFalse,
          reason: 'payload-shaped field should be rejected: ${entry.key}',
        );
      }
    });

    test('allows policy-approved token presence classifications', () {
      final report = HomeRenderingObservatory().investigate(
        <Map<String, Object?>>[
          ..._representativeTrace(),
          _bootEvent(
            'boot.token_read_complete',
            sequence: 7,
            monotonicMs: 27,
            data: const <String, Object?>{
              'token_kind': 'access',
              'token_present': true,
              'length_bucket': 'short',
            },
          ),
        ],
      );

      expect(
        report.verification.checks
            .singleWhere((check) => check.id == 'privacy_payload_keys')
            .passed,
        isTrue,
      );
    });

    test('keeps JSONL and raw-map reconstruction equivalent after repair', () {
      final rawEvents = _representativeTrace();
      final jsonLines = rawEvents.map(jsonEncode).join('\n');

      final rawReport = HomeRenderingObservatory().investigate(rawEvents);
      final jsonReport = HomeRenderingObservatory().investigateJsonLines(
        jsonLines,
      );

      expect(
        jsonReport.components.map((component) => component.component.id),
        rawReport.components.map((component) => component.component.id),
      );
      expect(
        jsonReport.dependencyWaterfall.map((dependency) => dependency.id),
        rawReport.dependencyWaterfall.map((dependency) => dependency.id),
      );
      expect(
        jsonReport.evidenceSplit.isDerived,
        rawReport.evidenceSplit.isDerived,
      );
      expect(
        jsonReport.criticalPath.isDerived,
        rawReport.criticalPath.isDerived,
      );
    });
  });
}

HomeRenderingDependencyAttribution _dependency(
  HomeRenderingInvestigationReport report,
  String id,
) {
  return report.dependencyWaterfall.singleWhere(
    (dependency) => dependency.id == id,
  );
}

List<Map<String, Object?>> _representativeTrace() {
  return <Map<String, Object?>>[
    _bootEvent('boot.app_launch', sequence: 1, monotonicMs: 0),
    _bootEvent('boot.home_mount', sequence: 2, monotonicMs: 5),
    _bootEvent('boot.home_audio_request_start', sequence: 3, monotonicMs: 8),
    _bootEvent(
      'boot.home_audio_request_complete',
      sequence: 4,
      monotonicMs: 20,
      data: const <String, Object?>{'backend_duration_ms': 6},
    ),
    _bootEvent('boot.first_player_visible', sequence: 5, monotonicMs: 25),
    _bootEvent('boot.dashboard_release', sequence: 6, monotonicMs: 26),
    _traceEvent('home.dashboard_release', timestampMs: 26.5),
    _traceEvent('home.entry_view.provider_first_watch', timestampMs: 30),
    _traceEvent('home.entry_view.provider_created', timestampMs: 32),
    _traceEvent('home.entry_view.fetch_started', timestampMs: 35),
    _traceEvent(
      'home.entry_view.http_request_started',
      timestampMs: 40,
      requestId: 'request-home-entry',
    ),
    _traceEvent('home.entry_view.service_begin', timestampMs: 41),
    _traceEvent('home.entry_view.ongoing_courses.begin', timestampMs: 45),
    _traceEvent(
      'home.entry_view.ongoing_courses.end',
      timestampMs: 55,
      fields: const <String, Object?>{
        'row_count': 4,
        'ongoing_course_count': 2,
      },
    ),
    _traceEvent('home.entry_view.continue_learning.begin', timestampMs: 56),
    _traceEvent('home.entry_view.continue_learning.end', timestampMs: 62),
    _traceEvent('home.entry_view.celestial.begin', timestampMs: 63),
    _traceEvent(
      'home.entry_view.celestial.next_lesson_release.begin',
      timestampMs: 64,
    ),
    _traceEvent(
      'home.entry_view.celestial.next_lesson_release.end',
      timestampMs: 70,
    ),
    _traceEvent(
      'home.entry_view.celestial.intro_explore.begin',
      timestampMs: 71,
    ),
    _traceEvent('home.entry_view.celestial.intro_explore.end', timestampMs: 75),
    _traceEvent(
      'home.entry_view.celestial.intro_selection.begin',
      timestampMs: 76,
    ),
    _traceEvent(
      'home.entry_view.celestial.intro_selection.end',
      timestampMs: 80,
    ),
    _traceEvent('home.entry_view.celestial.gatherings.begin', timestampMs: 81),
    _traceEvent('home.entry_view.celestial.gatherings.end', timestampMs: 86),
    _traceEvent(
      'home.entry_view.celestial.special_offers.begin',
      timestampMs: 87,
    ),
    _traceEvent(
      'home.entry_view.celestial.special_offers.end',
      timestampMs: 92,
    ),
    _traceEvent(
      'home.entry_view.celestial.end',
      timestampMs: 95,
      fields: const <String, Object?>{'event_count': 3},
    ),
    _traceEvent('home.entry_view.classrooms.begin', timestampMs: 96),
    _traceEvent(
      'home.entry_view.classrooms.candidate_discovery.begin',
      timestampMs: 97,
    ),
    _traceEvent(
      'home.entry_view.classrooms.candidate_discovery.end',
      timestampMs: 102,
    ),
    _traceEvent(
      'home.entry_view.classrooms.access_evaluation.begin',
      timestampMs: 103,
    ),
    _traceEvent(
      'home.entry_view.classrooms.access_evaluation.end',
      timestampMs: 112,
      fields: const <String, Object?>{'visible_classroom_count': 2},
    ),
    _traceEvent(
      'home.entry_view.classrooms.projection_assembly.end',
      timestampMs: 114,
    ),
    _traceEvent(
      'home.entry_view.classrooms.end',
      timestampMs: 116,
      fields: const <String, Object?>{'visible_classroom_count': 2},
    ),
    _traceEvent(
      'home.entry_view.http_response_received',
      timestampMs: 125,
      requestId: 'request-home-entry',
      fields: const <String, Object?>{
        'status_code': 200,
        'client_elapsed_ms': 85,
        'backend_duration_ms': 75,
      },
    ),
    _traceEvent(
      'home.entry_view.provider_completed',
      timestampMs: 130,
      outcome: 'success',
      fields: const <String, Object?>{
        'celestial_event_count': 3,
        'visible_classroom_count': 2,
      },
    ),
    _traceEvent(
      'home.timeline.data_ready',
      timestampMs: 131,
      fields: const <String, Object?>{
        'event_count': 3,
        'release_gate_state': 'open',
      },
    ),
    _traceEvent(
      'home.classroom.entry.data_ready',
      timestampMs: 132,
      fields: const <String, Object?>{
        'visible_classroom_count': 2,
        'release_gate_state': 'open',
      },
    ),
    _traceEvent(
      'home.classroom.list.data_ready',
      timestampMs: 133,
      fields: const <String, Object?>{
        'visible_classroom_count': 2,
        'release_gate_state': 'open',
      },
    ),
    _traceEvent(
      'home.timeline.eligible',
      timestampMs: 139,
      fields: const <String, Object?>{'event_count': 3},
    ),
    _traceEvent(
      'home.timeline.first_render',
      timestampMs: 140,
      fields: const <String, Object?>{'event_count': 3},
    ),
    _traceEvent(
      'home.timeline.meaningful_visible',
      timestampMs: 141,
      fields: const <String, Object?>{'event_count': 3},
    ),
    _traceEvent(
      'home.timeline.interactive',
      timestampMs: 142,
      fields: const <String, Object?>{
        'event_count': 3,
        'interactive_event_count': 1,
      },
    ),
    _traceEvent(
      'home.classroom.entry.eligible',
      timestampMs: 144,
      fields: const <String, Object?>{'visible_classroom_count': 2},
    ),
    _traceEvent(
      'home.classroom.first_render',
      timestampMs: 145,
      fields: const <String, Object?>{'visible_classroom_count': 2},
    ),
    _traceEvent(
      'home.classroom.entry.meaningful_visible',
      timestampMs: 146,
      fields: const <String, Object?>{'visible_classroom_count': 2},
    ),
    _traceEvent(
      'home.classroom.entry.interactive',
      timestampMs: 147,
      fields: const <String, Object?>{'visible_classroom_count': 2},
    ),
    _traceEvent(
      'home.classroom.list.eligible',
      timestampMs: 150,
      fields: const <String, Object?>{'visible_classroom_count': 2},
    ),
    _traceEvent(
      'home.classroom.list.first_render',
      timestampMs: 151,
      fields: const <String, Object?>{'visible_classroom_count': 2},
    ),
    _traceEvent(
      'home.classroom.list.meaningful_visible',
      timestampMs: 152,
      fields: const <String, Object?>{'visible_classroom_count': 2},
    ),
    _traceEvent(
      'home.classroom.list.interactive',
      timestampMs: 153,
      fields: const <String, Object?>{
        'visible_classroom_count': 2,
        'interactive_classroom_count': 2,
      },
    ),
  ];
}

Map<String, Object?> _bootEvent(
  String eventName, {
  required int sequence,
  required double monotonicMs,
  String startupTraceId = 'trace_hro',
  String sessionId = 'session_hro',
  String bootAttemptId = 'attempt_hro',
  String clockSource = 'dart_stopwatch_monotonic_ms',
  Map<String, Object?> data = const <String, Object?>{},
}) {
  return <String, Object?>{
    'schema_version': 'global_observability_v1',
    'event_name': eventName,
    'category': 'BOOT',
    'phase': BootPhase.homeReady,
    'owner': 'hro_test',
    'startup_trace_id': startupTraceId,
    'session_id': sessionId,
    'boot_attempt_id': bootAttemptId,
    'start_type': 'cold',
    'platform': 'test',
    'boot_id': 'boot_hro',
    'sequence': sequence,
    'monotonic_ms': monotonicMs,
    'clock_source': clockSource,
    'wall_time_utc': '2026-07-10T00:00:00.000Z',
    'outcome': eventName.endsWith('_start') ? 'start' : 'complete',
    'data': data,
  };
}

Map<String, Object?> _traceEvent(
  String eventName, {
  required double timestampMs,
  String startupTraceId = 'trace_hro',
  String sessionId = 'session_hro',
  String bootAttemptId = 'attempt_hro',
  String clockSource = 'dart_stopwatch_monotonic_ms',
  String? requestId,
  String? outcome,
  Map<String, Object?> fields = const <String, Object?>{},
}) {
  return <String, Object?>{
    'event': eventName,
    'startup_trace_id': startupTraceId,
    'startup_session_id': sessionId,
    'boot_attempt_id': bootAttemptId,
    if (requestId != null) 'request_id': requestId,
    'timestamp_ms': timestampMs,
    'clock_source': clockSource,
    'wall_time_utc': '2026-07-10T00:00:00.000Z',
    if (outcome != null) 'outcome': outcome,
    ...fields,
  };
}
