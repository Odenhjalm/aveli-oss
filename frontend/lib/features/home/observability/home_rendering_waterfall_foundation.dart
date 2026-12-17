import 'dart:convert';

import 'package:aveli/core/bootstrap/boot_log.dart';

enum HomeRenderingAttributionBucket {
  routeAuth('Route/Auth'),
  releaseGate('Release Gate'),
  frontendProvider('Frontend Provider'),
  httpTransport('HTTP Transport'),
  backendProjection('Backend Projection'),
  frontendPresentation('Frontend Presentation'),
  imageRenderInput('Image / Render Input'),
  unknownObservabilityGap('Unknown / Observability Gap');

  const HomeRenderingAttributionBucket(this.label);

  final String label;
}

enum HomeRenderingBoundary {
  constructionBegin('construction_begin'),
  dependencyWaiting('dependency_waiting'),
  dependencyReady('dependency_ready'),
  firstWidgetBuild('first_widget_build'),
  firstPaint('first_paint'),
  meaningfulVisibility('meaningful_visibility'),
  interactiveOrTerminal('interactive_or_terminal');

  const HomeRenderingBoundary(this.id);

  final String id;
}

final class HomeRenderingComponentIds {
  const HomeRenderingComponentIds._();

  static const shell = 'home.shell';
  static const background = 'home.background';
  static const brandHeader = 'home.brand_header';
  static const navigationControls = 'home.navigation_controls';
  static const ambientMediaRegion = 'home.ambient_media_region';
  static const audioPending = 'home.audio.pending';
  static const audioPlayer = 'home.audio.player';
  static const audioTerminal = 'home.audio.terminal';
  static const audioLogoImage = 'home.audio.logo_image';
  static const audioTrackList = 'home.audio.track_list';
  static const dashboardReleaseGate = 'home.dashboard_release_gate';
  static const entryViewArea = 'home.entry_view_area';
  static const celestialTimeline = 'home.celestial_timeline';
  static const celestialTimelineEntry = 'home.celestial_timeline.entry';
  static const classroomEntry = 'home.classroom_entry';
  static const classroomList = 'home.classroom_list';
  static const classroomListEntry = 'home.classroom_list.entry';
  static const continueLearning = 'home.continue_learning';
  static const discoveryShowcase = 'home.discovery_showcase';
  static const discoveryCard = 'home.discovery_card';
  static const discoveryLoadingPlaceholder =
      'home.discovery_loading_placeholder';
  static const entryViewTerminalState = 'home.entry_view_terminal_state';
  static const refreshState = 'home.refresh_state';
}

final class HomePresentationComponent {
  HomePresentationComponent({
    required this.id,
    required this.name,
    required this.responsibility,
    required Iterable<HomeRenderingBoundary> applicableBoundaries,
  }) : applicableBoundaries = List<HomeRenderingBoundary>.unmodifiable(
         applicableBoundaries,
       ) {
    if (this.applicableBoundaries.isEmpty) {
      throw StateError(
        'Home Presentation Component requires applicable boundaries: $id',
      );
    }
    if (this.applicableBoundaries.toSet().length !=
        this.applicableBoundaries.length) {
      throw StateError(
        'Duplicate applicable boundary for Home Presentation Component: $id',
      );
    }
  }

  final String id;
  final String name;
  final String responsibility;
  final List<HomeRenderingBoundary> applicableBoundaries;
}

final class HomePresentationComponentRegistry {
  HomePresentationComponentRegistry(
    Iterable<HomePresentationComponent> components,
  ) : components = List<HomePresentationComponent>.unmodifiable(components) {
    final seen = <String>{};
    for (final component in this.components) {
      if (!seen.add(component.id)) {
        throw StateError(
          'Duplicate Home Presentation Component: '
          '${component.id}',
        );
      }
    }
  }

  static final HomePresentationComponentRegistry canonical =
      HomePresentationComponentRegistry(_canonicalHomeComponents);

  final List<HomePresentationComponent> components;

  List<String> get ids =>
      List<String>.unmodifiable(components.map((component) => component.id));

  HomePresentationComponent? byId(String id) {
    for (final component in components) {
      if (component.id == id) return component;
    }
    return null;
  }
}

