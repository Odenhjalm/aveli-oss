import 'dart:collection';
import 'dart:math' as math;
import 'dart:ui' as ui;

import 'package:flutter/foundation.dart';
import 'package:flutter/scheduler.dart';

import 'aveli_observability.dart';
import 'lesson_editor_runtime_timeline.dart';

const String lessonEditorFrameTimingObservedEvent =
    'lesson_editor.frame_timing.observed';
const String lessonEditorFrameTimingJankEvent =
    'lesson_editor.frame_timing.jank_detected';
const String lessonEditorFrameTimingSummaryEvent =
    'lesson_editor.frame_timing.session_summary';

const String lessonEditorFrameBudgetDisplayRefreshRate = 'display_refresh_rate';
const String lessonEditorFrameBudgetFallback60Hz = 'fallback_60hz';
const String lessonEditorFrameBudgetUnavailable = 'unavailable';

const String lessonEditorFrameTimingUnavailable = 'timing_unavailable';
const String lessonEditorFrameWithinBudget = 'within_budget';
const String lessonEditorFrameNearBudget = 'near_budget';
const String lessonEditorFrameOverBudget = 'over_budget';
const String lessonEditorFrameSevereJank = 'severe_jank';

typedef LessonEditorAddTimingsCallback =
    void Function(TimingsCallback callback);
typedef LessonEditorRemoveTimingsCallback =
    void Function(TimingsCallback callback);

final class LessonEditorFrameBudget {
  const LessonEditorFrameBudget({
    required this.frameBudgetUs,
    required this.budgetSource,
  });

  factory LessonEditorFrameBudget.fromRefreshRate(double? refreshRate) {
    if (refreshRate != null && refreshRate.isFinite && refreshRate > 0) {
      return LessonEditorFrameBudget(
        frameBudgetUs: (1000000 / refreshRate).round(),
        budgetSource: lessonEditorFrameBudgetDisplayRefreshRate,
      );
    }
    return const LessonEditorFrameBudget(
      frameBudgetUs: 16667,
      budgetSource: lessonEditorFrameBudgetFallback60Hz,
    );
  }

  const LessonEditorFrameBudget.unavailable()
    : frameBudgetUs = null,
      budgetSource = lessonEditorFrameBudgetUnavailable;

  final int? frameBudgetUs;
  final String budgetSource;
}

@visibleForTesting
final class LessonEditorFrameTimingAnalysis {
  const LessonEditorFrameTimingAnalysis({
    required this.classification,
    required this.timingDataComplete,
    required this.buildOverBudget,
    required this.rasterOverBudget,
    required this.totalOverBudget,
    required this.overBudgetUs,
  });

  final String classification;
  final bool timingDataComplete;
  final bool buildOverBudget;
  final bool rasterOverBudget;
  final bool totalOverBudget;
  final int overBudgetUs;
}

@visibleForTesting
LessonEditorFrameTimingAnalysis analyzeLessonEditorFrameTiming({
  required int? buildDurationUs,
  required int? rasterDurationUs,
  required int? totalSpanUs,
  required int? frameBudgetUs,
}) {
  final hasTiming =
      buildDurationUs != null &&
      rasterDurationUs != null &&
      totalSpanUs != null &&
      buildDurationUs >= 0 &&
      rasterDurationUs >= 0 &&
      totalSpanUs >= 0 &&
      frameBudgetUs != null &&
      frameBudgetUs > 0;
  if (!hasTiming) {
    return const LessonEditorFrameTimingAnalysis(
      classification: lessonEditorFrameTimingUnavailable,
      timingDataComplete: false,
      buildOverBudget: false,
      rasterOverBudget: false,
      totalOverBudget: false,
      overBudgetUs: 0,
    );
  }

  final budget = frameBudgetUs;
  final buildOverBudget = buildDurationUs > budget;
  final rasterOverBudget = rasterDurationUs > budget;
  final totalOverBudget = totalSpanUs > budget;
  final maxRelevant = math.max(
    buildDurationUs,
    math.max(rasterDurationUs, totalSpanUs),
  );
  final overBudgetUs = math.max(0, maxRelevant - budget);
  final classification = maxRelevant >= budget * 2
      ? lessonEditorFrameSevereJank
      : buildOverBudget || rasterOverBudget || totalOverBudget
      ? lessonEditorFrameOverBudget
      : maxRelevant >= budget * 0.75
      ? lessonEditorFrameNearBudget
      : lessonEditorFrameWithinBudget;

  return LessonEditorFrameTimingAnalysis(
    classification: classification,
    timingDataComplete: true,
    buildOverBudget: buildOverBudget,
    rasterOverBudget: rasterOverBudget,
    totalOverBudget: totalOverBudget,
    overBudgetUs: overBudgetUs,
  );
}

