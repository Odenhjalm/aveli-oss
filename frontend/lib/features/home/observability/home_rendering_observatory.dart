import 'home_rendering_waterfall_foundation.dart';

enum HomeRenderingPresentationState {
  waiting,
  ready,
  visible,
  hidden,
  unavailable,
  placeholder,
  degraded,
  terminal,
  interactive,
  observabilityGap,
}

final class HomeRenderingBoundaryAttribution {
  const HomeRenderingBoundaryAttribution({
    required this.componentId,
    required this.boundary,
    required this.bucket,
    required this.state,
    required this.evidence,
    this.provenAtMonotonicMs,
    this.durationFromPreviousEvidenceMs,
  });

  final String componentId;
  final HomeRenderingBoundary boundary;
  final HomeRenderingAttributionBucket bucket;
  final HomeRenderingPresentationState state;
  final HomeRenderingEvidenceReference evidence;
  final double? provenAtMonotonicMs;
  final double? durationFromPreviousEvidenceMs;
}

final class HomeRenderingDependencyAttribution {
  HomeRenderingDependencyAttribution({
    required this.id,
    required this.componentId,
    required this.label,
    required this.bucket,
    required this.waitingEvidence,
    required this.readyEvidence,
    required this.provenDurationMs,
    Iterable<HomeRenderingGap> gaps = const <HomeRenderingGap>[],
  }) : gaps = List<HomeRenderingGap>.unmodifiable(gaps);

  final String id;
  final String componentId;
  final String label;
  final HomeRenderingAttributionBucket bucket;
  final HomeRenderingEvidenceReference? waitingEvidence;
  final HomeRenderingEvidenceReference? readyEvidence;
  final double? provenDurationMs;
  final List<HomeRenderingGap> gaps;

  bool get isMeasured => provenDurationMs != null;
}

final class HomeRenderingComponentInvestigation {
  HomeRenderingComponentInvestigation({
    required this.component,
    required Iterable<HomeRenderingEvidence> evidence,
    required Iterable<HomeRenderingBoundaryAttribution> attributions,
    required Iterable<HomeRenderingDependencyAttribution> dependencies,
    required Iterable<HomeRenderingGap> gaps,
  }) : evidence = List<HomeRenderingEvidence>.unmodifiable(evidence),
       attributions = List<HomeRenderingBoundaryAttribution>.unmodifiable(
         attributions,
       ),
       dependencies = List<HomeRenderingDependencyAttribution>.unmodifiable(
         dependencies,
       ),
       gaps = List<HomeRenderingGap>.unmodifiable(gaps);

  final HomePresentationComponent component;
  final List<HomeRenderingEvidence> evidence;
  final List<HomeRenderingBoundaryAttribution> attributions;
  final List<HomeRenderingDependencyAttribution> dependencies;
  final List<HomeRenderingGap> gaps;

  double get measuredDurationMs {
    return 0;
  }

  bool get hasMeaningfulVisibilityEvidence {
    return attributions.any(
      (attribution) =>
          attribution.boundary == HomeRenderingBoundary.meaningfulVisibility,
    );
  }

  bool get hasInteractivityOrTerminalEvidence {
    return attributions.any(
      (attribution) =>
          attribution.boundary == HomeRenderingBoundary.interactiveOrTerminal,
    );
  }
}

final class HomeRenderingRankedDuration {
  const HomeRenderingRankedDuration({
    required this.id,
    required this.label,
    required this.durationMs,
    required this.evidence,
  });

  final String id;
  final String label;
  final double durationMs;
  final List<HomeRenderingEvidenceReference> evidence;
}

final class HomeRenderingHomeReadyComparison {
  HomeRenderingHomeReadyComparison({
    required this.homeReadyEvidence,
    required this.presentationCompleteEvidence,
    required this.deltaMs,
    Iterable<HomeRenderingGap> gaps = const <HomeRenderingGap>[],
  }) : gaps = List<HomeRenderingGap>.unmodifiable(gaps);

  final HomeRenderingEvidenceReference? homeReadyEvidence;
  final HomeRenderingEvidenceReference? presentationCompleteEvidence;
  final double? deltaMs;
  final List<HomeRenderingGap> gaps;

  bool get isMeasured => deltaMs != null;
}

final class HomeRenderingVerificationCheck {
  const HomeRenderingVerificationCheck({
    required this.id,
    required this.passed,
    required this.message,
  });

  final String id;
  final bool passed;
  final String message;
}

final class HomeRenderingVerificationResult {
  HomeRenderingVerificationResult(
    Iterable<HomeRenderingVerificationCheck> checks,
  ) : checks = List<HomeRenderingVerificationCheck>.unmodifiable(checks);

  final List<HomeRenderingVerificationCheck> checks;

  bool get passed => checks.every((check) => check.passed);
}

final class HomeRenderingProductionValidationProcedure {
  const HomeRenderingProductionValidationProcedure({
    required this.steps,
    required this.privacyConstraints,
    required this.safeProductionChecks,
  });

  final List<String> steps;
  final List<String> privacyConstraints;
  final List<String> safeProductionChecks;

  static const canonical = HomeRenderingProductionValidationProcedure(
    steps: <String>[
      'Collect an approved Home startup JSONL trace through existing export.',
      'Reconstruct the Home Rendering Waterfall from the exported evidence.',
      'Generate the HRO Investigation Report.',
      'Verify Home Ready and Presentation Complete remain separate.',
      'Review observability gaps before any optimization work begins.',
    ],
    privacyConstraints: <String>[
      'Do not export credentials, tokens, cookies, authorization headers, or raw private payloads.',
      'Use event names, timings, request ids, backend durations, counts, status classes, and source indexes only.',
      'Treat missing evidence as an observability gap rather than collecting private payloads.',
    ],
    safeProductionChecks: <String>[
      'No production data mutation is allowed solely to create evidence.',
      'No forced user-visible failure is allowed.',
      'No optimization may be inferred from the report without a separate approved task.',
    ],
  );
}

enum _TraceScopeStatus { valid, missingIdentity, mixedIdentity }

final class _TraceScope {
  _TraceScope({
    required this.status,
    required this.startupTraceId,
    required this.sessionId,
    required this.bootAttemptId,
    required Iterable<HomeRenderingGap> gaps,
    this.homeAttemptId,
  }) : gaps = List<HomeRenderingGap>.unmodifiable(gaps);

  final _TraceScopeStatus status;
  final String? startupTraceId;
  final String? sessionId;
  final String? bootAttemptId;
  final String? homeAttemptId;
  final List<HomeRenderingGap> gaps;

  bool get isValid => status == _TraceScopeStatus.valid;

  bool matches(HomeRenderingEvidence event) {
    if (!isValid) return false;
    if (event.startupTraceId != startupTraceId) return false;
    if (event.sessionId != sessionId) return false;
    if (event.bootAttemptId != bootAttemptId) return false;
    final eventHomeAttemptId = _homeAttemptIdForEvent(event);
    if (homeAttemptId != null && eventHomeAttemptId != null) {
      return eventHomeAttemptId == homeAttemptId;
    }
    return true;
  }
}

