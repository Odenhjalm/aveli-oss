import 'dart:math' as math;

import 'package:flutter/material.dart';

import 'package:aveli/core/bootstrap/effects_policy.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/home/data/home_entry_view_repository.dart';
import 'package:aveli/features/home/home_entry_view_startup_trace.dart';
import 'package:aveli/features/home/widgets/home_event_orb_visual_spec.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';

class HomeEventConstellationSection extends StatefulWidget {
  const HomeEventConstellationSection({
    super.key,
    required this.timeline,
    this.currentLessonTitlesByCourseId = const <String, String>{},
    this.onOpenEvent,
  });

  final HomeEntryCelestialTimeline timeline;
  final Map<String, String> currentLessonTitlesByCourseId;
  final ValueChanged<HomeEntryCelestialEvent>? onOpenEvent;

  @override
  State<HomeEventConstellationSection> createState() =>
      _HomeEventConstellationSectionState();
}

class _HomeEventConstellationSectionState
    extends State<HomeEventConstellationSection>
    with SingleTickerProviderStateMixin {
  late final AnimationController _breathingController;
  String? _selectedEventId;
  String? _hoveredEventId;
  bool _visibilityReportScheduled = false;
  bool? _breathingTickerEnabled;

  @override
  void initState() {
    super.initState();
    HomeEntryViewStartupTrace.timelineEligible(
      eventCount: widget.timeline.events.length,
    );
    _breathingController = AnimationController(
      vsync: this,
      duration: OrbVisualSpecResolver.breathingDuration,
    );
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _syncBreathingTicker();
  }

  void _syncBreathingTicker() {
    final enabled =
        !MediaQuery.of(context).disableAnimations &&
        EffectsPolicyController.current != EffectsPolicy.safe;
    if (_breathingTickerEnabled == enabled) return;
    _breathingTickerEnabled = enabled;
    if (enabled) {
      if (!_breathingController.isAnimating) {
        _breathingController.repeat();
      }
      return;
    }
    _breathingController.stop();
    _breathingController.value = 0;
  }

  @override
  void dispose() {
    _breathingController.dispose();
    super.dispose();
  }

  @override
  void didUpdateWidget(covariant HomeEventConstellationSection oldWidget) {
    super.didUpdateWidget(oldWidget);
    final selectedEventId = _selectedEventId;
    if (selectedEventId != null &&
        !widget.timeline.events.any(
          (event) => event.eventId == selectedEventId,
        )) {
      _selectedEventId = null;
    }
  }

  @override
  Widget build(BuildContext context) {
    final timeline = widget.timeline;
    final windowStartAt = timeline.windowStartAt;
    final windowEndAt = timeline.windowEndAt;
    if (timeline.events.isEmpty ||
        windowStartAt == null ||
        windowEndAt == null ||
        !windowEndAt.isAfter(windowStartAt)) {
      HomeEntryViewStartupTrace.timelineTerminal(
        outcome: timeline.events.isEmpty ? 'empty' : 'unavailable',
        eventCount: timeline.events.length,
        reason: timeline.events.isEmpty ? 'no_events' : 'invalid_window',
      );
      return const SizedBox.shrink();
    }

    return Padding(
      padding: const EdgeInsets.only(bottom: 9),
      child: LayoutBuilder(
        builder: (context, constraints) {
          final width = constraints.maxWidth.isFinite
              ? constraints.maxWidth
              : MediaQuery.of(context).size.width;
          final layout = CelestialTimelineProjection.layout(
            timeline: timeline,
            width: width,
          );
          if (layout.projections.isEmpty || layout.height <= 0) {
            HomeEntryViewStartupTrace.timelineTerminal(
              outcome: 'unavailable',
              eventCount: timeline.events.length,
              reason: 'empty_layout_projection',
            );
            return const SizedBox.shrink();
          }
          HomeEntryViewStartupTrace.timelineFirstRender(
            eventCount: timeline.events.length,
          );
          _scheduleMeaningfulVisibility(
            eventCount: timeline.events.length,
            interactiveEventCount: timeline.events.where(_canOpenEvent).length,
          );
          final sectionSize = Size(width, layout.height);
          CelestialEventProjection? selectedProjection;
          for (final projection in layout.projections) {
            if (projection.event.eventId == _selectedEventId) {
              selectedProjection = projection;
              break;
            }
          }
          final selectedEvent = selectedProjection?.event;

          return TapRegion(
            groupId: this,
            enabled: _selectedEventId != null,
            onTapOutside: (_) => _dismissSelectedEvent(),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                SizedBox(
                  key: const ValueKey('home-event-constellation-section'),
                  height: layout.height,
                  child: Semantics(
                    label: 'Kommande horisont',
                    child: RepaintBoundary(
                      child: AnimatedBuilder(
                        animation: _breathingController,
                        builder: (context, _) {
                          final disableAnimations = MediaQuery.of(
                            context,
                          ).disableAnimations;
                          final breathingPhase = _breathingController.value;
                          final now = DateTime.now();
                          final visualEnvironment = OrbVisualEnvironment(
                            effectsPolicy: EffectsPolicyController.current,
                            disableAnimations: disableAnimations,
                          );
                          final renderProjections = [
                            for (final projection in layout.projections)
                              CelestialEventRenderProjection(
                                projection: projection,
                                visualSpec: OrbVisualSpecResolver.resolve(
                                  styleToken: projection.event.style.token,
                                  state: projection.event.state,
                                  isNext: projection.event.isNext,
                                  actionEnabled:
                                      projection.event.action.enabled,
                                  density: projection.visualDensity,
                                  interaction: OrbVisualInteraction(
                                    selected:
                                        projection.event.eventId ==
                                        _selectedEventId,
                                    hovered:
                                        projection.event.eventId ==
                                        _hoveredEventId,
                                  ),
                                  breathingPhase: breathingPhase,
                                  phaseSeed: projection.event.eventId,
                                  environment: visualEnvironment,
                                  attentionPulseEnabled:
                                      _isTodaysActiveOrUpcomingLiveGathering(
                                        projection.event,
                                        now,
                                      ),
                                ),
                              ),
                          ];

                          return Stack(
                            fit: StackFit.expand,
                            clipBehavior: Clip.none,
                            children: [
                              CustomPaint(
                                painter: EventGlowPainter(
                                  renderProjections: renderProjections,
                                ),
                              ),
                              if (_selectedEventId != null)
                                Positioned.fill(
                                  child: GestureDetector(
                                    key: const ValueKey(
                                      'home-event-constellation-dismiss-layer',
                                    ),
                                    behavior: HitTestBehavior.translucent,
                                    onTap: _dismissSelectedEvent,
                                    child: const SizedBox.expand(),
                                  ),
                                ),
                              for (final renderProjection in renderProjections)
                                CelestialEventOrb(
                                  projection: renderProjection.projection,
                                  visualSpec: renderProjection.visualSpec,
                                  onHoverChanged: (hovered) => _setHoveredEvent(
                                    renderProjection.projection.event,
                                    hovered,
                                  ),
                                  onTap: () => _selectEvent(
                                    renderProjection.projection.event,
                                  ),
                                ),
                            ],
                          );
                        },
                      ),
                    ),
                  ),
                ),
                if (selectedProjection != null && selectedEvent != null)
                  Padding(
                    padding: const EdgeInsets.only(top: 8),
                    child: CelestialEventInfoCard(
                      projection: selectedProjection,
                      sectionSize: sectionSize,
                      currentLessonTitle: _currentLessonTitleFor(selectedEvent),
                      onOpenEvent: _canOpenEvent(selectedEvent)
                          ? () => widget.onOpenEvent?.call(selectedEvent)
                          : null,
                    ),
                  ),
              ],
            ),
          );
        },
      ),
    );
  }

  void _selectEvent(HomeEntryCelestialEvent event) {
    setState(() {
      final eventId = event.eventId;
      _selectedEventId = _selectedEventId == eventId ? null : eventId;
    });
  }

  void _dismissSelectedEvent() {
    if (_selectedEventId == null) return;
    setState(() {
      _selectedEventId = null;
    });
  }

  void _setHoveredEvent(HomeEntryCelestialEvent event, bool hovered) {
    final nextHoveredEventId = hovered ? event.eventId : null;
    if (_hoveredEventId == nextHoveredEventId) return;
    setState(() {
      _hoveredEventId = nextHoveredEventId;
    });
  }

  String? _currentLessonTitleFor(HomeEntryCelestialEvent event) {
    final courseId = event.courseId;
    if (courseId == null || courseId.trim().isEmpty) return null;
    final title = widget.currentLessonTitlesByCourseId[courseId]?.trim();
    return title == null || title.isEmpty ? null : title;
  }

  bool _canOpenEvent(HomeEntryCelestialEvent event) {
    final action = event.action;
    if (widget.onOpenEvent == null || !action.enabled) {
      return false;
    }
    final now = DateTime.now();
    if (action.type == 'open_live_event') {
      if (action.invitedLessonId != null) {
        return action.canonicalClassroomId != null &&
            action.invitedLessonId == event.sourceId &&
            (event.state == 'current' || event.state == 'upcoming');
      }
      return _isTodaysActiveOrUpcomingLiveGathering(event, now) &&
          action.canonicalClassroomId != null;
    }
    if (event.countdown.isExpired(now)) return false;
    switch (action.type) {
      case 'open_lesson':
        return _hasTarget(action.lessonId);
      case 'open_course_entry':
        return _hasTarget(action.courseSlug);
      case 'open_special_offer':
        return action.specialOfferAuthorityContext != null;
      case 'open_intro_selection':
        return action.route == RoutePath.courseIntroRedirect;
      default:
        return false;
    }
  }

  bool _isTodaysActiveOrUpcomingLiveGathering(
    HomeEntryCelestialEvent event,
    DateTime now,
  ) {
    if (event.category != 'live_event' ||
        (event.state != 'current' && event.state != 'upcoming')) {
      return false;
    }
    final localNow = now.toLocal();
    final localOccursAt = event.occursAt.toLocal();
    return localOccursAt.year == localNow.year &&
        localOccursAt.month == localNow.month &&
        localOccursAt.day == localNow.day;
  }

  bool _hasTarget(String? value) {
    return value != null && value.trim().isNotEmpty;
  }

  void _scheduleMeaningfulVisibility({
    required int eventCount,
    required int interactiveEventCount,
  }) {
    if (_visibilityReportScheduled) return;
    _visibilityReportScheduled = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _visibilityReportScheduled = false;
      if (!mounted) return;
      HomeEntryViewStartupTrace.timelineMeaningfulVisible(
        eventCount: eventCount,
      );
      if (interactiveEventCount > 0) {
        HomeEntryViewStartupTrace.timelineInteractive(
          eventCount: eventCount,
          interactiveEventCount: interactiveEventCount,
        );
      }
    });
  }
}