final class LessonEditorFrameTimingObserver {
  LessonEditorFrameTimingObserver({
    LessonEditorAddTimingsCallback? addTimingsCallback,
    LessonEditorRemoveTimingsCallback? removeTimingsCallback,
    int maxRecentEditorEvents = 100,
    int maxFrameSamples = 1000,
    bool emitHealthyFrameDetails = !kReleaseMode,
  }) : _addTimingsCallback =
           addTimingsCallback ?? SchedulerBinding.instance.addTimingsCallback,
       _removeTimingsCallback =
           removeTimingsCallback ??
           SchedulerBinding.instance.removeTimingsCallback,
       _maxRecentEditorEvents = maxRecentEditorEvents,
       _maxFrameSamples = maxFrameSamples,
       _emitHealthyFrameDetails = emitHealthyFrameDetails;

  static final Set<LessonEditorFrameTimingObserver> _activeObservers =
      <LessonEditorFrameTimingObserver>{};

  static void observeEditorTracePayload(Map<String, Object?> payload) {
    if (_activeObservers.isEmpty) return;
    final event = _RecentEditorEvent.fromPayload(payload);
    if (event == null || event.isFrameTimingEvent) return;
    for (final observer in List<LessonEditorFrameTimingObserver>.of(
      _activeObservers,
    )) {
      observer._observeEditorEvent(event);
    }
  }

  @visibleForTesting
  static void resetForTesting() {
    for (final observer in List<LessonEditorFrameTimingObserver>.of(
      _activeObservers,
    )) {
      observer.stop(reason: 'test_reset');
    }
    _activeObservers.clear();
  }

  final LessonEditorAddTimingsCallback _addTimingsCallback;
  final LessonEditorRemoveTimingsCallback _removeTimingsCallback;
  final int _maxRecentEditorEvents;
  final int _maxFrameSamples;
  final bool _emitHealthyFrameDetails;
  final Queue<_RecentEditorEvent> _recentEditorEvents =
      Queue<_RecentEditorEvent>();
  final List<int> _totalSpanSamples = <int>[];
  final Map<String, int> _jankPrecedingEventCounts = <String, int>{};

  String? _editorSessionKey;
  String? _lessonId;
  String? _courseId;
  int? _frameBudgetUs;
  String _budgetSource = lessonEditorFrameBudgetUnavailable;
  int _frameSequence = 0;
  int _framesObserved = 0;
  int _framesWithCompleteTiming = 0;
  int _framesWithinBudget = 0;
  int _nearBudgetFrames = 0;
  int _overBudgetFrames = 0;
  int _severeJankFrames = 0;
  int _buildDurationSumUs = 0;
  int _rasterDurationSumUs = 0;
  int _totalSpanSumUs = 0;
  int _maxBuildDurationUs = 0;
  int _maxRasterDurationUs = 0;
  int _maxTotalSpanUs = 0;
  double? _attachedAtMs;
  bool _attached = false;
  late final TimingsCallback _callback = _handleTimings;

  bool get isAttached => _attached;

  void start({
    required String editorSessionKey,
    required String? lessonId,
    required String? courseId,
    required int? frameBudgetUs,
    required String budgetSource,
  }) {
    final normalizedSessionKey = editorSessionKey.trim();
    if (normalizedSessionKey.isEmpty) {
      stop(reason: 'empty_editor_session_key');
      return;
    }
    if (_attached && _editorSessionKey == normalizedSessionKey) {
      _lessonId = _normalizeOptionalId(lessonId);
      _courseId = _normalizeOptionalId(courseId);
      _frameBudgetUs = frameBudgetUs;
      _budgetSource = budgetSource;
      return;
    }
    if (_attached) {
      stop(reason: 'editor_frame_timing_session_changed');
    }

    _resetSessionState();
    _editorSessionKey = normalizedSessionKey;
    _lessonId = _normalizeOptionalId(lessonId);
    _courseId = _normalizeOptionalId(courseId);
    _frameBudgetUs = frameBudgetUs;
    _budgetSource = budgetSource;
    _attachedAtMs = AveliObservability.currentMonotonicMs;
    _attached = true;
    _activeObservers.add(this);
    _addTimingsCallback(_callback);
  }