final class HomeRenderingInvestigationReport {
  HomeRenderingInvestigationReport({
    required this.waterfall,
    required Iterable<HomeRenderingComponentInvestigation> components,
    required Iterable<HomeRenderingDependencyAttribution> dependencyWaterfall,
    required this.evidenceSplit,
    required this.criticalPath,
    required Iterable<HomeRenderingRankedDuration> slowestComponents,
    required Iterable<HomeRenderingRankedDuration> blockingDependencies,
    required Iterable<HomeRenderingGap> observabilityGaps,
    required this.homeReadyVersusPresentationComplete,
    required this.verification,
    this.productionValidationProcedure =
        HomeRenderingProductionValidationProcedure.canonical,
  }) : components = List<HomeRenderingComponentInvestigation>.unmodifiable(
         components,
       ),
       dependencyWaterfall =
           List<HomeRenderingDependencyAttribution>.unmodifiable(
             dependencyWaterfall,
           ),
       slowestComponents = List<HomeRenderingRankedDuration>.unmodifiable(
         slowestComponents,
       ),
       blockingDependencies = List<HomeRenderingRankedDuration>.unmodifiable(
         blockingDependencies,
       ),
       observabilityGaps = List<HomeRenderingGap>.unmodifiable(
         observabilityGaps,
       );

  final HomeRenderingWaterfall waterfall;
  final List<HomeRenderingComponentInvestigation> components;
  final List<HomeRenderingDependencyAttribution> dependencyWaterfall;
  final HomeRenderingEvidenceSplitResult evidenceSplit;
  final HomeRenderingCriticalPathResult criticalPath;
  final List<HomeRenderingRankedDuration> slowestComponents;
  final List<HomeRenderingRankedDuration> blockingDependencies;
  final List<HomeRenderingGap> observabilityGaps;
  final HomeRenderingHomeReadyComparison homeReadyVersusPresentationComplete;
  final HomeRenderingVerificationResult verification;
  final HomeRenderingProductionValidationProcedure
  productionValidationProcedure;

  HomeRenderingComponentInvestigation componentById(String componentId) {
    return components.singleWhere(
      (component) => component.component.id == componentId,
    );
  }
}

final class HomeRenderingObservatory {
  HomeRenderingObservatory({HomeRenderingWaterfallReconstructor? reconstructor})
    : reconstructor = reconstructor ?? HomeRenderingWaterfallReconstructor();

  final HomeRenderingWaterfallReconstructor reconstructor;

  HomeRenderingInvestigationReport investigate(
    List<Map<String, Object?>> rawEvents,
  ) {
    final waterfall = reconstructor.reconstruct(rawEvents);
    return investigateWaterfall(waterfall);
  }

  HomeRenderingInvestigationReport investigateJsonLines(String jsonLines) {
    return investigateWaterfall(reconstructor.reconstructJsonLines(jsonLines));
  }

  HomeRenderingInvestigationReport investigateWaterfall(
    HomeRenderingWaterfall waterfall,
  ) {
    final traceScope = _traceScopeFor(waterfall.timeline);
    if (!traceScope.isValid) {
      return _invalidTraceReport(waterfall, traceScope);
    }
    final dependencies = _deriveDependencies(waterfall.timeline, traceScope);
    final components = <HomeRenderingComponentInvestigation>[
      for (final component in waterfall.registry.components)
        _componentInvestigation(
          component,
          waterfall.timeline,
          dependencies,
          traceScope,
        ),
    ];
    final comparison = _homeReadyVsPresentationComplete(
      waterfall.timeline,
      traceScope,
    );
    final allGaps = <HomeRenderingGap>[
      const HomeRenderingGap(
        boundary: null,
        reason: 'critical_path_not_derived',
      ),
      const HomeRenderingGap(
        boundary: null,
        reason: 'evidence_split_not_derived',
      ),
      ...waterfall.gaps.where((gap) => gap.componentId == null),
      for (final component in components) ...component.gaps,
      for (final dependency in dependencies) ...dependency.gaps,
      ...comparison.gaps,
    ];
    final evidenceSplit = _deriveEvidenceSplit(dependencies, allGaps);
    final criticalPath = _deriveCriticalPath(dependencies, allGaps);
    final slowestComponents = _rankSlowestComponents(components);
    final blockingDependencies = _rankBlockingDependencies(dependencies);
    final verification = _verify(
      waterfall: waterfall,
      traceScope: traceScope,
      components: components,
      evidenceSplit: evidenceSplit,
      criticalPath: criticalPath,
      comparison: comparison,
    );
    return HomeRenderingInvestigationReport(
      waterfall: waterfall,
      components: components,
      dependencyWaterfall: dependencies,
      evidenceSplit: evidenceSplit,
      criticalPath: criticalPath,
      slowestComponents: slowestComponents,
      blockingDependencies: blockingDependencies,
      observabilityGaps: allGaps,
      homeReadyVersusPresentationComplete: comparison,
      verification: verification,
    );
  }
}

HomeRenderingInvestigationReport _invalidTraceReport(
  HomeRenderingWaterfall waterfall,
  _TraceScope traceScope,
) {
  final components = <HomeRenderingComponentInvestigation>[
    for (final component in waterfall.registry.components)
      HomeRenderingComponentInvestigation(
        component: component,
        evidence: const <HomeRenderingEvidence>[],
        attributions: const <HomeRenderingBoundaryAttribution>[],
        dependencies: const <HomeRenderingDependencyAttribution>[],
        gaps: <HomeRenderingGap>[
          for (final boundary in component.applicableBoundaries)
            HomeRenderingGap(
              componentId: component.id,
              boundary: boundary,
              reason: _gapReasonForBoundary(boundary),
            ),
        ],
      ),
  ];
  final allGaps = <HomeRenderingGap>[
    const HomeRenderingGap(boundary: null, reason: 'critical_path_not_derived'),
    const HomeRenderingGap(
      boundary: null,
      reason: 'evidence_split_not_derived',
    ),
    ...traceScope.gaps,
    ...waterfall.gaps.where((gap) => gap.componentId == null),
    for (final component in components) ...component.gaps,
  ];
  final comparison = HomeRenderingHomeReadyComparison(
    homeReadyEvidence: null,
    presentationCompleteEvidence: null,
    deltaMs: null,
    gaps: traceScope.gaps,
  );
  final evidenceSplit = const HomeRenderingEvidenceSplitResult.notDerived();
  final criticalPath = const HomeRenderingCriticalPathResult.notDerived();
  final verification = _verify(
    waterfall: waterfall,
    traceScope: traceScope,
    components: components,
    evidenceSplit: evidenceSplit,
    criticalPath: criticalPath,
    comparison: comparison,
  );
  return HomeRenderingInvestigationReport(
    waterfall: waterfall,
    components: components,
    dependencyWaterfall: const <HomeRenderingDependencyAttribution>[],
    evidenceSplit: evidenceSplit,
    criticalPath: criticalPath,
    slowestComponents: const <HomeRenderingRankedDuration>[],
    blockingDependencies: const <HomeRenderingRankedDuration>[],
    observabilityGaps: allGaps,
    homeReadyVersusPresentationComplete: comparison,
    verification: verification,
  );
}