enum CelestialTimelineDensity { sparse, medium, dense }

class CelestialTimelineLayout {
  const CelestialTimelineLayout({
    required this.projections,
    required this.height,
    required this.density,
  });

  static const empty = CelestialTimelineLayout(
    projections: <CelestialEventProjection>[],
    height: 0,
    density: CelestialTimelineDensity.sparse,
  );

  final List<CelestialEventProjection> projections;
  final double height;
  final CelestialTimelineDensity density;
}

class CelestialTimelineProjection {
  const CelestialTimelineProjection._();

  static const _hitRadius = 28.0;
  static const _topPadding = 8.0;
  static const _bottomPadding = 8.0;

  static CelestialTimelineLayout layout({
    required HomeEntryCelestialTimeline timeline,
    required double width,
  }) {
    final windowStartAt = timeline.windowStartAt;
    final windowEndAt = timeline.windowEndAt;
    if (windowStartAt == null ||
        windowEndAt == null ||
        !windowEndAt.isAfter(windowStartAt) ||
        width <= 0) {
      return CelestialTimelineLayout.empty;
    }

    final sorted = [...timeline.events]
      ..sort((left, right) {
        final byTime = left.occursAt.compareTo(right.occursAt);
        if (byTime != 0) return byTime;
        return left.eventId.compareTo(right.eventId);
      });
    if (sorted.isEmpty) return CelestialTimelineLayout.empty;

    final compact = width < 430;
    final edgePadding = compact ? 24.0 : 38.0;
    final usableWidth = math.max(1.0, width - edgePadding * 2);
    final independentCapacity = math.max(
      1,
      (usableWidth / (_hitRadius * 2)).floor() + 1,
    );
    final density = _densityFor(
      eventCount: sorted.length,
      independentCapacity: independentCapacity,
    );
    final geometry = _geometryFor(density, compact: compact);
    final totalDays = math.max(1, windowEndAt.difference(windowStartAt).inDays);
    final spanMicroseconds = sorted.last.occursAt
        .difference(sorted.first.occursAt)
        .inMicroseconds;
    final dayOrdinals = <int, int>{};
    final rawProjections = <_RawCelestialEventProjection>[
      for (var index = 0; index < sorted.length; index += 1)
        _projectEvent(
          event: sorted[index],
          eventIndex: index,
          eventCount: sorted.length,
          spanFraction: _spanFraction(
            index: index,
            eventCount: sorted.length,
            spanMicroseconds: spanMicroseconds,
            offsetMicroseconds: sorted[index].occursAt
                .difference(sorted.first.occursAt)
                .inMicroseconds,
          ),
          sameDayOrdinal: dayOrdinals.update(
            _daySlotIndex(
              sorted[index].occursAt,
              windowStartAt: windowStartAt,
              totalDays: totalDays,
            ),
            (value) => value + 1,
            ifAbsent: () => 0,
          ),
          windowStartAt: windowStartAt,
          totalDays: totalDays,
          edgePadding: edgePadding,
          usableWidth: usableWidth,
          xNudgeLimit: usableWidth / math.max(1, sorted.length - 1) * 0.12,
          geometry: geometry,
          density: density,
          width: width,
        ),
    ];

    final minRawY = rawProjections
        .map((projection) => projection.rawOffset.dy)
        .reduce(math.min);
    final maxRawY = rawProjections
        .map((projection) => projection.rawOffset.dy)
        .reduce(math.max);
    final rawCenterRange = maxRawY - minRawY;
    final rawHeight =
        rawCenterRange + _hitRadius * 2 + _topPadding + _bottomPadding;
    final height = rawHeight
        .clamp(geometry.minHeight, geometry.maxHeight)
        .toDouble();
    final availableCenterRange = math.max(
      0.0,
      height - _topPadding - _bottomPadding - _hitRadius * 2,
    );
    final yScale = rawCenterRange <= 0
        ? 0.0
        : math.min(1.0, availableCenterRange / rawCenterRange);
    final horizonY = rawCenterRange <= 0
        ? height / 2
        : (_topPadding + _hitRadius + (0 - minRawY) * yScale)
              .clamp(0.0, height)
              .toDouble();

    final separation = _separate(
      rawProjections: rawProjections,
      leftBound: edgePadding * 0.55,
      rightBound: width - edgePadding * 0.55,
      spreadWidth: usableWidth,
    );
    final lanes = separation.lanes;
    final resolvedHeight = lanes == null
        ? height
        : math.max(height, separation.requiredHeight);
    final laneTop = lanes == null
        ? 0.0
        : (resolvedHeight - separation.requiredHeight) / 2 +
              _topPadding +
              separation.laneRadius;

    final offsets = <Offset>[
      for (var index = 0; index < rawProjections.length; index += 1)
        Offset(
          separation.centers[index],
          lanes != null
              ? laneTop + lanes[index] * separation.laneStep
              : rawCenterRange <= 0
              ? resolvedHeight / 2
              : _topPadding +
                    _hitRadius +
                    (rawProjections[index].rawOffset.dy - minRawY) * yScale,
        ),
    ];
    final resolvedHorizonY = horizonY.clamp(0.0, resolvedHeight).toDouble();

    return CelestialTimelineLayout(
      projections: [
        for (var index = 0; index < rawProjections.length; index += 1)
          CelestialEventProjection(
            event: rawProjections[index].event,
            offset: offsets[index],
            horizonY: resolvedHorizonY,
            visualRadius: rawProjections[index].visualRadius,
            hitRadius: _hitRadius,
            color: rawProjections[index].color,
            normalized: rawProjections[index].normalized,
            density: density,
            visualDensity: rawProjections[index].visualDensity,
          ),
      ],
      height: resolvedHeight,
      density: density,
    );
  }