  void stop({String reason = 'stopped'}) {
    if (!_attached) return;
    _emitSessionSummary(reason: reason);
    _activeObservers.remove(this);
    _removeTimingsCallback(_callback);
    _attached = false;
    _editorSessionKey = null;
    _lessonId = null;
    _courseId = null;
    _frameBudgetUs = null;
    _budgetSource = lessonEditorFrameBudgetUnavailable;
    _attachedAtMs = null;
    _recentEditorEvents.clear();
  }

  @visibleForTesting
  void handleTimingsForTesting(List<ui.FrameTiming> timings) {
    _handleTimings(timings);
  }

  void _observeEditorEvent(_RecentEditorEvent event) {
    if (!_attached) return;
    if (!_matchesActiveEditorSession(event)) return;
    _recentEditorEvents.add(event);
    while (_recentEditorEvents.length > _maxRecentEditorEvents) {
      _recentEditorEvents.removeFirst();
    }
  }

  bool _matchesActiveEditorSession(_RecentEditorEvent event) {
    if (event.courseId != null && _courseId != null) {
      if (event.courseId != _courseId) return false;
    }
    if (event.lessonId != null && _lessonId != null) {
      return event.lessonId == _lessonId;
    }
    if (event.editorSessionId != null && _editorSessionKey != null) {
      return _editorSessionKey!.contains(event.editorSessionId!);
    }
    return event.courseId == _courseId || event.lessonId == _lessonId;
  }

  void _handleTimings(List<ui.FrameTiming> timings) {
    if (!_attached) return;
    for (final timing in timings) {
      _recordTiming(timing);
    }
  }

  void _recordTiming(ui.FrameTiming timing) {
    final buildDurationUs = timing.buildDuration.inMicroseconds;
    final rasterDurationUs = timing.rasterDuration.inMicroseconds;
    final vsyncOverheadUs = timing.vsyncOverhead.inMicroseconds;
    final totalSpanUs = timing.totalSpan.inMicroseconds;
    final analysis = analyzeLessonEditorFrameTiming(
      buildDurationUs: buildDurationUs,
      rasterDurationUs: rasterDurationUs,
      totalSpanUs: totalSpanUs,
      frameBudgetUs: _frameBudgetUs,
    );
    _frameSequence += 1;
    _framesObserved += 1;
    _recordAggregate(
      analysis: analysis,
      buildDurationUs: buildDurationUs,
      rasterDurationUs: rasterDurationUs,
      totalSpanUs: totalSpanUs,
    );
    final correlation = _correlateFrame(timing.frameNumber);
    if (analysis.classification == lessonEditorFrameOverBudget ||
        analysis.classification == lessonEditorFrameSevereJank) {
      final precedingId = correlation.precedingEditorEventId;
      if (precedingId != null) {
        _jankPrecedingEventCounts.update(
          precedingId,
          (count) => count + 1,
          ifAbsent: () => 1,
        );
      }
    }
    final eventData = _frameEventData(
      timing: timing,
      buildDurationUs: buildDurationUs,
      rasterDurationUs: rasterDurationUs,
      vsyncOverheadUs: vsyncOverheadUs,
      totalSpanUs: totalSpanUs,
      analysis: analysis,
      correlation: correlation,
    );
    if (_emitHealthyFrameDetails ||
        analysis.classification == lessonEditorFrameTimingUnavailable) {
      _emitFrameTimingEvent(lessonEditorFrameTimingObservedEvent, eventData);
    }
    if (analysis.classification == lessonEditorFrameOverBudget ||
        analysis.classification == lessonEditorFrameSevereJank) {
      _emitFrameTimingEvent(lessonEditorFrameTimingJankEvent, eventData);
    }
  }

  void _recordAggregate({
    required LessonEditorFrameTimingAnalysis analysis,
    required int buildDurationUs,
    required int rasterDurationUs,
    required int totalSpanUs,
  }) {
    if (analysis.timingDataComplete) {
      _framesWithCompleteTiming += 1;
      _buildDurationSumUs += buildDurationUs;
      _rasterDurationSumUs += rasterDurationUs;
      _totalSpanSumUs += totalSpanUs;
      _maxBuildDurationUs = math.max(_maxBuildDurationUs, buildDurationUs);
      _maxRasterDurationUs = math.max(_maxRasterDurationUs, rasterDurationUs);
      _maxTotalSpanUs = math.max(_maxTotalSpanUs, totalSpanUs);
      if (_totalSpanSamples.length < _maxFrameSamples) {
        _totalSpanSamples.add(totalSpanUs);
      }
    }
    switch (analysis.classification) {
      case lessonEditorFrameWithinBudget:
        _framesWithinBudget += 1;
        break;
      case lessonEditorFrameNearBudget:
        _nearBudgetFrames += 1;
        break;
      case lessonEditorFrameOverBudget:
        _overBudgetFrames += 1;
        break;
      case lessonEditorFrameSevereJank:
        _severeJankFrames += 1;
        break;
    }
  }