HomeRenderingComponentInvestigation _componentInvestigation(
  HomePresentationComponent component,
  List<HomeRenderingEvidence> timeline,
  List<HomeRenderingDependencyAttribution> dependencies,
  _TraceScope traceScope,
) {
  final evidence = timeline
      .where(
        (event) =>
            traceScope.matches(event) &&
            _componentIdsForEvent(event).contains(component.id),
      )
      .toList(growable: false);
  final attributions = <HomeRenderingBoundaryAttribution>[
    for (final event in evidence)
      for (final boundary in _boundariesForEvent(event, component.id))
        HomeRenderingBoundaryAttribution(
          componentId: component.id,
          boundary: boundary,
          bucket: _primaryBucket(event),
          state: _stateForEvent(event, boundary),
          evidence: _reference(event, componentId: component.id),
          provenAtMonotonicMs: event.monotonicMs,
          durationFromPreviousEvidenceMs: _durationFromPreviousEvent(
            event,
            timeline,
            traceScope,
          ),
        ),
  ];
  final componentDependencies = dependencies
      .where((dependency) => dependency.componentId == component.id)
      .toList(growable: false);
  final coveredBoundaries = attributions
      .map((attribution) => attribution.boundary)
      .toSet();
  final gaps = <HomeRenderingGap>[
    for (final boundary in component.applicableBoundaries)
      if (!coveredBoundaries.contains(boundary))
        HomeRenderingGap(
          componentId: component.id,
          boundary: boundary,
          reason: _gapReasonForBoundary(boundary),
        ),
  ];
  return HomeRenderingComponentInvestigation(
    component: component,
    evidence: evidence,
    attributions: attributions,
    dependencies: componentDependencies,
    gaps: gaps,
  );
}

List<HomeRenderingDependencyAttribution> _deriveDependencies(
  List<HomeRenderingEvidence> timeline,
  _TraceScope traceScope,
) {
  final dependencies = <HomeRenderingDependencyAttribution>[];
  for (final definition in _dependencyDefinitions) {
    final waiting = _firstEvent(
      timeline,
      definition.waitingEventName,
      traceScope: traceScope,
    );
    final ready = _firstEvent(
      timeline,
      definition.readyEventName,
      after: waiting,
      traceScope: traceScope,
    );
    if (waiting == null && ready == null) continue;
    final provenDuration = waiting == null || ready == null
        ? null
        : _durationBetween(waiting, ready, traceScope);
    dependencies.add(
      HomeRenderingDependencyAttribution(
        id: definition.id,
        componentId: definition.componentId,
        label: definition.label,
        bucket: definition.bucket,
        waitingEvidence: waiting == null
            ? null
            : _reference(waiting, componentId: definition.componentId),
        readyEvidence: ready == null
            ? null
            : _reference(ready, componentId: definition.componentId),
        provenDurationMs: provenDuration,
        gaps: <HomeRenderingGap>[
          if (waiting == null)
            HomeRenderingGap(
              componentId: definition.componentId,
              boundary: HomeRenderingBoundary.dependencyWaiting,
              reason: 'missing_dependency_waiting_evidence',
              eventName: definition.waitingEventName,
            ),
          if (ready == null)
            HomeRenderingGap(
              componentId: definition.componentId,
              boundary: HomeRenderingBoundary.dependencyReady,
              reason: 'missing_dependency_ready_evidence',
              eventName: definition.readyEventName,
            ),
          if (waiting != null && ready != null && provenDuration == null)
            HomeRenderingGap(
              componentId: definition.componentId,
              boundary: HomeRenderingBoundary.dependencyReady,
              reason: 'clock_alignment_gap',
              eventName: definition.readyEventName,
            ),
        ],
      ),
    );
  }
  return dependencies;
}

HomeRenderingEvidenceSplitResult _deriveEvidenceSplit(
  List<HomeRenderingDependencyAttribution> dependencies,
  List<HomeRenderingGap> gaps,
) {
  return const HomeRenderingEvidenceSplitResult.notDerived();
}

HomeRenderingCriticalPathResult _deriveCriticalPath(
  List<HomeRenderingDependencyAttribution> dependencies,
  List<HomeRenderingGap> gaps,
) {
  return const HomeRenderingCriticalPathResult.notDerived();
}

List<HomeRenderingRankedDuration> _rankSlowestComponents(
  List<HomeRenderingComponentInvestigation> components,
) {
  return const <HomeRenderingRankedDuration>[];
}

List<HomeRenderingRankedDuration> _rankBlockingDependencies(
  List<HomeRenderingDependencyAttribution> dependencies,
) {
  return const <HomeRenderingRankedDuration>[];
}

HomeRenderingHomeReadyComparison _homeReadyVsPresentationComplete(
  List<HomeRenderingEvidence> timeline,
  _TraceScope traceScope,
) {
  final homeReady = _firstEvent(
    timeline,
    'boot.dashboard_release',
    traceScope: traceScope,
  );
  final presentationEvents = timeline
      .where(
        (event) =>
            traceScope.matches(event) &&
            _isPresentationCompleteCandidate(event),
      )
      .toList(growable: false);
  final presentationComplete = presentationEvents.isEmpty
      ? null
      : presentationEvents.last;
  final delta = homeReady == null || presentationComplete == null
      ? null
      : _durationBetween(homeReady, presentationComplete, traceScope);
  return HomeRenderingHomeReadyComparison(
    homeReadyEvidence: homeReady == null ? null : _reference(homeReady),
    presentationCompleteEvidence: presentationComplete == null
        ? null
        : _reference(presentationComplete),
    deltaMs: delta,
    gaps: <HomeRenderingGap>[
      if (homeReady == null)
        const HomeRenderingGap(
          boundary: HomeRenderingBoundary.dependencyReady,
          reason: 'missing_home_ready_evidence',
          eventName: 'boot.dashboard_release',
        ),
      if (presentationComplete == null)
        const HomeRenderingGap(
          boundary: HomeRenderingBoundary.meaningfulVisibility,
          reason: 'presentation_complete_not_proven',
        ),
      if (homeReady != null && presentationComplete != null && delta == null)
        const HomeRenderingGap(
          boundary: HomeRenderingBoundary.meaningfulVisibility,
          reason: 'home_ready_presentation_complete_clock_gap',
        ),
    ],
  );
}