const _staticPresentationBoundaries = <HomeRenderingBoundary>[
  HomeRenderingBoundary.constructionBegin,
  HomeRenderingBoundary.firstWidgetBuild,
  HomeRenderingBoundary.firstPaint,
  HomeRenderingBoundary.meaningfulVisibility,
];

const _dataPresentationBoundaries = <HomeRenderingBoundary>[
  HomeRenderingBoundary.constructionBegin,
  HomeRenderingBoundary.dependencyWaiting,
  HomeRenderingBoundary.dependencyReady,
  HomeRenderingBoundary.firstWidgetBuild,
  HomeRenderingBoundary.firstPaint,
  HomeRenderingBoundary.meaningfulVisibility,
];

const _interactivePresentationBoundaries = <HomeRenderingBoundary>[
  HomeRenderingBoundary.constructionBegin,
  HomeRenderingBoundary.dependencyWaiting,
  HomeRenderingBoundary.dependencyReady,
  HomeRenderingBoundary.firstWidgetBuild,
  HomeRenderingBoundary.firstPaint,
  HomeRenderingBoundary.meaningfulVisibility,
  HomeRenderingBoundary.interactiveOrTerminal,
];

const _pendingPresentationBoundaries = <HomeRenderingBoundary>[
  HomeRenderingBoundary.constructionBegin,
  HomeRenderingBoundary.dependencyWaiting,
  HomeRenderingBoundary.firstWidgetBuild,
  HomeRenderingBoundary.firstPaint,
  HomeRenderingBoundary.meaningfulVisibility,
];

const _terminalPresentationBoundaries = <HomeRenderingBoundary>[
  HomeRenderingBoundary.constructionBegin,
  HomeRenderingBoundary.dependencyWaiting,
  HomeRenderingBoundary.dependencyReady,
  HomeRenderingBoundary.firstWidgetBuild,
  HomeRenderingBoundary.firstPaint,
  HomeRenderingBoundary.meaningfulVisibility,
  HomeRenderingBoundary.interactiveOrTerminal,
];

const _releaseGateBoundaries = <HomeRenderingBoundary>[
  HomeRenderingBoundary.dependencyWaiting,
  HomeRenderingBoundary.dependencyReady,
  HomeRenderingBoundary.interactiveOrTerminal,
];

final _canonicalHomeComponents = <HomePresentationComponent>[
  HomePresentationComponent(
    id: HomeRenderingComponentIds.shell,
    name: 'Home Shell',
    responsibility: 'Owns the Home presentation container.',
    applicableBoundaries: _staticPresentationBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.background,
    name: 'Background',
    responsibility: 'Expresses the Home background presentation.',
    applicableBoundaries: _staticPresentationBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.brandHeader,
    name: 'Brand Header',
    responsibility: 'Expresses the Home brand/header region.',
    applicableBoundaries: _staticPresentationBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.navigationControls,
    name: 'Navigation Controls',
    responsibility: 'Expresses Home navigation controls.',
    applicableBoundaries: _interactivePresentationBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.ambientMediaRegion,
    name: 'Ambient Media Region',
    responsibility: 'Contains ambient Home media presentation.',
    applicableBoundaries: _dataPresentationBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.audioPending,
    name: 'Home Audio Pending',
    responsibility: 'Expresses pending Home Audio presentation.',
    applicableBoundaries: _pendingPresentationBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.audioPlayer,
    name: 'Home Audio Player',
    responsibility: 'Expresses playable Home Audio presentation.',
    applicableBoundaries: _interactivePresentationBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.audioTerminal,
    name: 'Home Audio Terminal/Error',
    responsibility: 'Expresses terminal or failed Home Audio presentation.',
    applicableBoundaries: _terminalPresentationBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.audioLogoImage,
    name: 'Home Audio Logo/Image',
    responsibility: 'Expresses Home Audio image input presentation.',
    applicableBoundaries: _dataPresentationBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.audioTrackList,
    name: 'Home Audio Track List',
    responsibility: 'Expresses Home Audio track-list presentation.',
    applicableBoundaries: _interactivePresentationBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.dashboardReleaseGate,
    name: 'Dashboard Release Gate',
    responsibility: 'Represents Home dashboard release evidence.',
    applicableBoundaries: _releaseGateBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.entryViewArea,
    name: 'Home Entry View Area',
    responsibility: 'Expresses Home Entry View payload presentation.',
    applicableBoundaries: _dataPresentationBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.celestialTimeline,
    name: 'Celestial Timeline',
    responsibility: 'Expresses the Home celestial timeline region.',
    applicableBoundaries: _interactivePresentationBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.celestialTimelineEntry,
    name: 'Celestial Timeline Entries',
    responsibility: 'Expresses individual celestial timeline entries.',
    applicableBoundaries: _interactivePresentationBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.classroomEntry,
    name: 'Classroom Entry',
    responsibility: 'Expresses Home classroom entry presentation.',
    applicableBoundaries: _interactivePresentationBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.classroomList,
    name: 'Classroom List',
    responsibility: 'Expresses Home classroom list presentation.',
    applicableBoundaries: _interactivePresentationBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.classroomListEntry,
    name: 'Classroom List Entries',
    responsibility: 'Expresses individual Home classroom list entries.',
    applicableBoundaries: _interactivePresentationBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.continueLearning,
    name: 'Continue Learning',
    responsibility: 'Expresses Home continue-learning presentation.',
    applicableBoundaries: _interactivePresentationBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.discoveryShowcase,
    name: 'Discovery Showcase',
    responsibility: 'Expresses Home discovery showcase presentation.',
    applicableBoundaries: _interactivePresentationBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.discoveryCard,
    name: 'Discovery Cards',
    responsibility: 'Expresses individual Home discovery cards.',
    applicableBoundaries: _interactivePresentationBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.discoveryLoadingPlaceholder,
    name: 'Discovery Loading Placeholder',
    responsibility: 'Expresses Home discovery loading presentation.',
    applicableBoundaries: _pendingPresentationBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.entryViewTerminalState,
    name: 'Empty or Terminal Home Entry States',
    responsibility: 'Expresses terminal Home Entry View presentation states.',
    applicableBoundaries: _terminalPresentationBoundaries,
  ),
  HomePresentationComponent(
    id: HomeRenderingComponentIds.refreshState,
    name: 'Refresh State',
    responsibility: 'Expresses Home refresh presentation state.',
    applicableBoundaries: _interactivePresentationBoundaries,
  ),
];