  static const _minCoreClearance = 3.0;

  static const _minSpreadShare = 0.72;

  static const _maxCoreRenderScale = 1.30 * 1.03;

  static _CelestialSeparation _separate({
    required List<_RawCelestialEventProjection> rawProjections,
    required double leftBound,
    required double rightBound,
    required double spreadWidth,
  }) {
    final radii = <double>[
      for (final rawProjection in rawProjections)
        rawProjection.visualRadius * _maxCoreRenderScale,
    ];
    final desired = <double>[
      for (final rawProjection in rawProjections) rawProjection.rawOffset.dx,
    ];

    final singleRow =
        _placeInRow(
          desired: desired,
          radii: radii,
          leftBound: leftBound,
          rightBound: rightBound,
          minSpacing: _spreadFloor(radii: radii, spreadWidth: spreadWidth),
        ) ??
        _placeInRow(
          desired: desired,
          radii: radii,
          leftBound: leftBound,
          rightBound: rightBound,
        );
    if (singleRow != null) {
      return _CelestialSeparation(
        centers: singleRow,
        radii: radii,
        lanes: null,
        laneRadius: 0,
        laneStep: 0,
        requiredHeight: 0,
      );
    }

    final laneRadius = radii.reduce(math.max);
    final laneStep = laneRadius * 2 + _minCoreClearance;
    final span = math.max(0.0, rightBound - leftBound);
    final perLane = math.max(1, (span / laneStep).floor());
    final laneCount = math.max(1, (radii.length / perLane).ceil());
    final lanes = <int>[
      for (var index = 0; index < radii.length; index += 1) index % laneCount,
    ];
    final centers = List<double>.filled(radii.length, leftBound + laneRadius);
    for (var lane = 0; lane < laneCount; lane += 1) {
      final indices = <int>[
        for (var index = 0; index < lanes.length; index += 1)
          if (lanes[index] == lane) index,
      ];
      final laneRadii = List<double>.filled(indices.length, laneRadius);
      final placed =
          _placeInRow(
            desired: <double>[for (final index in indices) desired[index]],
            radii: laneRadii,
            leftBound: leftBound,
            rightBound: rightBound,
          ) ??
          <double>[
            for (var slot = 0; slot < indices.length; slot += 1)
              leftBound + laneRadius + slot * laneStep,
          ];
      for (var slot = 0; slot < indices.length; slot += 1) {
        centers[indices[slot]] = placed[slot];
      }
    }

    return _CelestialSeparation(
      centers: centers,
      radii: radii,
      lanes: lanes,
      laneRadius: laneRadius,
      laneStep: laneStep,
      requiredHeight:
          _topPadding +
          _bottomPadding +
          laneRadius * 2 +
          (laneCount - 1) * laneStep,
    );
  }

  static double _spreadFloor({
    required List<double> radii,
    required double spreadWidth,
  }) {
    if (radii.length < 2) return 0;
    final inner = spreadWidth - radii.first - radii.last;
    if (inner <= 0) return 0;
    return inner / (radii.length - 1) * _minSpreadShare;
  }