HomeRenderingVerificationResult _verify({
  required HomeRenderingWaterfall waterfall,
  required _TraceScope traceScope,
  required List<HomeRenderingComponentInvestigation> components,
  required HomeRenderingEvidenceSplitResult evidenceSplit,
  required HomeRenderingCriticalPathResult criticalPath,
  required HomeRenderingHomeReadyComparison comparison,
}) {
  final registryIds = waterfall.registry.ids.toSet();
  final componentIds = components
      .map((component) => component.component.id)
      .toSet();
  final everyComponentRepresented =
      registryIds.length == componentIds.length &&
      registryIds.containsAll(componentIds);
  final noUnknownPrivatePayloadRequirement = waterfall.timeline.every(
    (event) =>
        !_containsPrivatePayloadKey(event.raw) &&
        !_containsPrivatePayloadKey(event.data),
  );
  return HomeRenderingVerificationResult(<HomeRenderingVerificationCheck>[
    HomeRenderingVerificationCheck(
      id: 'single_trace_scope',
      passed: traceScope.isValid,
      message: traceScope.isValid
          ? 'Report evidence belongs to one startup trace scope.'
          : 'Report evidence is missing or mixes startup trace identity.',
    ),
    HomeRenderingVerificationCheck(
      id: 'component_inventory',
      passed: everyComponentRepresented,
      message: everyComponentRepresented
          ? 'Every canonical Home Presentation Component participates.'
          : 'Component inventory drift detected.',
    ),
    HomeRenderingVerificationCheck(
      id: 'evidence_split',
      passed: !evidenceSplit.isDerived,
      message: evidenceSplit.isDerived
          ? 'Evidence Split is populated and must be audited for disjoint elapsed attribution.'
          : 'Evidence Split is not derived because disjoint elapsed attribution is not proven.',
    ),
    HomeRenderingVerificationCheck(
      id: 'critical_path',
      passed: !criticalPath.isDerived,
      message: criticalPath.isDerived
          ? 'Critical Path is populated and must be audited for causal continuity.'
          : 'Critical Path is not derived because causal continuity is not proven.',
    ),
    HomeRenderingVerificationCheck(
      id: 'home_ready_not_presentation_complete',
      passed:
          comparison.homeReadyEvidence?.eventName == 'boot.dashboard_release',
      message:
          'Home Ready remains boot.dashboard_release and is compared separately from Presentation Complete.',
    ),
    HomeRenderingVerificationCheck(
      id: 'privacy_payload_keys',
      passed: noUnknownPrivatePayloadRequirement,
      message: noUnknownPrivatePayloadRequirement
          ? 'Restricted keys and payload-shaped values were not detected; full payload-content privacy is not proven.'
          : 'Restricted keys or payload-shaped values were present in supplied evidence.',
    ),
  ]);
}

bool _containsPrivatePayloadKey(Map<String, Object?> values) {
  return _containsRestrictedPayloadEvidence(values);
}

bool _containsRestrictedPayloadEvidence(Object? value, {String? key}) {
  const restrictedKeyTokens = <String>[
    'authorization',
    'cookie',
    'password',
    'secret',
    'payload_body',
    'raw_payload',
  ];
  const restrictedExactKeys = <String>{
    'access_token',
    'id_token',
    'raw_token',
    'refresh_token',
    'token',
  };
  const safeExactKeys = <String>{
    'length_bucket',
    'token_kind',
    'token_present',
  };
  const payloadShapeKeys = <String>{
    'body',
    'data',
    'message',
    'metadata',
    'url',
    'value',
  };

  final normalizedKey = key?.toLowerCase();
  if (normalizedKey != null && !safeExactKeys.contains(normalizedKey)) {
    if (restrictedExactKeys.contains(normalizedKey) ||
        restrictedKeyTokens.any(normalizedKey.contains)) {
      return true;
    }
  }

  if (value is Map) {
    if (normalizedKey != null &&
        payloadShapeKeys.contains(normalizedKey) &&
        value.isEmpty) {
      return false;
    }
    for (final entry in value.entries) {
      if (_containsRestrictedPayloadEvidence(
        entry.value,
        key: entry.key.toString(),
      )) {
        return true;
      }
    }
    return false;
  }

  if (value is Iterable && value is! String) {
    for (final item in value) {
      if (_containsRestrictedPayloadEvidence(item, key: normalizedKey)) {
        return true;
      }
    }
    return false;
  }

  if (normalizedKey != null && payloadShapeKeys.contains(normalizedKey)) {
    if (value == null) return false;
    if (value is String) return value.trim().isNotEmpty;
    return true;
  }

  if (value is String) {
    final normalizedValue = value.toLowerCase();
    return normalizedValue.contains('bearer ') ||
        normalizedValue.contains('authorization:') ||
        normalizedValue.contains('cookie=') ||
        normalizedValue.contains('password=') ||
        normalizedValue.contains('secret=') ||
        normalizedValue.contains('token=');
  }

  return false;
}

final class _EventComponentBoundaryMapping {
  const _EventComponentBoundaryMapping({
    required this.eventName,
    required this.componentId,
    required this.boundaries,
    this.outcomes = const <String>{},
  });

  final String eventName;
  final String componentId;
  final List<HomeRenderingBoundary> boundaries;
  final Set<String> outcomes;

  bool matches(HomeRenderingEvidence event) {
    if (event.eventName != eventName) return false;
    if (outcomes.isEmpty) return true;
    return outcomes.contains((event.outcome ?? '').toLowerCase());
  }
}