final class HomeRenderingTraceIdentity {
  const HomeRenderingTraceIdentity({
    required this.startupTraceId,
    required this.sessionId,
    required this.bootAttemptId,
    required this.startType,
    required this.platform,
    required this.bootId,
  });

  final String startupTraceId;
  final String sessionId;
  final String bootAttemptId;
  final String startType;
  final String platform;
  final String bootId;

  static HomeRenderingTraceIdentity? fromEvidence(
    HomeRenderingEvidence evidence,
  ) {
    final startupTraceId = evidence.startupTraceId;
    final sessionId = evidence.sessionId;
    final bootAttemptId = evidence.bootAttemptId;
    if (startupTraceId == null || sessionId == null || bootAttemptId == null) {
      return null;
    }
    return HomeRenderingTraceIdentity(
      startupTraceId: startupTraceId,
      sessionId: sessionId,
      bootAttemptId: bootAttemptId,
      startType: evidence.startType ?? 'unknown',
      platform: evidence.platform ?? 'unknown',
      bootId: evidence.bootId ?? 'unknown',
    );
  }
}

final class HomeRenderingTraceOrigin {
  const HomeRenderingTraceOrigin({required this.evidence});

  final HomeRenderingEvidence evidence;
}

final class HomeRenderingEvidence {
  const HomeRenderingEvidence({
    required this.eventName,
    required this.phase,
    required this.owner,
    required this.outcome,
    required this.startupTraceId,
    required this.sessionId,
    required this.bootAttemptId,
    required this.startType,
    required this.platform,
    required this.bootId,
    required this.sequence,
    required this.monotonicMs,
    required this.wallTimeUtc,
    required this.data,
    required this.raw,
    required this.sourceIndex,
    required this.correlation,
  });

  final String eventName;
  final String? phase;
  final String? owner;
  final String? outcome;
  final String? startupTraceId;
  final String? sessionId;
  final String? bootAttemptId;
  final String? startType;
  final String? platform;
  final String? bootId;
  final int? sequence;
  final double? monotonicMs;
  final String? wallTimeUtc;
  final Map<String, Object?> data;
  final Map<String, Object?> raw;
  final int sourceIndex;
  final HomeRenderingEvidenceCorrelation correlation;