  static List<double>? _placeInRow({
    required List<double> desired,
    required List<double> radii,
    required double leftBound,
    required double rightBound,
    double minSpacing = 0,
  }) {
    final count = desired.length;
    if (count == 0) return const <double>[];

    final cumulative = List<double>.filled(count, 0);
    for (var index = 1; index < count; index += 1) {
      cumulative[index] =
          cumulative[index - 1] +
          math.max(
            radii[index - 1] + radii[index] + _minCoreClearance,
            minSpacing,
          );
    }
    final required = cumulative[count - 1] + radii.first + radii.last;
    if (required > rightBound - leftBound) return null;

    final relaxed = _isotonicNonDecreasing(<double>[
      for (var index = 0; index < count; index += 1)
        desired[index] - cumulative[index],
    ]);

    final floor = leftBound + radii.first;
    final ceiling = rightBound - radii.last - cumulative[count - 1];
    if (ceiling < floor) return null;
    return <double>[
      for (var index = 0; index < count; index += 1)
        relaxed[index].clamp(floor, ceiling) + cumulative[index],
    ];
  }

  static List<double> _isotonicNonDecreasing(List<double> values) {
    final blockMeans = <double>[];
    final blockSizes = <int>[];
    for (final value in values) {
      var mean = value;
      var size = 1;
      while (blockMeans.isNotEmpty && blockMeans.last > mean) {
        final previousMean = blockMeans.removeLast();
        final previousSize = blockSizes.removeLast();
        mean =
            (mean * size + previousMean * previousSize) / (size + previousSize);
        size += previousSize;
      }
      blockMeans.add(mean);
      blockSizes.add(size);
    }
    return <double>[
      for (var block = 0; block < blockMeans.length; block += 1)
        for (var repeat = 0; repeat < blockSizes[block]; repeat += 1)
          blockMeans[block],
    ];
  }

  static List<CelestialEventProjection> project({
    required HomeEntryCelestialTimeline timeline,
    required Size size,
  }) {
    return layout(timeline: timeline, width: size.width).projections;
  }

  static CelestialTimelineDensity _densityFor({
    required int eventCount,
    required int independentCapacity,
  }) {
    if (eventCount <= 3) return CelestialTimelineDensity.sparse;
    if (eventCount <= independentCapacity) {
      return CelestialTimelineDensity.medium;
    }
    return CelestialTimelineDensity.dense;
  }

  static _CelestialDensityGeometry _geometryFor(
    CelestialTimelineDensity density, {
    required bool compact,
  }) {
    switch (density) {
      case CelestialTimelineDensity.sparse:
        return const _CelestialDensityGeometry(
          arcHeight: 6,
          stackLift: 2,
          xNudge: 3,
          sameDayX: 5,
          sameDayY: 3,
          minHeight: 72,
          maxHeight: 96,
        );
      case CelestialTimelineDensity.medium:
        return const _CelestialDensityGeometry(
          arcHeight: 14,
          stackLift: 8,
          xNudge: 7,
          sameDayX: 7,
          sameDayY: 6,
          minHeight: 96,
          maxHeight: 120,
        );
      case CelestialTimelineDensity.dense:
        return _CelestialDensityGeometry(
          arcHeight: 22,
          stackLift: 14,
          xNudge: 12,
          sameDayX: 9,
          sameDayY: 8,
          minHeight: 120,
          maxHeight: compact ? 136 : 148,
        );
    }
  }

  static double _spanFraction({
    required int index,
    required int eventCount,
    required int spanMicroseconds,
    required int offsetMicroseconds,
  }) {
    if (spanMicroseconds > 0) return offsetMicroseconds / spanMicroseconds;
    if (eventCount <= 1) return 0.5;
    return index / (eventCount - 1);
  }

  static _RawCelestialEventProjection _projectEvent({
    required HomeEntryCelestialEvent event,
    required int eventIndex,
    required int eventCount,
    required double spanFraction,
    required int sameDayOrdinal,
    required DateTime windowStartAt,
    required int totalDays,
    required double edgePadding,
    required double usableWidth,
    required double xNudgeLimit,
    required _CelestialDensityGeometry geometry,
    required CelestialTimelineDensity density,
    required double width,
  }) {
    final dayIndex = _daySlotIndex(
      event.occursAt,
      windowStartAt: windowStartAt,
      totalDays: totalDays,
    );
    final fraction = spanFraction;
    final wave = math.sin(fraction * math.pi);
    final dayPhase = dayIndex * 0.73 + fraction * math.pi * 2;
    final spiral = math.sin(dayPhase + eventIndex * 1.38);
    final stackLift =
        math.cos(dayPhase + sameDayOrdinal * 0.61) * geometry.stackLift;
    final sameDayRing = ((sameDayOrdinal + 1) / 2).floorToDouble();
    final sameDayDirection = sameDayOrdinal == 0
        ? 0.0
        : sameDayOrdinal.isOdd
        ? 1.0
        : -1.0;
    final sameDayX = sameDayDirection * sameDayRing * geometry.sameDayX;
    final sameDayY = sameDayDirection * sameDayRing * geometry.sameDayY;
    final xNudge = math.min(geometry.xNudge, xNudgeLimit);
    final x =
        (edgePadding + usableWidth * fraction + spiral * xNudge + sameDayX)
            .clamp(edgePadding * 0.55, width - edgePadding * 0.55)
            .toDouble();
    final y = -wave * geometry.arcHeight + stackLift + sameDayY;
    final visualDensity = _orbVisualDensityFor(density, eventCount: eventCount);
    final visualSpec = OrbVisualSpecResolver.resolve(
      styleToken: event.style.token,
      state: event.state,
      isNext: event.isNext,
      actionEnabled: event.action.enabled,
      density: visualDensity,
      interaction: const OrbVisualInteraction(),
      breathingPhase: 0,
      phaseSeed: event.eventId,
      environment: const OrbVisualEnvironment.fullMotion(),
    );

    return _RawCelestialEventProjection(
      event: event,
      rawOffset: Offset(x, y),
      visualRadius: visualSpec.core.radius,
      color: visualSpec.core.baseColor,
      normalized: fraction,
      visualDensity: visualDensity,
    );
  }

  static int _daySlotIndex(
    DateTime occursAt, {
    required DateTime windowStartAt,
    required int totalDays,
  }) {
    final startLocal = windowStartAt.toLocal();
    final eventLocal = occursAt.toLocal();
    final startDay = DateTime(
      startLocal.year,
      startLocal.month,
      startLocal.day,
    );
    final eventDay = DateTime(
      eventLocal.year,
      eventLocal.month,
      eventLocal.day,
    );
    return eventDay.difference(startDay).inDays.clamp(0, totalDays);
  }