const _eventComponentBoundaryMappings = <_EventComponentBoundaryMapping>[
  _EventComponentBoundaryMapping(
    eventName: 'boot.home_mount',
    componentId: HomeRenderingComponentIds.shell,
    boundaries: <HomeRenderingBoundary>[HomeRenderingBoundary.firstWidgetBuild],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'boot.home_audio.section_mounted',
    componentId: HomeRenderingComponentIds.ambientMediaRegion,
    boundaries: <HomeRenderingBoundary>[HomeRenderingBoundary.firstWidgetBuild],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'boot.home_audio_request_start',
    componentId: HomeRenderingComponentIds.dashboardReleaseGate,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.dependencyWaiting,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'boot.home_audio_request_complete',
    componentId: HomeRenderingComponentIds.dashboardReleaseGate,
    boundaries: <HomeRenderingBoundary>[HomeRenderingBoundary.dependencyReady],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'boot.queue_hydration',
    componentId: HomeRenderingComponentIds.dashboardReleaseGate,
    boundaries: <HomeRenderingBoundary>[HomeRenderingBoundary.dependencyReady],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'boot.home_audio.engine_initialized',
    componentId: HomeRenderingComponentIds.dashboardReleaseGate,
    boundaries: <HomeRenderingBoundary>[HomeRenderingBoundary.dependencyReady],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'boot.first_player_visible',
    componentId: HomeRenderingComponentIds.audioPlayer,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.meaningfulVisibility,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'boot.dashboard_release',
    componentId: HomeRenderingComponentIds.dashboardReleaseGate,
    boundaries: <HomeRenderingBoundary>[HomeRenderingBoundary.dependencyReady],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.dashboard_release',
    componentId: HomeRenderingComponentIds.dashboardReleaseGate,
    boundaries: <HomeRenderingBoundary>[HomeRenderingBoundary.dependencyReady],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.entry_view.provider_first_watch',
    componentId: HomeRenderingComponentIds.entryViewArea,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.dependencyWaiting,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.entry_view.provider_created',
    componentId: HomeRenderingComponentIds.entryViewArea,
    boundaries: <HomeRenderingBoundary>[HomeRenderingBoundary.dependencyReady],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.entry_view.fetch_started',
    componentId: HomeRenderingComponentIds.entryViewArea,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.dependencyWaiting,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.entry_view.http_request_started',
    componentId: HomeRenderingComponentIds.entryViewArea,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.dependencyWaiting,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.entry_view.http_response_received',
    componentId: HomeRenderingComponentIds.entryViewArea,
    boundaries: <HomeRenderingBoundary>[HomeRenderingBoundary.dependencyReady],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.entry_view.provider_completed',
    componentId: HomeRenderingComponentIds.entryViewArea,
    boundaries: <HomeRenderingBoundary>[HomeRenderingBoundary.dependencyReady],
    outcomes: <String>{'success'},
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.entry_view.provider_completed',
    componentId: HomeRenderingComponentIds.entryViewTerminalState,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.interactiveOrTerminal,
    ],
    outcomes: <String>{'empty', 'error', 'terminal'},
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.entry_view.ongoing_courses.begin',
    componentId: HomeRenderingComponentIds.discoveryShowcase,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.dependencyWaiting,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.entry_view.ongoing_courses.end',
    componentId: HomeRenderingComponentIds.discoveryShowcase,
    boundaries: <HomeRenderingBoundary>[HomeRenderingBoundary.dependencyReady],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.entry_view.continue_learning.begin',
    componentId: HomeRenderingComponentIds.continueLearning,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.dependencyWaiting,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.entry_view.continue_learning.end',
    componentId: HomeRenderingComponentIds.continueLearning,
    boundaries: <HomeRenderingBoundary>[HomeRenderingBoundary.dependencyReady],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.timeline.data_ready',
    componentId: HomeRenderingComponentIds.celestialTimeline,
    boundaries: <HomeRenderingBoundary>[HomeRenderingBoundary.dependencyReady],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.timeline.eligible',
    componentId: HomeRenderingComponentIds.celestialTimeline,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.constructionBegin,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.timeline.first_render',
    componentId: HomeRenderingComponentIds.celestialTimeline,
    boundaries: <HomeRenderingBoundary>[HomeRenderingBoundary.firstWidgetBuild],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.timeline.meaningful_visible',
    componentId: HomeRenderingComponentIds.celestialTimeline,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.meaningfulVisibility,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.timeline.interactive',
    componentId: HomeRenderingComponentIds.celestialTimeline,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.interactiveOrTerminal,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.timeline.empty',
    componentId: HomeRenderingComponentIds.celestialTimeline,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.interactiveOrTerminal,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.timeline.unavailable',
    componentId: HomeRenderingComponentIds.celestialTimeline,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.interactiveOrTerminal,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.timeline.degraded',
    componentId: HomeRenderingComponentIds.celestialTimeline,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.interactiveOrTerminal,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.timeline.terminal',
    componentId: HomeRenderingComponentIds.celestialTimeline,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.interactiveOrTerminal,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.classroom.entry.data_ready',
    componentId: HomeRenderingComponentIds.classroomEntry,
    boundaries: <HomeRenderingBoundary>[HomeRenderingBoundary.dependencyReady],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.classroom.entry.eligible',
    componentId: HomeRenderingComponentIds.classroomEntry,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.constructionBegin,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.classroom.first_render',
    componentId: HomeRenderingComponentIds.classroomEntry,
    boundaries: <HomeRenderingBoundary>[HomeRenderingBoundary.firstWidgetBuild],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.classroom.entry.meaningful_visible',
    componentId: HomeRenderingComponentIds.classroomEntry,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.meaningfulVisibility,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.classroom.entry.interactive',
    componentId: HomeRenderingComponentIds.classroomEntry,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.interactiveOrTerminal,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.classroom.entry.empty',
    componentId: HomeRenderingComponentIds.classroomEntry,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.interactiveOrTerminal,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.classroom.entry.unavailable',
    componentId: HomeRenderingComponentIds.classroomEntry,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.interactiveOrTerminal,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.classroom.entry.degraded',
    componentId: HomeRenderingComponentIds.classroomEntry,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.interactiveOrTerminal,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.classroom.entry.terminal',
    componentId: HomeRenderingComponentIds.classroomEntry,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.interactiveOrTerminal,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.classroom.list.data_ready',
    componentId: HomeRenderingComponentIds.classroomList,
    boundaries: <HomeRenderingBoundary>[HomeRenderingBoundary.dependencyReady],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.classroom.list.eligible',
    componentId: HomeRenderingComponentIds.classroomList,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.constructionBegin,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.classroom.list.first_render',
    componentId: HomeRenderingComponentIds.classroomList,
    boundaries: <HomeRenderingBoundary>[HomeRenderingBoundary.firstWidgetBuild],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.classroom.list.meaningful_visible',
    componentId: HomeRenderingComponentIds.classroomList,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.meaningfulVisibility,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.classroom.list.interactive',
    componentId: HomeRenderingComponentIds.classroomList,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.interactiveOrTerminal,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.classroom.list.empty',
    componentId: HomeRenderingComponentIds.classroomList,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.interactiveOrTerminal,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.classroom.list.unavailable',
    componentId: HomeRenderingComponentIds.classroomList,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.interactiveOrTerminal,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.classroom.list.degraded',
    componentId: HomeRenderingComponentIds.classroomList,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.interactiveOrTerminal,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.classroom.list.terminal',
    componentId: HomeRenderingComponentIds.classroomList,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.interactiveOrTerminal,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.refresh.started',
    componentId: HomeRenderingComponentIds.refreshState,
    boundaries: <HomeRenderingBoundary>[
      HomeRenderingBoundary.dependencyWaiting,
    ],
  ),
  _EventComponentBoundaryMapping(
    eventName: 'home.refresh.completed',
    componentId: HomeRenderingComponentIds.refreshState,
    boundaries: <HomeRenderingBoundary>[HomeRenderingBoundary.dependencyReady],
  ),
];

List<String> _componentIdsForEvent(HomeRenderingEvidence event) {
  final ids = <String>{};
  for (final mapping in _eventComponentBoundaryMappings) {
    if (mapping.matches(event)) ids.add(mapping.componentId);
  }
  for (final definition in _dependencyDefinitions) {
    if (event.eventName == definition.waitingEventName ||
        event.eventName == definition.readyEventName) {
      ids.add(definition.componentId);
    }
  }
  return List<String>.unmodifiable(ids);
}

List<HomeRenderingBoundary> _boundariesForEvent(
  HomeRenderingEvidence event,
  String componentId,
) {
  final boundaries = <HomeRenderingBoundary>{};
  for (final mapping in _eventComponentBoundaryMappings) {
    if (mapping.componentId == componentId && mapping.matches(event)) {
      boundaries.addAll(mapping.boundaries);
    }
  }
  for (final definition in _dependencyDefinitions) {
    if (definition.componentId != componentId) continue;
    if (event.eventName == definition.waitingEventName) {
      boundaries.add(HomeRenderingBoundary.dependencyWaiting);
    }
    if (event.eventName == definition.readyEventName) {
      boundaries.add(HomeRenderingBoundary.dependencyReady);
    }
  }
  return List<HomeRenderingBoundary>.unmodifiable(boundaries);
}