  static HomeRenderingEvidence fromRaw(
    Map<String, Object?> raw, {
    required int sourceIndex,
  }) {
    final data = _objectMap(raw['data']);
    final eventName =
        _stringValue(raw['event_name']) ??
        _stringValue(raw['event']) ??
        'unknown_event';
    return HomeRenderingEvidence(
      eventName: eventName,
      phase: _stringValue(raw['phase']),
      owner: _stringValue(raw['owner']),
      outcome: _stringValue(raw['outcome']),
      startupTraceId: _stringValue(raw['startup_trace_id']),
      sessionId:
          _stringValue(raw['session_id']) ??
          _stringValue(raw['startup_session_id']),
      bootAttemptId: _stringValue(raw['boot_attempt_id']),
      startType: _stringValue(raw['start_type']),
      platform: _stringValue(raw['platform']),
      bootId: _stringValue(raw['boot_id']),
      sequence: _intValue(raw['sequence']),
      monotonicMs:
          _doubleValue(raw['monotonic_ms']) ??
          _doubleValue(raw['timestamp_ms']),
      wallTimeUtc: _stringValue(raw['wall_time_utc']),
      data: data,
      raw: Map<String, Object?>.unmodifiable(raw),
      sourceIndex: sourceIndex,
      correlation: HomeRenderingEvidenceCorrelation.fromRaw(
        eventName: eventName,
        raw: raw,
        data: data,
      ),
    );
  }
}

final class HomeRenderingEvidenceCorrelation {
  const HomeRenderingEvidenceCorrelation({
    required this.buckets,
    this.componentId,
    this.requestId,
    this.backendRequestId,
  });

  final List<HomeRenderingAttributionBucket> buckets;
  final String? componentId;
  final String? requestId;
  final String? backendRequestId;

  static HomeRenderingEvidenceCorrelation fromRaw({
    required String eventName,
    required Map<String, Object?> raw,
    required Map<String, Object?> data,
  }) {
    final requestId =
        _stringValue(raw['request_id']) ?? _stringValue(data['request_id']);
    final backendRequestId = _stringValue(data['backend_request_id']);
    final buckets = _bucketsForEvent(eventName, data);
    return HomeRenderingEvidenceCorrelation(
      buckets: buckets,
      componentId: _componentForEvent(eventName),
      requestId: requestId,
      backendRequestId: backendRequestId,
    );
  }
}

final class HomeRenderingGap {
  const HomeRenderingGap({
    required this.boundary,
    required this.reason,
    this.componentId,
    this.eventName,
  });

  final HomeRenderingBoundary? boundary;
  final String reason;
  final String? componentId;
  final String? eventName;
}

final class HomeRenderingComponentWaterfall {
  const HomeRenderingComponentWaterfall({
    required this.component,
    required this.evidence,
    required this.gaps,
  });

  final HomePresentationComponent component;
  final List<HomeRenderingEvidence> evidence;
  final List<HomeRenderingGap> gaps;
}

enum HomeRenderingDerivedResultStatus { notDerived, derived }

final class HomeRenderingEvidenceReference {
  const HomeRenderingEvidenceReference({
    required this.eventName,
    required this.sourceIndex,
    this.componentId,
    this.sequence,
  });

  final String eventName;
  final int sourceIndex;
  final String? componentId;
  final int? sequence;
}

final class HomeRenderingCriticalPathResult {
  const HomeRenderingCriticalPathResult.notDerived()
    : status = HomeRenderingDerivedResultStatus.notDerived,
      evidence = const <HomeRenderingEvidenceReference>[],
      totalProvenDurationMs = null,
      gaps = const <HomeRenderingGap>[];

  HomeRenderingCriticalPathResult.derived({
    required Iterable<HomeRenderingEvidenceReference> evidence,
    required Iterable<HomeRenderingGap> gaps,
    this.totalProvenDurationMs,
  }) : status = HomeRenderingDerivedResultStatus.derived,
       evidence = List<HomeRenderingEvidenceReference>.unmodifiable(evidence),
       gaps = List<HomeRenderingGap>.unmodifiable(gaps);

  final HomeRenderingDerivedResultStatus status;
  final List<HomeRenderingEvidenceReference> evidence;
  final double? totalProvenDurationMs;
  final List<HomeRenderingGap> gaps;

  bool get isDerived => status == HomeRenderingDerivedResultStatus.derived;
}

