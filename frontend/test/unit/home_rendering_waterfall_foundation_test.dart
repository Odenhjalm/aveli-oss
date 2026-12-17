import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/features/home/observability/home_rendering_waterfall_foundation.dart';

void main() {
  group('Home Rendering Waterfall Foundation', () {
    setUp(() {
      BootLog.resetForTesting();
    });

    test('keeps the canonical component registry stable and unique', () {
      final registry = HomePresentationComponentRegistry.canonical;
      final ids = registry.ids;

      expect(ids, const <String>[
        HomeRenderingComponentIds.shell,
        HomeRenderingComponentIds.background,
        HomeRenderingComponentIds.brandHeader,
        HomeRenderingComponentIds.navigationControls,
        HomeRenderingComponentIds.ambientMediaRegion,
        HomeRenderingComponentIds.audioPending,
        HomeRenderingComponentIds.audioPlayer,
        HomeRenderingComponentIds.audioTerminal,
        HomeRenderingComponentIds.audioLogoImage,
        HomeRenderingComponentIds.audioTrackList,
        HomeRenderingComponentIds.dashboardReleaseGate,
        HomeRenderingComponentIds.entryViewArea,
        HomeRenderingComponentIds.celestialTimeline,
        HomeRenderingComponentIds.celestialTimelineEntry,
        HomeRenderingComponentIds.classroomEntry,
        HomeRenderingComponentIds.classroomList,
        HomeRenderingComponentIds.classroomListEntry,
        HomeRenderingComponentIds.continueLearning,
        HomeRenderingComponentIds.discoveryShowcase,
        HomeRenderingComponentIds.discoveryCard,
        HomeRenderingComponentIds.discoveryLoadingPlaceholder,
        HomeRenderingComponentIds.entryViewTerminalState,
        HomeRenderingComponentIds.refreshState,
      ]);
      expect(ids.toSet(), hasLength(ids.length));
      expect(
        registry.byId(HomeRenderingComponentIds.dashboardReleaseGate)?.name,
        'Dashboard Release Gate',
      );
      expect(
        registry.components.every(
          (component) => component.applicableBoundaries.isNotEmpty,
        ),
        isTrue,
      );
    });

    test('keeps registry structurally immutable from caller-owned lists', () {
      final originalComponents = <HomePresentationComponent>[
        _testComponent('home.test.one'),
      ];
      final registry = HomePresentationComponentRegistry(originalComponents);

      originalComponents.add(_testComponent('home.test.two'));

      expect(registry.ids, const <String>['home.test.one']);
      expect(
        () => registry.components.add(_testComponent('home.test.three')),
        throwsUnsupportedError,
      );
    });

    test('rejects duplicate component identities', () {
      expect(
        () => HomePresentationComponentRegistry(<HomePresentationComponent>[
          _testComponent('home.test.duplicate'),
          _testComponent('home.test.duplicate'),
        ]),
        throwsStateError,
      );
    });

    test('preserves deterministic registry ordering', () {
      final registry =
          HomePresentationComponentRegistry(<HomePresentationComponent>[
            _testComponent('home.test.first'),
            _testComponent('home.test.second'),
            _testComponent('home.test.third'),
          ]);

      expect(registry.ids, const <String>[
        'home.test.first',
        'home.test.second',
        'home.test.third',
      ]);
    });

    test('reconstructs trace identity, origin, and deterministic ordering', () {
      final waterfall = HomeRenderingWaterfallReconstructor().reconstruct(
        <Map<String, Object?>>[
          _bootEvent(
            'boot.dashboard_release',
            sequence: 4,
            monotonicMs: 40,
            data: const <String, Object?>{
              'release_reason': 'first_player_visible',
            },
          ),
          _bootEvent('boot.app_launch', sequence: 1, monotonicMs: 0),
          _bootEvent('boot.home_mount', sequence: 3, monotonicMs: 30),
          _bootEvent('boot.auth_start', sequence: 2, monotonicMs: 20),
        ],
      );

      expect(waterfall.traceIdentity?.startupTraceId, 'trace_hro');
      expect(waterfall.traceIdentity?.sessionId, 'session_hro');
      expect(waterfall.traceIdentity?.bootAttemptId, 'attempt_hro');
      expect(waterfall.traceOrigin?.evidence.eventName, 'boot.app_launch');
      expect(waterfall.timeline.map((event) => event.eventName), <String>[
        'boot.app_launch',
        'boot.auth_start',
        'boot.home_mount',
        'boot.dashboard_release',
      ]);
    });

    test('correlates existing Boot and Home evidence without fabrication', () {
      final rawEvents = <Map<String, Object?>>[
        _bootEvent('boot.app_launch', sequence: 1, monotonicMs: 0),
        _bootEvent('boot.home_mount', sequence: 2, monotonicMs: 10),
        _bootEvent(
          'boot.home_audio_request_complete',
          sequence: 3,
          monotonicMs: 20,
          data: const <String, Object?>{
            'backend_request_id': 'backend-home-audio',
            'backend_duration_ms': 12.5,
            'client_elapsed_ms': 18,
          },
        ),
        _bootEvent('boot.first_player_visible', sequence: 4, monotonicMs: 30),
        _bootEvent('boot.dashboard_release', sequence: 5, monotonicMs: 31),
      ];

      final waterfall = HomeRenderingWaterfallReconstructor().reconstruct(
        rawEvents,
      );

      expect(waterfall.timeline, hasLength(rawEvents.length));
      expect(
        waterfall.timeline.map((event) => event.sourceIndex).toSet(),
        <int>{0, 1, 2, 3, 4},
      );

      final homeMount = waterfall.timeline.singleWhere(
        (event) => event.eventName == 'boot.home_mount',
      );
      expect(
        homeMount.correlation.componentId,
        HomeRenderingComponentIds.shell,
      );
      expect(homeMount.correlation.buckets, <HomeRenderingAttributionBucket>[
        HomeRenderingAttributionBucket.frontendPresentation,
      ]);

      final audioComplete = waterfall.timeline.singleWhere(
        (event) => event.eventName == 'boot.home_audio_request_complete',
      );
      expect(
        audioComplete.correlation.componentId,
        HomeRenderingComponentIds.dashboardReleaseGate,
      );
      expect(audioComplete.correlation.backendRequestId, 'backend-home-audio');
      expect(
        audioComplete.correlation.buckets,
        contains(HomeRenderingAttributionBucket.httpTransport),
      );
      expect(
        audioComplete.correlation.buckets,
        contains(HomeRenderingAttributionBucket.backendProjection),
      );

      final playerVisible = waterfall.timeline.singleWhere(
        (event) => event.eventName == 'boot.first_player_visible',
      );
      expect(
        playerVisible.correlation.componentId,
        HomeRenderingComponentIds.audioPlayer,
      );
      expect(
        playerVisible.correlation.buckets,
        contains(HomeRenderingAttributionBucket.releaseGate),
      );
    });

    test('uses registered event-to-component mappings deterministically', () {
      final expectedMappings = <String, String>{
        'boot.home_mount': HomeRenderingComponentIds.shell,
        'boot.home_audio.section_mounted':
            HomeRenderingComponentIds.ambientMediaRegion,
        'boot.home_audio_request_start':
            HomeRenderingComponentIds.dashboardReleaseGate,
        'boot.home_audio_request_complete':
            HomeRenderingComponentIds.dashboardReleaseGate,
        'boot.queue_hydration': HomeRenderingComponentIds.dashboardReleaseGate,
        'boot.home_audio.engine_initialized':
            HomeRenderingComponentIds.dashboardReleaseGate,
        'boot.dashboard_release':
            HomeRenderingComponentIds.dashboardReleaseGate,
        'boot.first_player_visible': HomeRenderingComponentIds.audioPlayer,
      };
      final rawEvents = <Map<String, Object?>>[
        _bootEvent('boot.app_launch', sequence: 1, monotonicMs: 0),
        for (var index = 0; index < expectedMappings.length; index++)
          _bootEvent(
            expectedMappings.keys.elementAt(index),
            sequence: index + 2,
            monotonicMs: (index + 2) * 10,
          ),
        _bootEvent('boot.unregistered_event', sequence: 20, monotonicMs: 200),
      ];

      final waterfall = HomeRenderingWaterfallReconstructor().reconstruct(
        rawEvents,
      );

      for (final entry in expectedMappings.entries) {
        final event = waterfall.timeline.singleWhere(
          (event) => event.eventName == entry.key,
        );
        expect(event.correlation.componentId, entry.value);
      }
      final unknownEvent = waterfall.timeline.singleWhere(
        (event) => event.eventName == 'boot.unregistered_event',
      );
      expect(unknownEvent.correlation.componentId, isNull);
    });

    test(
      'represents applicable component boundaries as observability gaps',
      () {
        final waterfall = HomeRenderingWaterfallReconstructor().reconstruct(
          <Map<String, Object?>>[
            _bootEvent('boot.app_launch', sequence: 1, monotonicMs: 0),
            _bootEvent('boot.dashboard_release', sequence: 2, monotonicMs: 10),
          ],
        );

        final discoveryCard = waterfall.components.singleWhere(
          (row) => row.component.id == HomeRenderingComponentIds.discoveryCard,
        );
        expect(discoveryCard.evidence, isEmpty);
        expect(
          discoveryCard.gaps.map((gap) => gap.boundary).toSet(),
          discoveryCard.component.applicableBoundaries.toSet(),
        );
        expect(
          discoveryCard.gaps.every((gap) => gap.reason == 'observability_gap'),
          isTrue,
        );
        expect(
          waterfall.gaps.any(
            (gap) =>
                gap.componentId == HomeRenderingComponentIds.discoveryCard &&
                gap.boundary == HomeRenderingBoundary.meaningfulVisibility,
          ),
          isTrue,
        );
      },
    );

    test(
      'excludes decorative components from irrelevant interactivity gaps',
      () {
        final waterfall = HomeRenderingWaterfallReconstructor().reconstruct(
          <Map<String, Object?>>[
            _bootEvent('boot.app_launch', sequence: 1, monotonicMs: 0),
          ],
        );

        final background = waterfall.components.singleWhere(
          (row) => row.component.id == HomeRenderingComponentIds.background,
        );

        expect(
          background.component.applicableBoundaries,
          isNot(contains(HomeRenderingBoundary.interactiveOrTerminal)),
        );
        expect(
          background.gaps.map((gap) => gap.boundary),
          isNot(contains(HomeRenderingBoundary.interactiveOrTerminal)),
        );
      },
    );

    test('retains interactivity gaps for interactive components', () {
      final waterfall = HomeRenderingWaterfallReconstructor().reconstruct(
        <Map<String, Object?>>[
          _bootEvent('boot.app_launch', sequence: 1, monotonicMs: 0),
        ],
      );

      final navigationControls = waterfall.components.singleWhere(
        (row) =>
            row.component.id == HomeRenderingComponentIds.navigationControls,
      );

      expect(
        navigationControls.component.applicableBoundaries,
        contains(HomeRenderingBoundary.interactiveOrTerminal),
      );
      expect(
        navigationControls.gaps.map((gap) => gap.boundary),
        contains(HomeRenderingBoundary.interactiveOrTerminal),
      );
    });

    test('generates no gaps outside declared applicable boundaries', () {
      final waterfall = HomeRenderingWaterfallReconstructor().reconstruct(
        <Map<String, Object?>>[
          _bootEvent('boot.app_launch', sequence: 1, monotonicMs: 0),
        ],
      );

      for (final row in waterfall.components) {
        expect(row.component.applicableBoundaries, isNotEmpty);
        expect(
          row.gaps.map((gap) => gap.boundary).toSet(),
          row.component.applicableBoundaries.toSet(),
          reason: row.component.id,
        );
      }
    });

    test('records trace gaps when identity or origin evidence is absent', () {
      final waterfall = HomeRenderingWaterfallReconstructor().reconstruct(
        <Map<String, Object?>>[
          <String, Object?>{
            'event_name': 'boot.dashboard_release',
            'sequence': 1,
            'monotonic_ms': 10,
            'data': const <String, Object?>{},
          },
        ],
      );

      expect(waterfall.traceIdentity, isNull);
      expect(waterfall.traceOrigin, isNull);
      expect(
        waterfall.gaps.map((gap) => gap.reason),
        containsAll(<String>[
          'missing_home_trace_identity',
          'missing_canonical_home_trace_origin',
        ]),
      );
    });

    test(
      'accepts existing Home Entry View trace identity and timestamp fields',
      () {
        final waterfall = HomeRenderingWaterfallReconstructor().reconstruct(
          <Map<String, Object?>>[
            <String, Object?>{
              'event': 'home.entry_view.provider_first_watch',
              'startup_trace_id': 'trace_home_entry',
              'startup_session_id': 'session_home_entry',
              'boot_attempt_id': 'attempt_home_entry',
              'timestamp_ms': 12.5,
              'clock_source': 'dart_stopwatch_monotonic_ms',
              'wall_time_utc': '2026-07-10T00:00:00.000Z',
            },
          ],
        );

        expect(waterfall.traceIdentity?.startupTraceId, 'trace_home_entry');
        expect(waterfall.traceIdentity?.sessionId, 'session_home_entry');
        expect(waterfall.traceIdentity?.bootAttemptId, 'attempt_home_entry');
        expect(waterfall.timeline.single.monotonicMs, 12.5);
      },
    );

    test('marks Critical Path as explicitly not derived in HRO.1', () {
      final waterfall = HomeRenderingWaterfallReconstructor()
          .reconstruct(<Map<String, Object?>>[
            _bootEvent('boot.app_launch', sequence: 1, monotonicMs: 0),
            _bootEvent('boot.dashboard_release', sequence: 2, monotonicMs: 10),
          ]);

      expect(
        waterfall.criticalPath.status,
        HomeRenderingDerivedResultStatus.notDerived,
      );
      expect(waterfall.criticalPath.isDerived, isFalse);
      expect(waterfall.criticalPath.evidence, isEmpty);
      expect(waterfall.criticalPath.totalProvenDurationMs, isNull);

      final derivedEmpty = HomeRenderingCriticalPathResult.derived(
        evidence: const <HomeRenderingEvidenceReference>[],
        gaps: const <HomeRenderingGap>[],
      );
      expect(derivedEmpty.status, HomeRenderingDerivedResultStatus.derived);
      expect(derivedEmpty.isDerived, isTrue);
      expect(derivedEmpty.evidence, isEmpty);
    });

    test('marks Evidence Split as explicitly not derived in HRO.1', () {
      final waterfall = HomeRenderingWaterfallReconstructor()
          .reconstruct(<Map<String, Object?>>[
            _bootEvent('boot.app_launch', sequence: 1, monotonicMs: 0),
            _bootEvent('boot.dashboard_release', sequence: 2, monotonicMs: 10),
          ]);

      expect(
        waterfall.evidenceSplit.status,
        HomeRenderingDerivedResultStatus.notDerived,
      );
      expect(waterfall.evidenceSplit.isDerived, isFalse);
      expect(waterfall.evidenceSplit.entries, isEmpty);
      expect(waterfall.evidenceSplit.unattributedGaps, isEmpty);

      final derivedEmpty = HomeRenderingEvidenceSplitResult.derived();
      expect(derivedEmpty.status, HomeRenderingDerivedResultStatus.derived);
      expect(derivedEmpty.isDerived, isTrue);
      expect(derivedEmpty.entries, isEmpty);
    });

    test('reconstructs existing Home Ready BootLog traces', () {
      BootLog.init(
        bootId: 'boot_hro',
        startupTraceId: 'trace_hro_ready',
        sessionId: 'session_hro_ready',
        bootAttemptId: 'attempt_hro_ready',
        platform: 'test',
      );
      BootLog.event(
        'boot.auth_start',
        const <String, Object?>{},
        phase: BootPhase.securityBootstrap,
        owner: 'auth_controller',
        outcome: 'start',
      );
      BootLog.event(
        'boot.entry_state_request_complete',
        const <String, Object?>{
          'backend_request_id': 'entry-backend',
          'backend_duration_ms': 4.5,
          'client_elapsed_ms': 8,
          'can_enter_app': true,
        },
        phase: BootPhase.securityBootstrap,
        owner: 'entry_state_repository',
        outcome: 'complete',
      );
      BootLog.event(
        'boot.router.protected_home_resolution_complete',
        const <String, Object?>{'selected_route_path': '/'},
        phase: BootPhase.routeResolution,
        owner: 'app_router',
        outcome: 'complete',
      );
      BootLog.event(
        'boot.home_mount',
        const <String, Object?>{'surface_class': 'home'},
        phase: BootPhase.homeReady,
        owner: 'home_dashboard_page',
        outcome: 'mounted',
      );
      BootLog.event(
        'boot.home_audio_request_start',
        const <String, Object?>{'endpoint_id': 'home_audio'},
        phase: BootPhase.homeReady,
        owner: 'home_audio_controller',
        outcome: 'start',
      );
      BootLog.event(
        'boot.home_audio_request_complete',
        const <String, Object?>{
          'endpoint_id': 'home_audio',
          'backend_request_id': 'audio-backend',
          'backend_duration_ms': 12.5,
          'client_elapsed_ms': 20,
          'ready_item_count': 1,
        },
        phase: BootPhase.homeReady,
        owner: 'home_audio_controller',
        outcome: 'complete',
      );
      BootLog.event(
        'boot.queue_hydration',
        const <String, Object?>{'ready_queue_count': 1},
        phase: BootPhase.homeReady,
        owner: 'home_audio_session_controller',
        outcome: 'complete',
      );
      BootLog.event(
        'boot.first_player_visible',
        const <String, Object?>{'ready_queue_count': 1},
        phase: BootPhase.homeReady,
        owner: 'home_player_startup_metrics',
        outcome: 'visible',
      );
      BootLog.event(
        'boot.dashboard_release',
        const <String, Object?>{
          'release_reason': 'first_player_visible',
          'release_reason_allowed': true,
        },
        phase: BootPhase.homeReady,
        owner: 'home_player_startup_metrics',
        outcome: 'released',
      );

      final reconstructor = HomeRenderingWaterfallReconstructor();
      final waterfall = reconstructor.reconstructFromBootLog();

      expect(waterfall.traceIdentity?.startupTraceId, 'trace_hro_ready');
      expect(waterfall.traceOrigin?.evidence.eventName, 'boot.app_launch');
      expect(waterfall.hasHomeReadyEvidence, isTrue);
      expect(
        waterfall.timeline.map((event) => event.eventName),
        containsAllInOrder(<String>[
          'boot.app_launch',
          'boot.auth_start',
          'boot.entry_state_request_complete',
          'boot.router.protected_home_resolution_complete',
          'boot.home_mount',
          'boot.home_audio_request_start',
          'boot.home_audio_request_complete',
          'boot.queue_hydration',
          'boot.first_player_visible',
          'boot.dashboard_release',
        ]),
      );

      final releaseGate = waterfall.components.singleWhere(
        (row) =>
            row.component.id == HomeRenderingComponentIds.dashboardReleaseGate,
      );
      expect(
        releaseGate.evidence.map((event) => event.eventName),
        containsAll(<String>[
          'boot.home_audio_request_start',
          'boot.home_audio_request_complete',
          'boot.queue_hydration',
          'boot.dashboard_release',
        ]),
      );
      expect(
        releaseGate.gaps.any(
          (gap) => gap.boundary == HomeRenderingBoundary.dependencyReady,
        ),
        isTrue,
      );
      expect(
        releaseGate.gaps.any(
          (gap) => gap.boundary == HomeRenderingBoundary.meaningfulVisibility,
        ),
        isFalse,
      );
    });

    test(
      'reconstructs from existing JSONL export without changing evidence',
      () {
        final rawEvents = <Map<String, Object?>>[
          _bootEvent('boot.app_launch', sequence: 1, monotonicMs: 0),
          _bootEvent('boot.home_mount', sequence: 2, monotonicMs: 10),
          _bootEvent('boot.dashboard_release', sequence: 3, monotonicMs: 20),
        ];
        final jsonLines = rawEvents.map(jsonEncode).join('\n');

        final reconstructor = HomeRenderingWaterfallReconstructor();
        final rawWaterfall = reconstructor.reconstruct(rawEvents);
        final jsonWaterfall = reconstructor.reconstructJsonLines(jsonLines);

        expect(jsonWaterfall.timeline, hasLength(rawEvents.length));
        expect(jsonWaterfall.timeline.map((event) => event.eventName), <String>[
          'boot.app_launch',
          'boot.home_mount',
          'boot.dashboard_release',
        ]);
        expect(jsonWaterfall.hasHomeReadyEvidence, isTrue);
        expect(
          jsonWaterfall.timeline.map((event) => event.eventName),
          rawWaterfall.timeline.map((event) => event.eventName),
        );
        expect(
          jsonWaterfall.timeline.map((event) => event.correlation.componentId),
          rawWaterfall.timeline.map((event) => event.correlation.componentId),
        );
        expect(
          jsonWaterfall.components.map((row) => row.component.id),
          rawWaterfall.components.map((row) => row.component.id),
        );
        expect(
          jsonWaterfall.gaps.map(
            (gap) => <Object?>[gap.componentId, gap.boundary, gap.reason],
          ),
          rawWaterfall.gaps.map(
            (gap) => <Object?>[gap.componentId, gap.boundary, gap.reason],
          ),
        );
      },
    );
  });
}

HomePresentationComponent _testComponent(
  String id, {
  Iterable<HomeRenderingBoundary> applicableBoundaries =
      const <HomeRenderingBoundary>[HomeRenderingBoundary.constructionBegin],
}) {
  return HomePresentationComponent(
    id: id,
    name: id,
    responsibility: 'Test component.',
    applicableBoundaries: applicableBoundaries,
  );
}

Map<String, Object?> _bootEvent(
  String eventName, {
  required int sequence,
  required double monotonicMs,
  Map<String, Object?> data = const <String, Object?>{},
}) {
  return <String, Object?>{
    'schema_version': 'global_observability_v1',
    'event_name': eventName,
    'category': 'BOOT',
    'phase': BootPhase.homeReady,
    'owner': 'hro_test',
    'startup_trace_id': 'trace_hro',
    'session_id': 'session_hro',
    'boot_attempt_id': 'attempt_hro',
    'start_type': 'cold',
    'platform': 'test',
    'boot_id': 'boot_hro',
    'sequence': sequence,
    'monotonic_ms': monotonicMs,
    'wall_time_utc': '2026-07-10T00:00:00.000Z',
    'outcome': eventName.endsWith('_start') ? 'start' : 'complete',
    'data': data,
  };
}