HomeRenderingPresentationState _stateForEvent(
  HomeRenderingEvidence event,
  HomeRenderingBoundary boundary,
) {
  final eventName = event.eventName;
  final outcome = (event.outcome ?? '').toLowerCase();
  if (eventName.contains('unavailable')) {
    return HomeRenderingPresentationState.unavailable;
  }
  if (eventName.contains('placeholder') || eventName.contains('loading')) {
    return HomeRenderingPresentationState.placeholder;
  }
  if (eventName.contains('terminal') ||
      eventName.contains('empty') ||
      outcome == 'terminal' ||
      outcome == 'error' ||
      outcome == 'failed') {
    return HomeRenderingPresentationState.terminal;
  }
  if (boundary == HomeRenderingBoundary.dependencyWaiting) {
    return HomeRenderingPresentationState.waiting;
  }
  if (boundary == HomeRenderingBoundary.dependencyReady) {
    return HomeRenderingPresentationState.ready;
  }
  if (boundary == HomeRenderingBoundary.interactiveOrTerminal) {
    return outcome == 'terminal' || outcome == 'error' || outcome == 'failed'
        ? HomeRenderingPresentationState.terminal
        : HomeRenderingPresentationState.interactive;
  }
  if (boundary == HomeRenderingBoundary.meaningfulVisibility ||
      boundary == HomeRenderingBoundary.firstPaint) {
    return HomeRenderingPresentationState.visible;
  }
  if (boundary == HomeRenderingBoundary.firstWidgetBuild) {
    return HomeRenderingPresentationState.ready;
  }
  return HomeRenderingPresentationState.observabilityGap;
}

String _gapReasonForBoundary(HomeRenderingBoundary boundary) {
  return switch (boundary) {
    HomeRenderingBoundary.constructionBegin => 'missing_construction_evidence',
    HomeRenderingBoundary.dependencyWaiting =>
      'missing_dependency_waiting_evidence',
    HomeRenderingBoundary.dependencyReady =>
      'missing_dependency_ready_evidence',
    HomeRenderingBoundary.firstWidgetBuild => 'missing_widget_build_evidence',
    HomeRenderingBoundary.firstPaint => 'missing_first_paint_evidence',
    HomeRenderingBoundary.meaningfulVisibility =>
      'missing_meaningful_visibility_evidence',
    HomeRenderingBoundary.interactiveOrTerminal =>
      'missing_interactivity_or_terminal_evidence',
  };
}

HomeRenderingAttributionBucket _primaryBucket(HomeRenderingEvidence event) {
  final inferredBucket = _inferredBucketForEvent(event.eventName);
  if (inferredBucket != null) return inferredBucket;
  final buckets = event.correlation.buckets;
  if (buckets.isEmpty) {
    return HomeRenderingAttributionBucket.unknownObservabilityGap;
  }
  if (buckets.length == 1) return buckets.single;
  if (buckets.contains(HomeRenderingAttributionBucket.backendProjection)) {
    return HomeRenderingAttributionBucket.backendProjection;
  }
  if (buckets.contains(HomeRenderingAttributionBucket.httpTransport)) {
    return HomeRenderingAttributionBucket.httpTransport;
  }
  return buckets.first;
}

HomeRenderingAttributionBucket? _inferredBucketForEvent(String eventName) {
  return _eventBucketMappings[eventName];
}

const _eventBucketMappings = <String, HomeRenderingAttributionBucket>{
  'home.dashboard_release': HomeRenderingAttributionBucket.releaseGate,
  'home.entry_view.provider_first_watch':
      HomeRenderingAttributionBucket.frontendProvider,
  'home.entry_view.provider_created':
      HomeRenderingAttributionBucket.frontendProvider,
  'home.entry_view.fetch_started':
      HomeRenderingAttributionBucket.frontendProvider,
  'home.entry_view.http_request_started':
      HomeRenderingAttributionBucket.httpTransport,
  'home.entry_view.http_response_received':
      HomeRenderingAttributionBucket.httpTransport,
  'home.entry_view.provider_completed':
      HomeRenderingAttributionBucket.frontendProvider,
  'home.entry_view.request_received':
      HomeRenderingAttributionBucket.httpTransport,
  'home.entry_view.response_sent': HomeRenderingAttributionBucket.httpTransport,
  'home.entry_view.payload_profile':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.service_begin':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.ongoing_courses.begin':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.ongoing_courses.end':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.continue_learning.begin':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.continue_learning.end':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.celestial.begin':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.celestial.end':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.celestial.next_lesson_release.begin':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.celestial.next_lesson_release.end':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.celestial.intro_explore.begin':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.celestial.intro_explore.end':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.celestial.intro_selection.begin':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.celestial.intro_selection.end':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.celestial.gatherings.begin':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.celestial.gatherings.end':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.celestial.special_offers.begin':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.celestial.special_offers.end':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.classrooms.begin':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.classrooms.end':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.classrooms.candidate_discovery.begin':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.classrooms.candidate_discovery.end':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.classrooms.access_evaluation.begin':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.classrooms.access_evaluation.end':
      HomeRenderingAttributionBucket.backendProjection,
  'home.entry_view.classrooms.projection_assembly.end':
      HomeRenderingAttributionBucket.backendProjection,
  'home.timeline.data_ready': HomeRenderingAttributionBucket.frontendProvider,
  'home.timeline.eligible': HomeRenderingAttributionBucket.frontendPresentation,
  'home.timeline.first_render':
      HomeRenderingAttributionBucket.frontendPresentation,
  'home.timeline.meaningful_visible':
      HomeRenderingAttributionBucket.frontendPresentation,
  'home.timeline.interactive':
      HomeRenderingAttributionBucket.frontendPresentation,
  'home.timeline.empty': HomeRenderingAttributionBucket.frontendPresentation,
  'home.timeline.unavailable':
      HomeRenderingAttributionBucket.frontendPresentation,
  'home.timeline.degraded': HomeRenderingAttributionBucket.frontendPresentation,
  'home.timeline.terminal': HomeRenderingAttributionBucket.frontendPresentation,
  'home.classroom.entry.data_ready':
      HomeRenderingAttributionBucket.frontendProvider,
  'home.classroom.entry.eligible':
      HomeRenderingAttributionBucket.frontendPresentation,
  'home.classroom.first_render':
      HomeRenderingAttributionBucket.frontendPresentation,
  'home.classroom.entry.meaningful_visible':
      HomeRenderingAttributionBucket.frontendPresentation,
  'home.classroom.entry.interactive':
      HomeRenderingAttributionBucket.frontendPresentation,
  'home.classroom.entry.empty':
      HomeRenderingAttributionBucket.frontendPresentation,
  'home.classroom.entry.unavailable':
      HomeRenderingAttributionBucket.frontendPresentation,
  'home.classroom.entry.degraded':
      HomeRenderingAttributionBucket.frontendPresentation,
  'home.classroom.entry.terminal':
      HomeRenderingAttributionBucket.frontendPresentation,
  'home.classroom.list.data_ready':
      HomeRenderingAttributionBucket.frontendProvider,
  'home.classroom.list.eligible':
      HomeRenderingAttributionBucket.frontendPresentation,
  'home.classroom.list.first_render':
      HomeRenderingAttributionBucket.frontendPresentation,
  'home.classroom.list.meaningful_visible':
      HomeRenderingAttributionBucket.frontendPresentation,
  'home.classroom.list.interactive':
      HomeRenderingAttributionBucket.frontendPresentation,
  'home.classroom.list.empty':
      HomeRenderingAttributionBucket.frontendPresentation,
  'home.classroom.list.unavailable':
      HomeRenderingAttributionBucket.frontendPresentation,
  'home.classroom.list.degraded':
      HomeRenderingAttributionBucket.frontendPresentation,
  'home.classroom.list.terminal':
      HomeRenderingAttributionBucket.frontendPresentation,
  'home.refresh.started': HomeRenderingAttributionBucket.frontendProvider,
  'home.refresh.completed': HomeRenderingAttributionBucket.frontendProvider,
};