final class HomeRenderingEvidenceSplitEntry {
  HomeRenderingEvidenceSplitEntry({
    required this.bucket,
    required this.provenDurationMs,
    Iterable<HomeRenderingEvidenceReference> evidence =
        const <HomeRenderingEvidenceReference>[],
    Iterable<HomeRenderingGap> gaps = const <HomeRenderingGap>[],
  }) : evidence = List<HomeRenderingEvidenceReference>.unmodifiable(evidence),
       gaps = List<HomeRenderingGap>.unmodifiable(gaps);

  final HomeRenderingAttributionBucket bucket;
  final double provenDurationMs;
  final List<HomeRenderingEvidenceReference> evidence;
  final List<HomeRenderingGap> gaps;
}

final class HomeRenderingEvidenceSplitResult {
  const HomeRenderingEvidenceSplitResult.notDerived()
    : status = HomeRenderingDerivedResultStatus.notDerived,
      entries = const <HomeRenderingEvidenceSplitEntry>[],
      unattributedGaps = const <HomeRenderingGap>[];

  HomeRenderingEvidenceSplitResult.derived({
    Iterable<HomeRenderingEvidenceSplitEntry> entries =
        const <HomeRenderingEvidenceSplitEntry>[],
    Iterable<HomeRenderingGap> unattributedGaps = const <HomeRenderingGap>[],
  }) : status = HomeRenderingDerivedResultStatus.derived,
       entries = List<HomeRenderingEvidenceSplitEntry>.unmodifiable(entries),
       unattributedGaps = List<HomeRenderingGap>.unmodifiable(unattributedGaps);

  final HomeRenderingDerivedResultStatus status;
  final List<HomeRenderingEvidenceSplitEntry> entries;
  final List<HomeRenderingGap> unattributedGaps;

  bool get isDerived => status == HomeRenderingDerivedResultStatus.derived;
}

final class HomeRenderingWaterfall {
  const HomeRenderingWaterfall({
    required this.registry,
    required this.traceIdentity,
    required this.traceOrigin,
    required this.timeline,
    required this.components,
    required this.gaps,
    required this.criticalPath,
    required this.evidenceSplit,
  });

  final HomePresentationComponentRegistry registry;
  final HomeRenderingTraceIdentity? traceIdentity;
  final HomeRenderingTraceOrigin? traceOrigin;
  final List<HomeRenderingEvidence> timeline;
  final List<HomeRenderingComponentWaterfall> components;
  final List<HomeRenderingGap> gaps;
  final HomeRenderingCriticalPathResult criticalPath;
  final HomeRenderingEvidenceSplitResult evidenceSplit;

  bool get hasHomeReadyEvidence =>
      timeline.any((event) => event.eventName == 'boot.dashboard_release');
}

final class HomeRenderingWaterfallReconstructor {
  HomeRenderingWaterfallReconstructor({
    HomePresentationComponentRegistry? registry,
  }) : registry = registry ?? HomePresentationComponentRegistry.canonical;

  final HomePresentationComponentRegistry registry;

  HomeRenderingWaterfall reconstructFromBootLog() {
    return reconstruct(BootLog.eventsSnapshot());
  }

  HomeRenderingWaterfall reconstructJsonLines(String jsonLines) {
    final events = <Map<String, Object?>>[];
    for (final line in const LineSplitter().convert(jsonLines)) {
      final trimmed = line.trim();
      if (trimmed.isEmpty) continue;
      final decoded = jsonDecode(trimmed);
      if (decoded is! Map) {
        throw const FormatException('HRO JSONL line is not an object');
      }
      events.add(Map<String, Object?>.from(decoded));
    }
    return reconstruct(events);
  }