  _FrameCorrelation _correlateFrame(int flutterFrameNumber) {
    final events = _recentEditorEvents.toList(growable: false);
    if (events.isEmpty) return const _FrameCorrelation.background();
    final frameNumberAvailable = flutterFrameNumber >= 0;
    final nowMs = AveliObservability.currentMonotonicMs;
    List<_RecentEditorEvent> candidates;
    if (frameNumberAvailable) {
      candidates = events
          .where(
            (event) =>
                event.flutterFrameNumber != null &&
                event.flutterFrameNumber! >= 0 &&
                event.flutterFrameNumber! <= flutterFrameNumber,
          )
          .toList(growable: false);
      if (candidates.isNotEmpty) {
        final precedingChain = _latestCausalChainId(candidates);
        final primary = candidates.lastWhere(
          (event) => !event.isCausalChainEvent,
          orElse: () => candidates.last,
        );
        return _FrameCorrelation(
          precedingEditorEventId: primary.safeEventId,
          precedingEditorEventSequence: primary.sequence,
          precedingCausalChainId: precedingChain,
          elapsedFromPrecedingEventMs: (nowMs - primary.monotonicMs)
              .clamp(0.0, double.infinity)
              .round(),
          precedingEventCount: candidates.length,
          correlationConfidence: 'High',
        );
      }
    }

    final timeCandidates = events
        .where((event) {
          final elapsedMs = nowMs - event.monotonicMs;
          return elapsedMs >= 0 && elapsedMs <= event.correlationWindowMs;
        })
        .toList(growable: false);
    if (timeCandidates.isEmpty) return const _FrameCorrelation.background();
    final precedingChain = _latestCausalChainId(timeCandidates);
    final primary = timeCandidates.lastWhere(
      (event) => !event.isCausalChainEvent,
      orElse: () => timeCandidates.last,
    );
    return _FrameCorrelation(
      precedingEditorEventId: primary.safeEventId,
      precedingEditorEventSequence: primary.sequence,
      precedingCausalChainId: precedingChain,
      elapsedFromPrecedingEventMs: (nowMs - primary.monotonicMs)
          .clamp(0.0, double.infinity)
          .round(),
      precedingEventCount: timeCandidates.length,
      correlationConfidence: frameNumberAvailable ? 'Low' : 'Low',
    );
  }

  String? _latestCausalChainId(List<_RecentEditorEvent> events) {
    for (final event in events.reversed) {
      if (event.causalChainId != null) return event.causalChainId;
    }
    return null;
  }

  Map<String, Object?> _frameEventData({
    required ui.FrameTiming timing,
    required int buildDurationUs,
    required int rasterDurationUs,
    required int vsyncOverheadUs,
    required int totalSpanUs,
    required LessonEditorFrameTimingAnalysis analysis,
    required _FrameCorrelation correlation,
  }) {
    return <String, Object?>{
      'frame_timing_session_id': _editorSessionKey,
      'editor_session_key': _editorSessionKey,
      'lesson_id': _lessonId,
      'course_id': _courseId,
      'frame_sequence': _frameSequence,
      'flutter_frame_number': timing.frameNumber,
      'build_duration_us': buildDurationUs,
      'raster_duration_us': rasterDurationUs,
      'vsync_overhead_us': vsyncOverheadUs,
      'total_span_us': totalSpanUs,
      'frame_budget_us': _frameBudgetUs,
      'budget_source': _budgetSource,
      'over_budget_us': analysis.overBudgetUs,
      'build_over_budget': analysis.buildOverBudget,
      'raster_over_budget': analysis.rasterOverBudget,
      'total_over_budget': analysis.totalOverBudget,
      'jank_classification': analysis.classification,
      'preceding_editor_event_id': correlation.precedingEditorEventId,
      'preceding_editor_event_sequence':
          correlation.precedingEditorEventSequence,
      'preceding_causal_chain_id': correlation.precedingCausalChainId,
      'elapsed_from_preceding_event_ms':
          correlation.elapsedFromPrecedingEventMs,
      'preceding_event_count': correlation.precedingEventCount,
      'correlation_confidence': correlation.correlationConfidence,
      'timing_data_complete': analysis.timingDataComplete,
      'platform': AveliObservability.platform,
      'runtime_mode': AveliObservability.environment,
    };
  }