_TraceScope _traceScopeFor(List<HomeRenderingEvidence> timeline) {
  if (timeline.isEmpty) {
    return _TraceScope(
      status: _TraceScopeStatus.missingIdentity,
      startupTraceId: null,
      sessionId: null,
      bootAttemptId: null,
      gaps: const <HomeRenderingGap>[
        HomeRenderingGap(boundary: null, reason: 'missing_trace_evidence'),
      ],
    );
  }

  final startupTraceIds = <String>{};
  final sessionIds = <String>{};
  final bootAttemptIds = <String>{};
  final homeAttemptIds = <String>{};
  var hasMissingRequiredIdentity = false;

  for (final event in timeline) {
    final startupTraceId = event.startupTraceId;
    final sessionId = event.sessionId;
    final bootAttemptId = event.bootAttemptId;
    if (startupTraceId == null || sessionId == null || bootAttemptId == null) {
      hasMissingRequiredIdentity = true;
    } else {
      startupTraceIds.add(startupTraceId);
      sessionIds.add(sessionId);
      bootAttemptIds.add(bootAttemptId);
    }
    final homeAttemptId = _homeAttemptIdForEvent(event);
    if (homeAttemptId != null) homeAttemptIds.add(homeAttemptId);
  }

  final gaps = <HomeRenderingGap>[
    if (hasMissingRequiredIdentity)
      const HomeRenderingGap(boundary: null, reason: 'missing_trace_identity'),
    if (startupTraceIds.length > 1)
      const HomeRenderingGap(boundary: null, reason: 'mixed_startup_trace_id'),
    if (sessionIds.length > 1)
      const HomeRenderingGap(boundary: null, reason: 'mixed_session_id'),
    if (bootAttemptIds.length > 1)
      const HomeRenderingGap(boundary: null, reason: 'mixed_boot_attempt_id'),
    if (homeAttemptIds.length > 1)
      const HomeRenderingGap(boundary: null, reason: 'mixed_home_attempt_id'),
  ];

  if (gaps.isNotEmpty ||
      startupTraceIds.length != 1 ||
      sessionIds.length != 1 ||
      bootAttemptIds.length != 1) {
    return _TraceScope(
      status: hasMissingRequiredIdentity
          ? _TraceScopeStatus.missingIdentity
          : _TraceScopeStatus.mixedIdentity,
      startupTraceId: startupTraceIds.length == 1
          ? startupTraceIds.single
          : null,
      sessionId: sessionIds.length == 1 ? sessionIds.single : null,
      bootAttemptId: bootAttemptIds.length == 1 ? bootAttemptIds.single : null,
      homeAttemptId: homeAttemptIds.length == 1 ? homeAttemptIds.single : null,
      gaps: gaps,
    );
  }

  return _TraceScope(
    status: _TraceScopeStatus.valid,
    startupTraceId: startupTraceIds.single,
    sessionId: sessionIds.single,
    bootAttemptId: bootAttemptIds.single,
    homeAttemptId: homeAttemptIds.length == 1 ? homeAttemptIds.single : null,
    gaps: const <HomeRenderingGap>[],
  );
}

String? _homeAttemptIdForEvent(HomeRenderingEvidence event) {
  return _stringValue(event.raw['home_attempt_id']) ??
      _stringValue(event.data['home_attempt_id']) ??
      _stringValue(event.raw['home_startup_attempt_id']) ??
      _stringValue(event.data['home_startup_attempt_id']);
}

bool _clockSourcesCompatible(
  HomeRenderingEvidence start,
  HomeRenderingEvidence end,
) {
  final startClock = _clockSourceForEvent(start);
  final endClock = _clockSourceForEvent(end);
  if (startClock == null || endClock == null) return false;
  return startClock == endClock;
}

String? _clockSourceForEvent(HomeRenderingEvidence event) {
  return _stringValue(event.raw['clock_source']) ??
      _stringValue(event.data['clock_source']);
}

String? _stringValue(Object? value) {
  if (value == null) return null;
  if (value is String) {
    final trimmed = value.trim();
    return trimmed.isEmpty ? null : trimmed;
  }
  return value.toString();
}

double? _durationFromPreviousEvent(
  HomeRenderingEvidence event,
  List<HomeRenderingEvidence> timeline,
  _TraceScope traceScope,
) {
  final index = timeline.indexOf(event);
  if (index <= 0) return null;
  return _durationBetween(timeline[index - 1], event, traceScope);
}

double? _durationBetween(
  HomeRenderingEvidence start,
  HomeRenderingEvidence end,
  _TraceScope traceScope,
) {
  if (!traceScope.matches(start) || !traceScope.matches(end)) return null;
  if (!_clockSourcesCompatible(start, end)) return null;
  final startMs = start.monotonicMs;
  final endMs = end.monotonicMs;
  if (startMs == null || endMs == null) return null;
  final duration = endMs - startMs;
  if (duration < 0) return null;
  return duration;
}

HomeRenderingEvidence? _firstEvent(
  List<HomeRenderingEvidence> timeline,
  String eventName, {
  HomeRenderingEvidence? after,
  required _TraceScope traceScope,
}) {
  final afterIndex = after == null ? -1 : timeline.indexOf(after);
  for (var index = 0; index < timeline.length; index++) {
    final event = timeline[index];
    if (index <= afterIndex) continue;
    if (!traceScope.matches(event)) continue;
    if (event.eventName == eventName) return event;
  }
  return null;
}

HomeRenderingEvidenceReference _reference(
  HomeRenderingEvidence event, {
  String? componentId,
}) {
  return HomeRenderingEvidenceReference(
    eventName: event.eventName,
    sourceIndex: event.sourceIndex,
    componentId: componentId ?? event.correlation.componentId,
    sequence: event.sequence,
  );
}

bool _isPresentationCompleteCandidate(HomeRenderingEvidence event) {
  final eventName = event.eventName;
  return eventName == 'home.presentation.complete';
}

final class _DependencyDefinition {
  const _DependencyDefinition({
    required this.id,
    required this.componentId,
    required this.label,
    required this.bucket,
    required this.waitingEventName,
    required this.readyEventName,
  });

  final String id;
  final String componentId;
  final String label;
  final HomeRenderingAttributionBucket bucket;
  final String waitingEventName;
  final String readyEventName;
}