  static OrbVisualDensity _orbVisualDensityFor(
    CelestialTimelineDensity density, {
    required int eventCount,
  }) {
    switch (density) {
      case CelestialTimelineDensity.sparse:
        return OrbVisualDensity.sparse(eventCount: eventCount);
      case CelestialTimelineDensity.medium:
        return OrbVisualDensity.medium;
      case CelestialTimelineDensity.dense:
        return OrbVisualDensity.dense;
    }
  }
}

class _CelestialSeparation {
  const _CelestialSeparation({
    required this.centers,
    required this.radii,
    required this.lanes,
    required this.laneRadius,
    required this.laneStep,
    required this.requiredHeight,
  });

  final List<double> centers;

  final List<double> radii;

  final List<int>? lanes;
  final double laneRadius;
  final double laneStep;
  final double requiredHeight;
}

class _CelestialDensityGeometry {
  const _CelestialDensityGeometry({
    required this.arcHeight,
    required this.stackLift,
    required this.xNudge,
    required this.sameDayX,
    required this.sameDayY,
    required this.minHeight,
    required this.maxHeight,
  });

  final double arcHeight;
  final double stackLift;
  final double xNudge;
  final double sameDayX;
  final double sameDayY;
  final double minHeight;
  final double maxHeight;
}

class _RawCelestialEventProjection {
  const _RawCelestialEventProjection({
    required this.event,
    required this.rawOffset,
    required this.visualRadius,
    required this.color,
    required this.normalized,
    required this.visualDensity,
  });

  final HomeEntryCelestialEvent event;
  final Offset rawOffset;
  final double visualRadius;
  final Color color;
  final double normalized;
  final OrbVisualDensity visualDensity;
}

class CelestialEventProjection {
  const CelestialEventProjection({
    required this.event,
    required this.offset,
    required this.horizonY,
    required this.visualRadius,
    required this.hitRadius,
    required this.color,
    required this.normalized,
    required this.density,
    required this.visualDensity,
  });

  final HomeEntryCelestialEvent event;
  final Offset offset;
  final double horizonY;
  final double visualRadius;
  final double hitRadius;
  final Color color;
  final double normalized;
  final CelestialTimelineDensity density;
  final OrbVisualDensity visualDensity;
}

class CelestialEventRenderProjection {
  const CelestialEventRenderProjection({
    required this.projection,
    required this.visualSpec,
  });

  final CelestialEventProjection projection;
  final OrbVisualSpec visualSpec;
}

class EventGlowPainter extends CustomPainter {
  const EventGlowPainter({required this.renderProjections});

  final List<CelestialEventRenderProjection> renderProjections;

  @override
  void paint(Canvas canvas, Size size) {
    if (renderProjections.isEmpty) return;


    for (final renderProjection in renderProjections) {
      _paintGlow(canvas, renderProjection);
      _paintReflection(canvas, renderProjection);
    }
  }

  void _paintGlow(
    Canvas canvas,
    CelestialEventRenderProjection renderProjection,
  ) {
    final projection = renderProjection.projection;
    final visualSpec = renderProjection.visualSpec;
    final aura = visualSpec.aura;
    final core = visualSpec.core;

    if (visualSpec.performance.shaderAuraAllowed) {
      final glowPaint = Paint()
        ..shader =
            RadialGradient(
              colors: [
                core.baseColor.withValues(alpha: aura.glowOpacity),
                core.baseColor.withValues(alpha: aura.glowOuterOpacity),
                Colors.transparent,
              ],
              stops: const [0.0, 0.46, 1.0],
            ).createShader(
              Rect.fromCircle(
                center: projection.offset,
                radius: aura.glowRadius,
              ),
            );
      canvas.drawCircle(projection.offset, aura.glowRadius, glowPaint);
    }

    final spillPaint = Paint()
      ..color = core.baseColor.withValues(alpha: aura.spillOpacity)
      ..maskFilter = visualSpec.performance.blurAllowed
          ? _blurFor(aura.spillBlurRadius)
          : null;
    canvas.drawOval(
      Rect.fromCenter(
        center: Offset(projection.offset.dx, projection.horizonY + 12),
        width: aura.propagationWidth,
        height: aura.propagationHeight,
      ),
      spillPaint,
    );
  }

  void _paintReflection(
    Canvas canvas,
    CelestialEventRenderProjection renderProjection,
  ) {
    final projection = renderProjection.projection;
    final visualSpec = renderProjection.visualSpec;
    if (!visualSpec.performance.shaderAuraAllowed) return;

    final depth = visualSpec.depth;
    final reflectionCenter = Offset(
      projection.offset.dx,
      projection.horizonY + 34 + projection.normalized * 10,
    );

    final paint = Paint()
      ..shader =
          RadialGradient(
            colors: [
              visualSpec.core.baseColor.withValues(
                alpha: depth.reflectionOpacity,
              ),
              Colors.transparent,
            ],
          ).createShader(
            Rect.fromCenter(
              center: reflectionCenter,
              width: depth.reflectionWidth,
              height: depth.reflectionHeight,
            ),
          );
    canvas.drawOval(
      Rect.fromCenter(
        center: reflectionCenter,
        width: depth.reflectionWidth,
        height: depth.reflectionHeight,
      ),
      paint,
    );
  }

  static final Map<double, MaskFilter> _blurCache = <double, MaskFilter>{};

  static MaskFilter _blurFor(double sigma) {
    final cached = _blurCache[sigma];
    if (cached != null) return cached;
    if (_blurCache.length >= 32) _blurCache.clear();
    return _blurCache[sigma] = MaskFilter.blur(BlurStyle.normal, sigma);
  }

  @override
  bool shouldRepaint(covariant EventGlowPainter oldDelegate) {
    final previous = oldDelegate.renderProjections;
    final current = renderProjections;
    if (identical(previous, current)) return false;
    if (previous.length != current.length) return true;
    for (var index = 0; index < current.length; index += 1) {
      if (!_paintsIdentically(previous[index], current[index])) return true;
    }
    return false;
  }