  void _emitSessionSummary({required String reason}) {
    final attachedAtMs = _attachedAtMs;
    final nowMs = AveliObservability.currentMonotonicMs;
    final completeFrames = _framesWithCompleteTiming;
    final percentilesAvailable =
        _totalSpanSamples.length >= 5 &&
        _totalSpanSamples.length == completeFrames;
    final sortedSamples = percentilesAvailable
        ? (List<int>.from(_totalSpanSamples)..sort())
        : const <int>[];
    _emitFrameTimingEvent(
      lessonEditorFrameTimingSummaryEvent,
      <String, Object?>{
        'frame_timing_session_id': _editorSessionKey,
        'editor_session_key': _editorSessionKey,
        'lesson_id': _lessonId,
        'course_id': _courseId,
        'reason': reason,
        'frames_observed': _framesObserved,
        'frames_with_complete_timing': completeFrames,
        'frames_within_budget': _framesWithinBudget,
        'near_budget_frames': _nearBudgetFrames,
        'over_budget_frames': _overBudgetFrames,
        'severe_jank_frames': _severeJankFrames,
        'max_build_duration_us': _maxBuildDurationUs,
        'max_raster_duration_us': _maxRasterDurationUs,
        'max_total_span_us': _maxTotalSpanUs,
        'average_build_duration_us': completeFrames == 0
            ? null
            : (_buildDurationSumUs / completeFrames).round(),
        'average_raster_duration_us': completeFrames == 0
            ? null
            : (_rasterDurationSumUs / completeFrames).round(),
        'average_total_span_us': completeFrames == 0
            ? null
            : (_totalSpanSumUs / completeFrames).round(),
        if (percentilesAvailable)
          'p50_total_span_us': _percentile(sortedSamples, 0.50),
        if (percentilesAvailable)
          'p95_total_span_us': _percentile(sortedSamples, 0.95),
        'percentiles_available': percentilesAvailable,
        'percentile_sample_count': _totalSpanSamples.length,
        'percentile_min_sample_count': 5,
        'percentile_samples_limited': _totalSpanSamples.length < completeFrames,
        'top_preceding_event_ids_for_jank': _topJankPrecedingEventIds(),
        'timing_coverage_complete': _framesObserved == completeFrames,
        'observer_attached_ms': attachedAtMs == null
            ? null
            : (nowMs - attachedAtMs).clamp(0.0, double.infinity).round(),
        'frame_budget_us': _frameBudgetUs,
        'budget_source': _budgetSource,
        'platform': AveliObservability.platform,
        'runtime_mode': AveliObservability.environment,
      },
    );
  }

  int _percentile(List<int> sortedSamples, double percentile) {
    if (sortedSamples.isEmpty) return 0;
    final index = ((sortedSamples.length - 1) * percentile).ceil();
    final clampedIndex = index.clamp(0, sortedSamples.length - 1);
    return sortedSamples[clampedIndex];
  }

  List<String> _topJankPrecedingEventIds() {
    final entries = _jankPrecedingEventCounts.entries.toList(growable: false)
      ..sort((a, b) => b.value.compareTo(a.value));
    return entries.take(5).map((entry) => entry.key).toList(growable: false);
  }

  void _emitFrameTimingEvent(String eventName, Map<String, Object?> data) {
    final payload = AveliObservability.emit(
      eventName: eventName,
      category: ObservabilityCategory.editor,
      phase: 'frame_timing',
      owner: 'lesson_editor_frame_timing_observer',
      severity: ObservabilitySeverity.debug,
      consolePrefix: '[AveliEditorTrace]',
      data: data,
    );
    LessonEditorRuntimeTimelineCollector.observePayload(payload);
  }

  void _resetSessionState() {
    _recentEditorEvents.clear();
    _totalSpanSamples.clear();
    _jankPrecedingEventCounts.clear();
    _frameSequence = 0;
    _framesObserved = 0;
    _framesWithCompleteTiming = 0;
    _framesWithinBudget = 0;
    _nearBudgetFrames = 0;
    _overBudgetFrames = 0;
    _severeJankFrames = 0;
    _buildDurationSumUs = 0;
    _rasterDurationSumUs = 0;
    _totalSpanSumUs = 0;
    _maxBuildDurationUs = 0;
    _maxRasterDurationUs = 0;
    _maxTotalSpanUs = 0;
  }