  HomeRenderingWaterfall reconstruct(List<Map<String, Object?>> rawEvents) {
    final evidence = <HomeRenderingEvidence>[
      for (var i = 0; i < rawEvents.length; i++)
        HomeRenderingEvidence.fromRaw(rawEvents[i], sourceIndex: i),
    ]..sort(_compareEvidence);

    final traceIdentity = evidence.isEmpty
        ? null
        : evidence
              .map(HomeRenderingTraceIdentity.fromEvidence)
              .whereType<HomeRenderingTraceIdentity>()
              .firstOrNull;
    final traceOriginEvidence = evidence
        .where((event) => event.eventName == 'boot.app_launch')
        .firstOrNull;
    final traceOrigin = traceOriginEvidence == null
        ? null
        : HomeRenderingTraceOrigin(evidence: traceOriginEvidence);

    final componentRows = <HomeRenderingComponentWaterfall>[
      for (final component in registry.components)
        HomeRenderingComponentWaterfall(
          component: component,
          evidence: List<HomeRenderingEvidence>.unmodifiable(
            evidence.where(
              (event) => event.correlation.componentId == component.id,
            ),
          ),
          gaps: List<HomeRenderingGap>.unmodifiable(
            _foundationGapsForComponent(component),
          ),
        ),
    ];
    final gaps = <HomeRenderingGap>[
      if (traceIdentity == null)
        const HomeRenderingGap(
          boundary: null,
          reason: 'missing_home_trace_identity',
        ),
      if (traceOrigin == null)
        const HomeRenderingGap(
          boundary: null,
          reason: 'missing_canonical_home_trace_origin',
          eventName: 'boot.app_launch',
        ),
      for (final row in componentRows) ...row.gaps,
    ];

    return HomeRenderingWaterfall(
      registry: registry,
      traceIdentity: traceIdentity,
      traceOrigin: traceOrigin,
      timeline: List<HomeRenderingEvidence>.unmodifiable(evidence),
      components: List<HomeRenderingComponentWaterfall>.unmodifiable(
        componentRows,
      ),
      gaps: List<HomeRenderingGap>.unmodifiable(gaps),
      criticalPath: const HomeRenderingCriticalPathResult.notDerived(),
      evidenceSplit: const HomeRenderingEvidenceSplitResult.notDerived(),
    );
  }
}

int _compareEvidence(HomeRenderingEvidence a, HomeRenderingEvidence b) {
  final traceCompare = (a.startupTraceId ?? '').compareTo(
    b.startupTraceId ?? '',
  );
  if (traceCompare != 0) return traceCompare;
  final sequenceCompare = _compareNullableInt(a.sequence, b.sequence);
  if (sequenceCompare != 0) return sequenceCompare;
  final monotonicCompare = _compareNullableDouble(a.monotonicMs, b.monotonicMs);
  if (monotonicCompare != 0) return monotonicCompare;
  return a.sourceIndex.compareTo(b.sourceIndex);
}

int _compareNullableInt(int? a, int? b) {
  if (a == null && b == null) return 0;
  if (a == null) return 1;
  if (b == null) return -1;
  return a.compareTo(b);
}

int _compareNullableDouble(double? a, double? b) {
  if (a == null && b == null) return 0;
  if (a == null) return 1;
  if (b == null) return -1;
  return a.compareTo(b);
}

List<HomeRenderingGap> _foundationGapsForComponent(
  HomePresentationComponent component,
) {
  return <HomeRenderingGap>[
    for (final boundary in component.applicableBoundaries)
      HomeRenderingGap(
        componentId: component.id,
        boundary: boundary,
        reason: 'observability_gap',
      ),
  ];
}

final class _HomeRenderingEventComponentRegistration {
  const _HomeRenderingEventComponentRegistration(
    this.eventName,
    this.componentId,
  );

  final String eventName;
  final String componentId;
}

const _eventComponentRegistrations = <_HomeRenderingEventComponentRegistration>[
  _HomeRenderingEventComponentRegistration(
    'boot.home_mount',
    HomeRenderingComponentIds.shell,
  ),
  _HomeRenderingEventComponentRegistration(
    'boot.home_audio.section_mounted',
    HomeRenderingComponentIds.ambientMediaRegion,
  ),
  _HomeRenderingEventComponentRegistration(
    'boot.home_audio_request_start',
    HomeRenderingComponentIds.dashboardReleaseGate,
  ),
  _HomeRenderingEventComponentRegistration(
    'boot.home_audio_request_complete',
    HomeRenderingComponentIds.dashboardReleaseGate,
  ),
  _HomeRenderingEventComponentRegistration(
    'boot.queue_hydration',
    HomeRenderingComponentIds.dashboardReleaseGate,
  ),
  _HomeRenderingEventComponentRegistration(
    'boot.home_audio.engine_initialized',
    HomeRenderingComponentIds.dashboardReleaseGate,
  ),
  _HomeRenderingEventComponentRegistration(
    'boot.dashboard_release',
    HomeRenderingComponentIds.dashboardReleaseGate,
  ),
  _HomeRenderingEventComponentRegistration(
    'boot.first_player_visible',
    HomeRenderingComponentIds.audioPlayer,
  ),
];