const _dependencyDefinitions = <_DependencyDefinition>[
  _DependencyDefinition(
    id: 'home_entry_provider_creation',
    componentId: HomeRenderingComponentIds.entryViewArea,
    label: 'Home Entry View provider first watch to provider created',
    bucket: HomeRenderingAttributionBucket.frontendProvider,
    waitingEventName: 'home.entry_view.provider_first_watch',
    readyEventName: 'home.entry_view.provider_created',
  ),
  _DependencyDefinition(
    id: 'home_entry_provider_fetch',
    componentId: HomeRenderingComponentIds.entryViewArea,
    label: 'Home Entry View fetch to HTTP request dispatch',
    bucket: HomeRenderingAttributionBucket.frontendProvider,
    waitingEventName: 'home.entry_view.fetch_started',
    readyEventName: 'home.entry_view.http_request_started',
  ),
  _DependencyDefinition(
    id: 'home_entry_http_transport',
    componentId: HomeRenderingComponentIds.entryViewArea,
    label: 'Home Entry View HTTP request to response',
    bucket: HomeRenderingAttributionBucket.httpTransport,
    waitingEventName: 'home.entry_view.http_request_started',
    readyEventName: 'home.entry_view.http_response_received',
  ),
  _DependencyDefinition(
    id: 'home_entry_frontend_ready',
    componentId: HomeRenderingComponentIds.entryViewArea,
    label: 'Home Entry View response to provider completed',
    bucket: HomeRenderingAttributionBucket.frontendProvider,
    waitingEventName: 'home.entry_view.http_response_received',
    readyEventName: 'home.entry_view.provider_completed',
  ),
  _DependencyDefinition(
    id: 'celestial_projection',
    componentId: HomeRenderingComponentIds.celestialTimeline,
    label: 'Celestial Timeline backend projection',
    bucket: HomeRenderingAttributionBucket.backendProjection,
    waitingEventName: 'home.entry_view.celestial.begin',
    readyEventName: 'home.entry_view.celestial.end',
  ),
  _DependencyDefinition(
    id: 'celestial_next_lesson_release',
    componentId: HomeRenderingComponentIds.celestialTimeline,
    label: 'Celestial next lesson release projection',
    bucket: HomeRenderingAttributionBucket.backendProjection,
    waitingEventName: 'home.entry_view.celestial.next_lesson_release.begin',
    readyEventName: 'home.entry_view.celestial.next_lesson_release.end',
  ),
  _DependencyDefinition(
    id: 'celestial_intro_explore',
    componentId: HomeRenderingComponentIds.celestialTimeline,
    label: 'Celestial intro explore projection',
    bucket: HomeRenderingAttributionBucket.backendProjection,
    waitingEventName: 'home.entry_view.celestial.intro_explore.begin',
    readyEventName: 'home.entry_view.celestial.intro_explore.end',
  ),
  _DependencyDefinition(
    id: 'celestial_intro_selection',
    componentId: HomeRenderingComponentIds.celestialTimeline,
    label: 'Celestial intro selection projection',
    bucket: HomeRenderingAttributionBucket.backendProjection,
    waitingEventName: 'home.entry_view.celestial.intro_selection.begin',
    readyEventName: 'home.entry_view.celestial.intro_selection.end',
  ),
  _DependencyDefinition(
    id: 'celestial_gatherings',
    componentId: HomeRenderingComponentIds.celestialTimeline,
    label: 'Celestial gatherings projection',
    bucket: HomeRenderingAttributionBucket.backendProjection,
    waitingEventName: 'home.entry_view.celestial.gatherings.begin',
    readyEventName: 'home.entry_view.celestial.gatherings.end',
  ),
  _DependencyDefinition(
    id: 'celestial_special_offers',
    componentId: HomeRenderingComponentIds.celestialTimeline,
    label: 'Celestial special offers projection',
    bucket: HomeRenderingAttributionBucket.backendProjection,
    waitingEventName: 'home.entry_view.celestial.special_offers.begin',
    readyEventName: 'home.entry_view.celestial.special_offers.end',
  ),
  _DependencyDefinition(
    id: 'classrooms_projection',
    componentId: HomeRenderingComponentIds.classroomEntry,
    label: 'Classroom backend projection',
    bucket: HomeRenderingAttributionBucket.backendProjection,
    waitingEventName: 'home.entry_view.classrooms.begin',
    readyEventName: 'home.entry_view.classrooms.end',
  ),
  _DependencyDefinition(
    id: 'classrooms_candidate_discovery',
    componentId: HomeRenderingComponentIds.classroomList,
    label: 'Classroom candidate discovery',
    bucket: HomeRenderingAttributionBucket.backendProjection,
    waitingEventName: 'home.entry_view.classrooms.candidate_discovery.begin',
    readyEventName: 'home.entry_view.classrooms.candidate_discovery.end',
  ),
  _DependencyDefinition(
    id: 'classrooms_access_evaluation',
    componentId: HomeRenderingComponentIds.classroomList,
    label: 'Classroom access evaluation',
    bucket: HomeRenderingAttributionBucket.backendProjection,
    waitingEventName: 'home.entry_view.classrooms.access_evaluation.begin',
    readyEventName: 'home.entry_view.classrooms.access_evaluation.end',
  ),
  _DependencyDefinition(
    id: 'continue_learning_projection',
    componentId: HomeRenderingComponentIds.continueLearning,
    label: 'Continue Learning backend projection',
    bucket: HomeRenderingAttributionBucket.backendProjection,
    waitingEventName: 'home.entry_view.continue_learning.begin',
    readyEventName: 'home.entry_view.continue_learning.end',
  ),
  _DependencyDefinition(
    id: 'discovery_ongoing_courses_projection',
    componentId: HomeRenderingComponentIds.discoveryShowcase,
    label: 'Home ongoing courses projection',
    bucket: HomeRenderingAttributionBucket.backendProjection,
    waitingEventName: 'home.entry_view.ongoing_courses.begin',
    readyEventName: 'home.entry_view.ongoing_courses.end',
  ),
  _DependencyDefinition(
    id: 'audio_request',
    componentId: HomeRenderingComponentIds.dashboardReleaseGate,
    label: 'Home Audio request before dashboard release',
    bucket: HomeRenderingAttributionBucket.httpTransport,
    waitingEventName: 'boot.home_audio_request_start',
    readyEventName: 'boot.home_audio_request_complete',
  ),
  _DependencyDefinition(
    id: 'audio_release_gate',
    componentId: HomeRenderingComponentIds.dashboardReleaseGate,
    label: 'Home Audio ready evidence to dashboard release',
    bucket: HomeRenderingAttributionBucket.releaseGate,
    waitingEventName: 'boot.home_audio_request_complete',
    readyEventName: 'boot.dashboard_release',
  ),
  _DependencyDefinition(
    id: 'refresh_cycle',
    componentId: HomeRenderingComponentIds.refreshState,
    label: 'Home refresh cycle',
    bucket: HomeRenderingAttributionBucket.frontendProvider,
    waitingEventName: 'home.refresh.started',
    readyEventName: 'home.refresh.completed',
  ),
];