  String? _normalizeOptionalId(String? value) {
    final normalized = value?.trim();
    if (normalized == null || normalized.isEmpty) return null;
    return normalized;
  }
}

final class _RecentEditorEvent {
  const _RecentEditorEvent({
    required this.eventName,
    required this.sequence,
    required this.monotonicMs,
    required this.flutterFrameNumber,
    required this.lessonId,
    required this.courseId,
    required this.editorSessionId,
    required this.causalChainId,
  });

  final String eventName;
  final int sequence;
  final double monotonicMs;
  final int? flutterFrameNumber;
  final String? lessonId;
  final String? courseId;
  final String? editorSessionId;
  final String? causalChainId;

  bool get isFrameTimingEvent => eventName.startsWith('lesson_editor.frame_');

  bool get isCausalChainEvent =>
      eventName == 'lesson_editor.causal_chain.completed';

  String get safeEventId => eventName.replaceAll('.', ':');

  int get correlationWindowMs =>
      _usesLifecycleCorrelationWindow(eventName) ? 5000 : 1000;

  static _RecentEditorEvent? fromPayload(Map<String, Object?> payload) {
    final eventName = payload['event_name']?.toString();
    final sequence = payload['sequence'];
    final monotonicMs = payload['monotonic_ms'];
    if (eventName == null || sequence is! int || monotonicMs is! num) {
      return null;
    }
    final data = payload['data'] is Map
        ? Map<String, Object?>.from(payload['data']! as Map)
        : const <String, Object?>{};
    return _RecentEditorEvent(
      eventName: eventName,
      sequence: sequence,
      monotonicMs: monotonicMs.toDouble(),
      flutterFrameNumber:
          _readInt(data['flutter_frame_number']) ??
          _readInt(data['flutterFrameNumber']) ??
          ui.PlatformDispatcher.instance.frameData.frameNumber,
      lessonId: _firstNonEmpty(<Object?>[
        data['lesson_id'],
        data['lessonId'],
        data['sessionLessonId'],
        data['widgetLessonId'],
        data['selectedLessonId'],
        data['targetId'],
        payload['lesson_id'],
      ]),
      courseId: _firstNonEmpty(<Object?>[
        data['course_id'],
        data['courseId'],
        data['selectedCourseId'],
        payload['course_id'],
      ]),
      editorSessionId: _firstNonEmpty(<Object?>[
        data['sessionId'],
        data['editor_session_id'],
        payload['editor_session_id'],
      ]),
      causalChainId: _firstNonEmpty(<Object?>[
        data['chain_id'],
        payload['chain_id'],
      ]),
    );
  }

  static bool _usesLifecycleCorrelationWindow(String eventName) {
    return eventName.contains('boot') ||
        eventName.contains('finish_lesson_document_boot') ||
        eventName.contains('media') ||
        eventName.contains('upload_queue') ||
        eventName.contains('save') ||
        eventName.contains('network') ||
        eventName.contains('acknowledge') ||
        eventName.contains('dispose') ||
        eventName.contains('build');
  }

  static int? _readInt(Object? value) {
    if (value is int) return value;
    if (value is num) return value.round();
    return int.tryParse(value?.toString() ?? '');
  }

  static String? _firstNonEmpty(Iterable<Object?> values) {
    for (final value in values) {
      final normalized = value?.toString().trim();
      if (normalized != null && normalized.isNotEmpty) return normalized;
    }
    return null;
  }
}

final class _FrameCorrelation {
  const _FrameCorrelation({
    required this.precedingEditorEventId,
    required this.precedingEditorEventSequence,
    required this.precedingCausalChainId,
    required this.elapsedFromPrecedingEventMs,
    required this.precedingEventCount,
    required this.correlationConfidence,
  });

  const _FrameCorrelation.background()
    : precedingEditorEventId = 'background_editor_session_frame',
      precedingEditorEventSequence = null,
      precedingCausalChainId = null,
      elapsedFromPrecedingEventMs = null,
      precedingEventCount = 0,
      correlationConfidence = 'Low';

  final String? precedingEditorEventId;
  final int? precedingEditorEventSequence;
  final String? precedingCausalChainId;
  final int? elapsedFromPrecedingEventMs;
  final int precedingEventCount;
  final String correlationConfidence;
}