final Map<String, String> _eventComponentMappings =
    Map<String, String>.unmodifiable(
      _buildEventComponentMappings(_eventComponentRegistrations),
    );

Map<String, String> _buildEventComponentMappings(
  Iterable<_HomeRenderingEventComponentRegistration> registrations,
) {
  final mappings = <String, String>{};
  for (final registration in registrations) {
    if (mappings.containsKey(registration.eventName)) {
      throw StateError(
        'Duplicate Home Rendering event-to-component mapping: '
        '${registration.eventName}',
      );
    }
    mappings[registration.eventName] = registration.componentId;
  }
  return mappings;
}

List<HomeRenderingAttributionBucket> _bucketsForEvent(
  String eventName,
  Map<String, Object?> data,
) {
  if (eventName.startsWith('boot.router.') ||
      eventName == 'boot.route_resolution_start' ||
      eventName == 'boot.route_resolution_complete' ||
      eventName == 'boot.auth_start' ||
      eventName == 'boot.auth.session_load_complete' ||
      eventName.startsWith('boot.token_')) {
    return const <HomeRenderingAttributionBucket>[
      HomeRenderingAttributionBucket.routeAuth,
    ];
  }
  if (eventName.startsWith('boot.entry_state_request_')) {
    return const <HomeRenderingAttributionBucket>[
      HomeRenderingAttributionBucket.routeAuth,
      HomeRenderingAttributionBucket.httpTransport,
    ];
  }
  if (eventName == 'boot.home_mount' ||
      eventName == 'boot.home_audio.section_mounted') {
    return const <HomeRenderingAttributionBucket>[
      HomeRenderingAttributionBucket.frontendPresentation,
    ];
  }
  if (eventName.startsWith('boot.home_audio_request_')) {
    return <HomeRenderingAttributionBucket>[
      HomeRenderingAttributionBucket.releaseGate,
      HomeRenderingAttributionBucket.httpTransport,
      if (data.containsKey('backend_duration_ms'))
        HomeRenderingAttributionBucket.backendProjection,
    ];
  }
  if (eventName == 'boot.queue_hydration' ||
      eventName == 'boot.home_audio.engine_initialized') {
    return const <HomeRenderingAttributionBucket>[
      HomeRenderingAttributionBucket.releaseGate,
      HomeRenderingAttributionBucket.frontendProvider,
    ];
  }
  if (eventName == 'boot.first_player_visible') {
    return const <HomeRenderingAttributionBucket>[
      HomeRenderingAttributionBucket.releaseGate,
      HomeRenderingAttributionBucket.frontendPresentation,
    ];
  }
  if (eventName == 'boot.dashboard_release') {
    return const <HomeRenderingAttributionBucket>[
      HomeRenderingAttributionBucket.releaseGate,
    ];
  }
  return const <HomeRenderingAttributionBucket>[
    HomeRenderingAttributionBucket.unknownObservabilityGap,
  ];
}

String? _componentForEvent(String eventName) {
  return _eventComponentMappings[eventName];
}

String? _stringValue(Object? value) {
  if (value == null) return null;
  if (value is String) {
    final trimmed = value.trim();
    return trimmed.isEmpty ? null : trimmed;
  }
  return value.toString();
}

int? _intValue(Object? value) {
  if (value is int) return value;
  if (value is num) return value.toInt();
  if (value is String) return int.tryParse(value);
  return null;
}

double? _doubleValue(Object? value) {
  if (value is double) return value;
  if (value is num) return value.toDouble();
  if (value is String) return double.tryParse(value);
  return null;
}

Map<String, Object?> _objectMap(Object? value) {
  if (value is Map<String, Object?>) {
    return Map<String, Object?>.unmodifiable(value);
  }
  if (value is Map) {
    return Map<String, Object?>.unmodifiable(
      value.map((key, value) => MapEntry(key.toString(), value)),
    );
  }
  return const <String, Object?>{};
}

extension _FirstOrNull<T> on Iterable<T> {
  T? get firstOrNull {
    final iterator = this.iterator;
    if (!iterator.moveNext()) return null;
    return iterator.current;
  }
}