  static bool _paintsIdentically(
    CelestialEventRenderProjection left,
    CelestialEventRenderProjection right,
  ) {
    if (identical(left, right)) return true;
    final leftProjection = left.projection;
    final rightProjection = right.projection;
    if (leftProjection.offset != rightProjection.offset ||
        leftProjection.horizonY != rightProjection.horizonY ||
        leftProjection.normalized != rightProjection.normalized) {
      return false;
    }
    final leftSpec = left.visualSpec;
    final rightSpec = right.visualSpec;
    if (leftSpec.performance.shaderAuraAllowed !=
            rightSpec.performance.shaderAuraAllowed ||
        leftSpec.performance.blurAllowed != rightSpec.performance.blurAllowed) {
      return false;
    }
    if (leftSpec.core.baseColor != rightSpec.core.baseColor) return false;
    final leftAura = leftSpec.aura;
    final rightAura = rightSpec.aura;
    if (leftAura.glowRadius != rightAura.glowRadius ||
        leftAura.glowOpacity != rightAura.glowOpacity ||
        leftAura.glowOuterOpacity != rightAura.glowOuterOpacity ||
        leftAura.spillOpacity != rightAura.spillOpacity ||
        leftAura.spillBlurRadius != rightAura.spillBlurRadius ||
        leftAura.propagationWidth != rightAura.propagationWidth ||
        leftAura.propagationHeight != rightAura.propagationHeight) {
      return false;
    }
    final leftDepth = leftSpec.depth;
    final rightDepth = rightSpec.depth;
    return leftDepth.reflectionOpacity == rightDepth.reflectionOpacity &&
        leftDepth.reflectionWidth == rightDepth.reflectionWidth &&
        leftDepth.reflectionHeight == rightDepth.reflectionHeight;
  }
}

class CelestialEventInfoCard extends StatelessWidget {
  const CelestialEventInfoCard({
    super.key,
    required this.projection,
    required this.sectionSize,
    this.currentLessonTitle,
    this.onOpenEvent,
  });

  final CelestialEventProjection projection;
  final Size sectionSize;
  final String? currentLessonTitle;
  final VoidCallback? onOpenEvent;

  @override
  Widget build(BuildContext context) {
    final event = projection.event;
    final compact = sectionSize.width < 430;
    final cardWidth = math.min(sectionSize.width - 28, compact ? 302.0 : 336.0);
    final alignmentX = sectionSize.width <= 0
        ? 0.0
        : ((projection.offset.dx / sectionSize.width) * 2 - 1)
              .clamp(-1.0, 1.0)
              .toDouble();
    final isLegacyLessonRelease = event.supportsLegacyLessonRows;
    final isAvailable = event.state != 'upcoming';
    final unlockAt = event.unlockAt ?? event.occursAt;
    final displayUnlockAt = event.displayUnlockAt ?? unlockAt;
    final nextLessonTitle = _clean(event.lessonTitle) ?? event.title;
    final courseTitle = _clean(event.courseTitle);
    final currentTitle = _clean(currentLessonTitle);
    final eventTitle = isLegacyLessonRelease
        ? event.eventTitle ?? event.title
        : event.title;
    final statusLabel = isLegacyLessonRelease
        ? (isAvailable ? 'Redo nu' : _relativeDateLabel(displayUnlockAt))
        : _countdownLabel(event);
    final subtitle = _clean(event.subtitle);
    final teacherName = _gatheringTeacherName(event);
    final timeLabel = _countdownAbsoluteLabel(event) ?? statusLabel;
    final description = _clean(event.description ?? event.eventDescription);
    final actionLabel = _actionLabel(event);
    final isLiveClassroomAction = event.action.type == 'open_live_event';
    final actionKey = isLiveClassroomAction
        ? 'home-event-constellation-open-live-classroom'
        : isLegacyLessonRelease
        ? 'home-event-constellation-open-lesson'
        : 'home-event-constellation-open-action';
    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;
    final stackedHeader = MediaQuery.textScalerOf(context).scale(11) > 11;
    final titleText = Text(
      eventTitle,
      maxLines: stackedHeader ? null : 1,
      overflow: stackedHeader ? null : TextOverflow.ellipsis,
      style: theme.textTheme.labelLarge?.copyWith(
        color: colorScheme.onSurface.withValues(alpha: 0.92),
        fontWeight: FontWeight.w800,
      ),
    );
    final statusText = statusLabel == null
        ? null
        : Text(
            statusLabel,
            key: ValueKey<String>(
              'home-event-constellation-card-status-${event.eventId}',
            ),
            maxLines: stackedHeader ? null : 1,
            overflow: stackedHeader ? null : TextOverflow.ellipsis,
            style: theme.textTheme.labelSmall?.copyWith(
              color: colorScheme.primary,
              fontWeight: FontWeight.w800,
            ),
          );

    return AnimatedAlign(
      key: ValueKey<String>('home-event-constellation-card-${event.eventId}'),
      alignment: Alignment(alignmentX, 0),
      duration: const Duration(milliseconds: 220),
      curve: Curves.easeOutCubic,
      child: SizedBox(
        width: cardWidth.toDouble(),
        child: AnimatedOpacity(
          opacity: 1,
          duration: const Duration(milliseconds: 160),
          child: AnimatedScale(
            scale: 1,
            duration: const Duration(milliseconds: 220),
            curve: Curves.easeOutCubic,
            child: DecoratedBox(
              key: const ValueKey('home-event-constellation-card'),
              decoration: BoxDecoration(
                color: Colors.white.withValues(alpha: 0.74),
                borderRadius: BorderRadius.circular(20),
                border: Border.all(
                  color: colorScheme.outline.withValues(alpha: 0.16),
                ),
                gradient: LinearGradient(
                  begin: Alignment.topLeft,
                  end: Alignment.bottomRight,
                  colors: [
                    Colors.white.withValues(alpha: 0.82),
                    colorScheme.surface.withValues(alpha: 0.68),
                  ],
                ),
                boxShadow: [
                  BoxShadow(
                    color: colorScheme.shadow.withValues(alpha: 0.10),
                    blurRadius: 18,
                    offset: const Offset(0, 8),
                  ),
                  BoxShadow(
                    color: projection.color.withValues(alpha: 0.12),
                    blurRadius: 16,
                    spreadRadius: 1,
                  ),
                ],
              ),
              child: Padding(
                padding: EdgeInsets.fromLTRB(14, compact ? 10 : 12, 14, 12),
                child: DefaultTextStyle(
                  style:
                      theme.textTheme.bodySmall?.copyWith(
                        color: colorScheme.onSurface.withValues(alpha: 0.86),
                        height: 1.12,
                      ) ??
                      TextStyle(
                        color: colorScheme.onSurface.withValues(alpha: 0.86),
                        height: 1.12,
                      ),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      if (stackedHeader)
                        Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            titleText,
                            if (statusText != null) ...[
                              const SizedBox(height: 4),
                              statusText,
                            ],
                          ],
                        )
                      else
                        Row(
                          children: [
                            Expanded(child: titleText),
                            if (statusText != null) ...[
                              const SizedBox(width: 8),
                              statusText,
                            ],
                          ],
                        ),
                      const SizedBox(height: 7),
                      if (isLegacyLessonRelease) ...[
                        if (currentTitle != null)
                          _CelestialEventInfoRow(
                            label: 'Nuvarande',
                            value: currentTitle,
                            valueKey: 'home-event-constellation-current-lesson',
                          ),
                        _CelestialEventInfoRow(
                          label: 'N\u00e4sta',
                          value: nextLessonTitle,
                          valueKey: 'home-event-constellation-next-lesson',
                        ),
                        if (courseTitle != null)
                          _CelestialEventInfoRow(
                            label: 'Kurs',
                            value: courseTitle,
                            valueKey: 'home-event-constellation-course',
                          ),
                        _CelestialEventInfoRow(
                          label: 'Datum',
                          value: isAvailable
                              ? 'Redo nu'
                              : _formatDateOnly(displayUnlockAt),
                          valueKey: 'home-event-constellation-available',
                        ),
                        _CelestialEventInfoRow(
                          label: 'Relativt',
                          value: isAvailable
                              ? 'Redo nu'
                              : _relativeDateLabel(displayUnlockAt),
                          valueKey: 'home-event-constellation-relative-time',
                        ),
                      ] else ...[
                        if (teacherName != null) ...[
                          Text.rich(
                            key: ValueKey<String>(
                              'home-event-constellation-teacher-booking',
                            ),
                            TextSpan(
                              children: [
                                TextSpan(
                                  text: teacherName,
                                  style: theme.textTheme.bodySmall?.copyWith(
                                    color: colorScheme.onSurface,
                                    fontWeight: FontWeight.w800,
                                    height: 1.12,
                                  ),
                                ),
                                const TextSpan(text: ' har bokat en samling'),
                              ],
                            ),
                            maxLines: 2,
                            overflow: TextOverflow.ellipsis,
                          ),
                          const SizedBox(height: 6),
                        ],
                        if (subtitle != null)
                          _CelestialEventInfoRow(
                            label: 'Info',
                            value: subtitle,
                            valueKey: 'home-event-constellation-subtitle',
                          ),
                        if (description != null)
                          _CelestialEventInfoRow(
                            label: 'Detaljer',
                            value: description,
                            valueKey: 'home-event-constellation-description',
                            multiline: true,
                          ),
                        if (timeLabel != null)
                          _CelestialEventInfoRow(
                            label: 'Tid',
                            value: timeLabel,
                            valueKey: 'home-event-constellation-countdown',
                          ),
                      ],
                      if (actionLabel != null && onOpenEvent != null) ...[
                        const SizedBox(height: 8),
                        Align(
                          alignment: Alignment.centerRight,
                          child: GradientButton.icon(
                            key: ValueKey<String>(actionKey),
                            onPressed: onOpenEvent,
                            borderRadius: br12,
                            padding: const EdgeInsets.symmetric(
                              horizontal: 14,
                              vertical: 9,
                            ),
                            spacing: 8,
                            icon: Icon(
                              isLiveClassroomAction
                                  ? Icons.meeting_room_outlined
                                  : Icons.auto_awesome_rounded,
                              size: 16,
                              color: Colors.white,
                            ),
                            label: Text(
                              actionLabel,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: theme.textTheme.labelLarge?.copyWith(
                                color: Colors.white,
                                fontWeight: FontWeight.w800,
                              ),
                            ),
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  static String? _gatheringTeacherName(HomeEntryCelestialEvent event) {
    final gathering = event.payload['cross_classroom_gathering'];
    if (gathering is! Map) return null;
    final value = gathering['teacher_display_name'];
    return value is String ? _clean(value) : null;
  }

  static String? _clean(String? value) {
    final text = value?.trim();
    if (text == null || text.isEmpty) return null;
    return text;
  }

  static String _formatDateOnly(DateTime value) {
    final local = value.toLocal();
    return '${local.day} ${_monthName(local.month)}';
  }

  static String _relativeDateLabel(DateTime value) {
    final now = DateTime.now().toLocal();
    final local = value.toLocal();
    final today = DateTime(now.year, now.month, now.day);
    final targetDate = DateTime(local.year, local.month, local.day);
    final days = targetDate.difference(today).inDays;
    if (days <= 0) return 'senare idag';
    if (days == 1) return 'imorgon';
    return 'om $days dagar';
  }

  static String? _countdownAbsoluteLabel(HomeEntryCelestialEvent event) {
    final countdown = event.countdown;
    if (!countdown.hasTarget) return null;
    final targetAt = countdown.targetAt;
    if (targetAt == null) return null;
    if (!targetAt.isAfter(DateTime.now())) return 'Har passerat';
    final absolute = _absoluteMomentLabel(targetAt);
    return countdown.mode == 'until_ends' ? 'Slutar $absolute' : absolute;
  }

  static String _absoluteMomentLabel(DateTime value) {
    final local = value.toLocal();
    final now = DateTime.now().toLocal();
    final today = DateTime(now.year, now.month, now.day);
    final targetDate = DateTime(local.year, local.month, local.day);
    final days = targetDate.difference(today).inDays;
    final time = _formatClock(local);
    if (days == 0) return 'idag $time';
    if (days == 1) return 'imorgon $time';
    if (days > 1 && days < 7) return '${_weekdayName(local.weekday)} $time';
    return '${_formatDateOnly(local)} $time';
  }

  static String _formatClock(DateTime local) {
    final hour = local.hour.toString().padLeft(2, '0');
    final minute = local.minute.toString().padLeft(2, '0');
    return 'kl $hour:$minute';
  }

  static String _weekdayName(int weekday) {
    return switch (weekday) {
      DateTime.monday => 'm\u00e5ndag',
      DateTime.tuesday => 'tisdag',
      DateTime.wednesday => 'onsdag',
      DateTime.thursday => 'torsdag',
      DateTime.friday => 'fredag',
      DateTime.saturday => 'l\u00f6rdag',
      DateTime.sunday => 's\u00f6ndag',
      _ => '',
    };
  }

  static String? _countdownLabel(HomeEntryCelestialEvent event) {
    final countdown = event.countdown;
    if (!countdown.hasTarget) return null;
    final targetAt = countdown.targetAt;
    if (targetAt == null) return null;
    if (!targetAt.isAfter(DateTime.now())) return 'Har passerat';
    final relative = _relativeDateLabel(targetAt);
    return countdown.mode == 'until_ends' ? 'Slutar $relative' : relative;
  }

  static String? _actionLabel(HomeEntryCelestialEvent event) {
    final label = _clean(event.action.label);
    if (label != null) return label;
    if (event.supportsLegacyLessonRows && event.action.type == 'open_lesson') {
      return '\u00d6ppna lektion';
    }
    return null;
  }

  static String _monthName(int month) {
    return switch (month) {
      1 => 'januari',
      2 => 'februari',
      3 => 'mars',
      4 => 'april',
      5 => 'maj',
      6 => 'juni',
      7 => 'juli',
      8 => 'augusti',
      9 => 'september',
      10 => 'oktober',
      11 => 'november',
      12 => 'december',
      _ => '',
    };
  }
}

class _CelestialEventInfoRow extends StatelessWidget {
  const _CelestialEventInfoRow({
    required this.label,
    required this.value,
    required this.valueKey,
    this.multiline = false,
  });

  final String label;
  final String value;
  final String valueKey;
  final bool multiline;

  @override
  Widget build(BuildContext context) {
    final colorScheme = Theme.of(context).colorScheme;
    final labelText = Text(
      label,
      maxLines: multiline ? null : 1,
      overflow: multiline ? null : TextOverflow.ellipsis,
      style: TextStyle(
        color: colorScheme.onSurface.withValues(alpha: 0.54),
        fontSize: 10.5,
        fontWeight: FontWeight.w700,
      ),
    );
    final valueText = Text(
      value,
      key: ValueKey<String>(valueKey),
      maxLines: multiline ? null : 1,
      overflow: multiline ? null : TextOverflow.ellipsis,
      style: TextStyle(
        color: colorScheme.onSurface.withValues(alpha: 0.88),
        fontSize: 11.5,
        fontWeight: FontWeight.w700,
      ),
    );
    return Padding(
      padding: const EdgeInsets.only(top: 3),
      child: multiline
          ? Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [labelText, const SizedBox(height: 2), valueText],
            )
          : Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                SizedBox(width: 74, child: labelText),
                const SizedBox(width: 8),
                Expanded(child: valueText),
              ],
            ),
    );
  }
}

class CelestialEventOrb extends StatelessWidget {
  const CelestialEventOrb({
    super.key,
    required this.projection,
    required this.visualSpec,
    required this.onHoverChanged,
    this.onTap,
  });

  final CelestialEventProjection projection;
  final OrbVisualSpec visualSpec;
  final ValueChanged<bool> onHoverChanged;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final event = projection.event;
    final core = visualSpec.core;
    final depth = visualSpec.depth;
    final aura = visualSpec.aura;
    final state = visualSpec.state;
    final animation = visualSpec.animation;
    final performance = visualSpec.performance;
    final size = core.radius * 2;
    final hitSize = projection.hitRadius * 2;
    final message = [
      event.title,
      if (event.subtitle != null && event.subtitle!.trim().isNotEmpty)
        event.subtitle!,
      _formatDate(event.occursAt),
    ].join(' · ');

    return Positioned(
      left: projection.offset.dx - projection.hitRadius,
      top: projection.offset.dy - projection.hitRadius,
      child: Tooltip(
        message: message,
        child: Semantics(
          button: onTap != null,
          label: message,
          child: MouseRegion(
            cursor: SystemMouseCursors.click,
            onEnter: (_) => onHoverChanged(true),
            onExit: (_) => onHoverChanged(false),
            child: GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTap: onTap,
              child: SizedBox.square(
                key: ValueKey<String>(
                  'home-event-constellation-hit-${event.eventId}',
                ),
                dimension: hitSize,
                child: Center(
                  child: AnimatedScale(
                    scale: state.selectedScale,
                    duration: animation.selectionTransitionDuration,
                    curve: animation.selectionTransitionCurve,
                    child: Transform.scale(
                      scale: state.primaryScale,
                      child: Opacity(
                        opacity: state.opacity,
                        child: SizedBox.square(
                          key: ValueKey<String>(
                            'home-event-constellation-orb-${event.eventId}',
                          ),
                          dimension: size,
                          child: DecoratedBox(
                            decoration: BoxDecoration(
                              shape: BoxShape.circle,
                              color: core.fillColor,
                              boxShadow: [
                                BoxShadow(
                                  color: core.baseColor.withValues(
                                    alpha: aura.coreShadowOpacity,
                                  ),
                                  blurRadius: performance.blurAllowed
                                      ? aura.coreShadowBlurRadius
                                      : 0,
                                  spreadRadius: aura.spreadRadius,
                                ),
                                BoxShadow(
                                  color: Colors.white.withValues(
                                    alpha: depth.highlightOpacity,
                                  ),
                                  blurRadius: performance.blurAllowed
                                      ? depth.highlightBlurRadius
                                      : 0,
                                  spreadRadius: depth.highlightSpreadRadius,
                                ),
                              ],
                              gradient: _coreGradient(core, depth),
                            ),
                          ),
                        ),
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  RadialGradient _coreGradient(OrbCoreSpec core, OrbDepthSpec depth) {
    final glassIntensity = depth.glassIntensity;
    final glassHighlightOpacity = depth.glassHighlightOpacity;
    final glassRefractionStrength = depth.glassRefractionStrength;
    if (glassIntensity <= 0 &&
        glassHighlightOpacity <= 0 &&
        glassRefractionStrength <= 0) {
      return RadialGradient(colors: [core.centerColor, core.edgeColor]);
    }
    final highlightStrength = (glassHighlightOpacity / 0.06)
        .clamp(0.0, 1.0)
        .toDouble();
    final refractionStrength = (glassRefractionStrength / 0.04)
        .clamp(0.0, 1.0)
        .toDouble();

    return RadialGradient(
      center: Alignment(
        -0.22 * highlightStrength - 0.035 * refractionStrength,
        -0.28 * highlightStrength + 0.025 * refractionStrength,
      ),
      radius: 0.74 + glassIntensity * 0.08 - glassRefractionStrength * 0.18,
      colors: [
        core.centerColor,
        Color.lerp(
          core.centerColor,
          core.baseColor,
          glassIntensity * 0.55 +
              glassHighlightOpacity * 0.80 +
              glassRefractionStrength * 0.90,
        )!,
        Color.lerp(
          core.edgeColor,
          core.baseColor,
          glassIntensity * 0.48 + glassRefractionStrength * 0.65,
        )!,
      ],
      stops: [
        0.0,
        (0.62 +
                glassIntensity * 0.22 -
                glassHighlightOpacity * 1.10 +
                glassRefractionStrength * 0.55)
            .clamp(0.58, 0.66)
            .toDouble(),
        1.0,
      ],
    );
  }

  String _formatDate(DateTime value) {
    final local = value.toLocal();
    final day = local.day.toString().padLeft(2, '0');
    final month = local.month.toString().padLeft(2, '0');
    final hour = local.hour.toString().padLeft(2, '0');
    final minute = local.minute.toString().padLeft(2, '0');
    return '$day/$month $hour:$minute';
  }
}
