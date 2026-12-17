import 'dart:collection';
import 'dart:math' as math;

import 'package:flutter/foundation.dart';

import 'aveli_observability.dart';

const String lessonEditorRuntimeTimelineSummaryEvent =
    'lesson_editor.runtime_timeline.session_summary';

final class LessonEditorRuntimeTimelineCategory {
  const LessonEditorRuntimeTimelineCategory._();

  static const lifecycle = 'lifecycle';
  static const userInteraction = 'user_interaction';
  static const documentState = 'document_state';
  static const controllerFocus = 'controller_focus';
  static const provider = 'provider';
  static const network = 'network';
  static const persistence = 'persistence';
  static const media = 'media';
  static const upload = 'upload';
  static const rebuild = 'rebuild';
  static const frameTiming = 'frame_timing';
  static const navigation = 'navigation';
  static const causalSummary = 'causal_summary';
  static const unknown = 'unknown';
}

final class LessonEditorRuntimeTimelineRole {
  const LessonEditorRuntimeTimelineRole._();

  static const observed = 'observed';
  static const correlated = 'correlated';
  static const derivedSpan = 'derived_span';
  static const causalSummary = 'causal_summary';
  static const background = 'background';
  static const ambiguous = 'ambiguous';
  static const incomplete = 'incomplete';
  static const unavailable = 'unavailable';
}

final class LessonEditorRuntimeTimelineConfidence {
  const LessonEditorRuntimeTimelineConfidence._();

  static const deterministic = 'deterministic';
  static const high = 'high_confidence';
  static const medium = 'medium_confidence';
  static const low = 'low_confidence';
  static const ambiguous = 'ambiguous';
  static const incomplete = 'incomplete';
  static const background = 'background';
  static const unavailable = 'unavailable';
}

@immutable
final class LessonEditorRuntimeTimelineEntry {
  const LessonEditorRuntimeTimelineEntry({
    required this.timelineSessionId,
    required this.timelineSequence,
    required this.sourceEventName,
    required this.sourceEventSequence,
    required this.sourceMonotonicMs,
    required this.sourceWallTimeUtc,
    required this.editorSessionId,
    required this.frameTimingSessionId,
    required this.courseId,
    required this.lessonId,
    required this.exerciseId,
    required this.requestId,
    required this.correlationId,
    required this.backendRequestId,
    required this.causalChainId,
    required this.flutterFrameNumber,
    required this.normalizedCategory,
    required this.normalizedPhase,
    required this.timelineRole,
    required this.correlationConfidence,
    required this.orderingAmbiguity,
    required this.safeSummaryFields,
  });

  final String timelineSessionId;
  final int timelineSequence;
  final String sourceEventName;
  final int sourceEventSequence;
  final double sourceMonotonicMs;
  final String sourceWallTimeUtc;
  final String? editorSessionId;
  final String? frameTimingSessionId;
  final String? courseId;
  final String? lessonId;
  final String? exerciseId;
  final String? requestId;
  final String? correlationId;
  final String? backendRequestId;
  final String? causalChainId;
  final int? flutterFrameNumber;
  final String normalizedCategory;
  final String normalizedPhase;
  final String timelineRole;
  final String correlationConfidence;
  final bool orderingAmbiguity;
  final Map<String, Object?> safeSummaryFields;

  Map<String, Object?> toJson() {
    return <String, Object?>{
      'timeline_session_id': timelineSessionId,
      'timeline_sequence': timelineSequence,
      'source_event_name': sourceEventName,
      'source_event_sequence': sourceEventSequence,
      'source_monotonic_ms': sourceMonotonicMs,
      'source_wall_time_utc': sourceWallTimeUtc,
      if (editorSessionId != null) 'editor_session_id': editorSessionId,
      if (frameTimingSessionId != null)
        'frame_timing_session_id': frameTimingSessionId,
      if (courseId != null) 'course_id': courseId,
      if (lessonId != null) 'lesson_id': lessonId,
      if (exerciseId != null) 'exercise_id': exerciseId,
      if (requestId != null) 'request_id': requestId,
      if (correlationId != null) 'correlation_id': correlationId,
      if (backendRequestId != null) 'backend_request_id': backendRequestId,
      if (causalChainId != null) 'causal_chain_id': causalChainId,
      if (flutterFrameNumber != null)
        'flutter_frame_number': flutterFrameNumber,
      'normalized_category': normalizedCategory,
      'normalized_phase': normalizedPhase,
      'timeline_role': timelineRole,
      'correlation_confidence': correlationConfidence,
      'ordering_ambiguity': orderingAmbiguity,
      'safe_summary_fields': safeSummaryFields,
    };
  }
}

@immutable
final class LessonEditorRuntimeTimelineSpan {
  const LessonEditorRuntimeTimelineSpan({
    required this.category,
    required this.status,
    required this.confidence,
    required this.startSequence,
    required this.endSequence,
    required this.durationMs,
  });

  final String category;
  final String status;
  final String confidence;
  final int startSequence;
  final int? endSequence;
  final int? durationMs;

  Map<String, Object?> toJson() {
    return <String, Object?>{
      'category': category,
      'status': status,
      'confidence': confidence,
      'start_sequence': startSequence,
      if (endSequence != null) 'end_sequence': endSequence,
      if (durationMs != null) 'duration_ms': durationMs,
    };
  }
}

final class LessonEditorRuntimeTimelineCollector {
  LessonEditorRuntimeTimelineCollector({
    int maxRetainedEntries = 500,
    int maxDiagnosticEntries = 80,
    bool emitDetailedDiagnostic = !kReleaseMode,
  }) : _maxRetainedEntries = maxRetainedEntries,
       _maxDiagnosticEntries = maxDiagnosticEntries,
       _emitDetailedDiagnostic = emitDetailedDiagnostic;

  static final Set<LessonEditorRuntimeTimelineCollector> _activeCollectors =
      <LessonEditorRuntimeTimelineCollector>{};

  static void observePayload(Map<String, Object?> payload) {
    if (_activeCollectors.isEmpty) return;
    if (_isRuntimeTimelineEvent(payload['event_name']?.toString())) return;
    for (final collector in List<LessonEditorRuntimeTimelineCollector>.of(
      _activeCollectors,
    )) {
      collector._observePayload(payload);
    }
  }

  @visibleForTesting
  static int get activeCollectorCount => _activeCollectors.length;

  @visibleForTesting
  static void resetForTesting() {
    for (final collector in List<LessonEditorRuntimeTimelineCollector>.of(
      _activeCollectors,
    )) {
      collector.stop(reason: 'test_reset');
    }
    _activeCollectors.clear();
  }

  final int _maxRetainedEntries;
  final int _maxDiagnosticEntries;
  final bool _emitDetailedDiagnostic;
  final Queue<LessonEditorRuntimeTimelineEntry> _entries =
      Queue<LessonEditorRuntimeTimelineEntry>();
  final Map<String, _OpenTimelineSpan> _openSpans =
      <String, _OpenTimelineSpan>{};
  final List<LessonEditorRuntimeTimelineSpan> _completedSpans =
      <LessonEditorRuntimeTimelineSpan>[];
  final Map<String, int> _categoryCounts = <String, int>{};
  final Map<String, int> _unavailableCoverage = <String, int>{};

  String? _timelineSessionId;
  String? _editorSessionId;
  String? _lessonId;
  String? _exerciseId;
  String? _courseId;
  double? _sessionStartMs;
  int _timelineSequence = 0;
  int _entriesObserved = 0;
  int _entriesDropped = 0;
  int _ambiguousEntries = 0;
  int _interactionCount = 0;
  int _networkOperationCount = 0;
  int _saveOperationCount = 0;
  int _framesObserved = 0;
  int _overBudgetFrames = 0;
  int _severeJankFrames = 0;
  int? _timeToFirstEditorBuildMs;
  int? _timeToFirstUsableFrameMs;
  int? _longestActionToFrameMs;
  bool _attached = false;

  bool get isAttached => _attached;
  String? get activeTimelineSessionId => _timelineSessionId;

  @visibleForTesting
  List<LessonEditorRuntimeTimelineEntry> get entries =>
      List<LessonEditorRuntimeTimelineEntry>.unmodifiable(_entries);

  @visibleForTesting
  List<LessonEditorRuntimeTimelineSpan> get completedSpans =>
      List<LessonEditorRuntimeTimelineSpan>.unmodifiable(_completedSpans);

  void start({
    required String timelineSessionId,
    String? editorSessionId,
    String? lessonId,
    String? exerciseId,
    String? courseId,
  }) {
    final normalizedTimelineSessionId = _normalizeString(timelineSessionId);
    if (normalizedTimelineSessionId == null) {
      stop(reason: 'empty_timeline_session_id');
      return;
    }
    if (_attached && _timelineSessionId == normalizedTimelineSessionId) {
      _editorSessionId = _normalizeString(editorSessionId) ?? _editorSessionId;
      _lessonId = _normalizeString(lessonId) ?? _lessonId;
      _exerciseId = _normalizeString(exerciseId) ?? _exerciseId;
      _courseId = _normalizeString(courseId) ?? _courseId;
      return;
    }
    if (_attached) {
      stop(reason: 'timeline_session_changed');
    }

    _resetSessionState();
    _timelineSessionId = normalizedTimelineSessionId;
    _editorSessionId = _normalizeString(editorSessionId);
    _lessonId = _normalizeString(lessonId);
    _exerciseId = _normalizeString(exerciseId);
    _courseId = _normalizeString(courseId);
    _sessionStartMs = AveliObservability.currentMonotonicMs;
    _attached = true;
    _activeCollectors.add(this);
  }

  void stop({String reason = 'stopped'}) {
    if (!_attached) return;
    _closeOpenSpansAsIncomplete();
    _emitSessionSummary(reason: reason);
    _activeCollectors.remove(this);
    _releaseSessionState();
  }

  @visibleForTesting
  String renderDiagnosticTimeline() {
    return _diagnosticTimelineLines().join('\n');
  }

  void _observePayload(Map<String, Object?> payload) {
    if (!_attached) return;
    final entry = _entryFromPayload(payload);
    if (entry == null || !_matchesActiveTimeline(entry)) return;
    _recordEntry(entry);
  }

  LessonEditorRuntimeTimelineEntry? _entryFromPayload(
    Map<String, Object?> payload,
  ) {
    final timelineSessionId = _timelineSessionId;
    final sourceEventName = payload['event_name']?.toString();
    final sourceEventSequence = _readInt(payload['sequence']);
    final sourceMonotonicMs = _readDouble(payload['monotonic_ms']);
    if (timelineSessionId == null ||
        sourceEventName == null ||
        sourceEventSequence == null ||
        sourceMonotonicMs == null) {
      return null;
    }
    final data = _dataFromPayload(payload);
    final timelineSequence = _timelineSequence + 1;
    final normalizedCategory = _normalizedCategory(
      eventName: sourceEventName,
      phase: payload['phase']?.toString(),
      data: data,
    );
    final role = _timelineRole(
      eventName: sourceEventName,
      category: normalizedCategory,
      data: data,
    );
    final confidence = _correlationConfidence(role: role, data: data);
    final frameTimingSessionId = _firstNonEmpty(<Object?>[
      data['frame_timing_session_id'],
      data['editor_session_key'],
    ]);
    return LessonEditorRuntimeTimelineEntry(
      timelineSessionId: timelineSessionId,
      timelineSequence: timelineSequence,
      sourceEventName: sourceEventName,
      sourceEventSequence: sourceEventSequence,
      sourceMonotonicMs: sourceMonotonicMs,
      sourceWallTimeUtc: payload['wall_time_utc']?.toString() ?? '',
      editorSessionId: _firstNonEmpty(<Object?>[
        data['sessionId'],
        data['snapshotSessionId'],
        data['editor_session_id'],
        payload['editor_session_id'],
      ]),
      frameTimingSessionId: frameTimingSessionId,
      courseId: _firstNonEmpty(<Object?>[
        data['course_id'],
        data['courseId'],
        data['selectedCourseId'],
        payload['course_id'],
      ]),
      lessonId: _firstNonEmpty(<Object?>[
        data['lesson_id'],
        data['lessonId'],
        data['selectedLessonId'],
        data['sessionLessonId'],
        data['widgetLessonId'],
        data['hostLessonId'],
        data['snapshotLessonId'],
        data['targetId'],
        data['target_id'],
        payload['lesson_id'],
      ]),
      exerciseId: _firstNonEmpty(<Object?>[
        data['exercise_id'],
        data['exerciseId'],
        data['selectedExerciseId'],
        payload['exercise_id'],
      ]),
      requestId: _firstNonEmpty(<Object?>[
        payload['request_id'],
        data['request_id'],
        data['requestId'],
        data['lessonContentRequestId'],
      ]),
      correlationId: _firstNonEmpty(<Object?>[
        payload['correlation_id'],
        data['correlation_id'],
      ]),
      backendRequestId: _firstNonEmpty(<Object?>[data['backend_request_id']]),
      causalChainId: _firstNonEmpty(<Object?>[
        data['chain_id'],
        data['preceding_causal_chain_id'],
        payload['chain_id'],
      ]),
      flutterFrameNumber: _readInt(data['flutter_frame_number']),
      normalizedCategory: normalizedCategory,
      normalizedPhase: payload['phase']?.toString() ?? 'unknown',
      timelineRole: role,
      correlationConfidence: confidence,
      orderingAmbiguity: _hasOrderingAmbiguity(
        sourceMonotonicMs: sourceMonotonicMs,
      ),
      safeSummaryFields: _safeSummaryFields(
        eventName: sourceEventName,
        data: data,
      ),
    );
  }

  bool _matchesActiveTimeline(LessonEditorRuntimeTimelineEntry entry) {
    if (entry.sourceEventName.startsWith('lesson_editor.runtime_timeline.')) {
      return false;
    }
    if (entry.frameTimingSessionId != null) {
      return entry.frameTimingSessionId == _timelineSessionId;
    }
    if (_courseId != null && entry.courseId != null) {
      if (_courseId != entry.courseId) return false;
    }
    final targetId = _exerciseId ?? _lessonId;
    if (targetId != null) {
      if (entry.exerciseId != null) return entry.exerciseId == targetId;
      if (entry.lessonId != null) return entry.lessonId == targetId;
    }
    if (_editorSessionId != null && entry.editorSessionId != null) {
      return entry.editorSessionId == _editorSessionId;
    }
    if (entry.normalizedCategory ==
        LessonEditorRuntimeTimelineCategory.provider) {
      return true;
    }
    return entry.courseId == _courseId ||
        entry.lessonId == _lessonId ||
        entry.exerciseId == _exerciseId;
  }

  void _recordEntry(LessonEditorRuntimeTimelineEntry entry) {
    _timelineSequence = entry.timelineSequence;
    _entriesObserved += 1;
    if (entry.orderingAmbiguity ||
        entry.timelineRole == LessonEditorRuntimeTimelineRole.ambiguous) {
      _ambiguousEntries += 1;
    }
    _categoryCounts.update(
      entry.normalizedCategory,
      (count) => count + 1,
      ifAbsent: () => 1,
    );
    _recordCategoryMetrics(entry);
    _updateSpans(entry);
    _entries.add(entry);
    while (_entries.length > _maxRetainedEntries) {
      _entries.removeFirst();
      _entriesDropped += 1;
    }
  }

  void _recordCategoryMetrics(LessonEditorRuntimeTimelineEntry entry) {
    if (entry.normalizedCategory ==
        LessonEditorRuntimeTimelineCategory.userInteraction) {
      _interactionCount += 1;
    }
    if (entry.normalizedCategory ==
            LessonEditorRuntimeTimelineCategory.rebuild &&
        _timeToFirstEditorBuildMs == null) {
      _timeToFirstEditorBuildMs = _elapsedFromSessionStart(entry);
    }
    if (entry.normalizedCategory ==
        LessonEditorRuntimeTimelineCategory.frameTiming) {
      _framesObserved += 1;
      final jankClass = entry.safeSummaryFields['jank_classification']
          ?.toString();
      if (jankClass == 'over_budget') _overBudgetFrames += 1;
      if (jankClass == 'severe_jank') _severeJankFrames += 1;
      if (_timeToFirstUsableFrameMs == null &&
          jankClass != 'timing_unavailable') {
        _timeToFirstUsableFrameMs = _elapsedFromSessionStart(entry);
      }
      final actionToFrame = _readInt(
        entry.safeSummaryFields['elapsed_from_preceding_event_ms'],
      );
      if (actionToFrame != null) {
        _longestActionToFrameMs = math.max(
          _longestActionToFrameMs ?? 0,
          actionToFrame,
        );
      }
    }
    if (entry.normalizedCategory ==
        LessonEditorRuntimeTimelineCategory.upload) {
      _unavailableCoverage.update(
        'per_upload_lifecycle',
        (count) => count + 1,
        ifAbsent: () => 1,
      );
    }
  }

  void _updateSpans(LessonEditorRuntimeTimelineEntry entry) {
    _updateNetworkSpan(entry);
    _updateMediaSpan(entry);
    _updateSaveSpan(entry);
    _updateSerializationSpan(entry);
    _updatePatchSpan(entry);
    _updateAcknowledgementSpan(entry);
    _updateBootSpan(entry);
  }

  void _updateNetworkSpan(LessonEditorRuntimeTimelineEntry entry) {
    if (entry.normalizedCategory !=
        LessonEditorRuntimeTimelineCategory.network) {
      return;
    }
    final base = _networkBase(entry.sourceEventName);
    if (base == null) return;
    final key =
        'network:${entry.correlationId ?? '$base:${entry.sourceEventSequence}'}';
    if (entry.sourceEventName.endsWith('.started')) {
      _startSpan(
        key: key,
        category: 'network:$base',
        entry: entry,
        confidence: entry.correlationId == null
            ? LessonEditorRuntimeTimelineConfidence.low
            : LessonEditorRuntimeTimelineConfidence.deterministic,
      );
      return;
    }
    if (entry.sourceEventName.endsWith('.completed')) {
      _completeSpan(key: key, entry: entry, status: 'completed');
      _networkOperationCount += 1;
      return;
    }
    if (entry.sourceEventName.endsWith('.failed')) {
      _completeSpan(key: key, entry: entry, status: 'failed');
      _networkOperationCount += 1;
    }
  }

  void _updateMediaSpan(LessonEditorRuntimeTimelineEntry entry) {
    if (entry.sourceEventName ==
        'course_editor.lesson_media_poll_tick_observed') {
      _startSpan(
        key: 'media_refresh:${entry.requestId ?? entry.sourceEventSequence}',
        category: 'media_refresh',
        entry: entry,
        confidence: entry.requestId == null
            ? LessonEditorRuntimeTimelineConfidence.low
            : LessonEditorRuntimeTimelineConfidence.deterministic,
      );
      return;
    }
    if (entry.sourceEventName ==
        'course_editor.lesson_media_refresh.completed') {
      _completeSpan(
        key: 'media_refresh:${entry.requestId ?? entry.sourceEventSequence}',
        entry: entry,
        status: 'completed',
      );
      return;
    }
    if (entry.sourceEventName == 'course_editor.lesson_media_refresh.failed') {
      _completeSpan(
        key: 'media_refresh:${entry.requestId ?? entry.sourceEventSequence}',
        entry: entry,
        status: 'failed',
      );
    }
  }

  void _updateSaveSpan(LessonEditorRuntimeTimelineEntry entry) {
    if (entry.sourceEventName == 'course_editor.save.requested') {
      _startSpan(
        key: 'save',
        category: 'save',
        entry: entry,
        confidence: LessonEditorRuntimeTimelineConfidence.deterministic,
      );
      _saveOperationCount += 1;
      return;
    }
    if (entry.sourceEventName == 'course_editor.save.acknowledge_completed') {
      _completeSpan(key: 'save', entry: entry, status: 'completed');
      return;
    }
    if (entry.sourceEventName == 'course_editor.save.failed') {
      _completeSpan(key: 'save', entry: entry, status: 'failed');
      return;
    }
    if (entry.sourceEventName == 'course_editor.save.skipped') {
      _completeSpan(key: 'save', entry: entry, status: 'skipped');
    }
  }

  void _updateSerializationSpan(LessonEditorRuntimeTimelineEntry entry) {
    if (entry.sourceEventName == 'course_editor.save.serialization_started') {
      _startSpan(
        key: 'serialization',
        category: 'serialization',
        entry: entry,
        confidence: LessonEditorRuntimeTimelineConfidence.deterministic,
      );
      return;
    }
    if (entry.sourceEventName == 'course_editor.save.serialization_completed') {
      _completeSpan(key: 'serialization', entry: entry, status: 'completed');
    }
  }

  void _updatePatchSpan(LessonEditorRuntimeTimelineEntry entry) {
    if (entry.sourceEventName.endsWith('.content_patch_started')) {
      _startSpan(
        key: 'content_patch:${entry.safeSummaryFields['endpoint_category']}',
        category: 'content_patch',
        entry: entry,
        confidence: LessonEditorRuntimeTimelineConfidence.deterministic,
      );
      return;
    }
    if (entry.sourceEventName.endsWith('.content_patch_completed')) {
      _completeSpan(
        key: 'content_patch:${entry.safeSummaryFields['endpoint_category']}',
        entry: entry,
        status: 'completed',
      );
      return;
    }
    if (entry.sourceEventName.endsWith('.content_patch_skipped')) {
      _completeSpan(
        key: 'content_patch:${entry.safeSummaryFields['endpoint_category']}',
        entry: entry,
        status: 'skipped',
      );
      return;
    }
    if (entry.sourceEventName.endsWith('.structure_patch_started')) {
      _startSpan(
        key: 'structure_patch:${entry.safeSummaryFields['endpoint_category']}',
        category: 'structure_patch',
        entry: entry,
        confidence: LessonEditorRuntimeTimelineConfidence.deterministic,
      );
      return;
    }
    if (entry.sourceEventName.endsWith('.structure_patch_completed')) {
      _completeSpan(
        key: 'structure_patch:${entry.safeSummaryFields['endpoint_category']}',
        entry: entry,
        status: 'completed',
      );
    }
  }

  void _updateAcknowledgementSpan(LessonEditorRuntimeTimelineEntry entry) {
    if (entry.sourceEventName == 'course_editor.save.acknowledge_started') {
      _startSpan(
        key: 'acknowledgement',
        category: 'acknowledgement',
        entry: entry,
        confidence: LessonEditorRuntimeTimelineConfidence.deterministic,
      );
      return;
    }
    if (entry.sourceEventName == 'course_editor.save.acknowledge_completed') {
      _completeSpan(key: 'acknowledgement', entry: entry, status: 'completed');
    }
  }

  void _updateBootSpan(LessonEditorRuntimeTimelineEntry entry) {
    if (entry.sourceEventName.endsWith('.request_started') &&
        entry.sourceEventName.contains('boot_selected')) {
      _startSpan(
        key: 'editor_boot:${entry.requestId ?? entry.sourceEventSequence}',
        category: 'editor_boot',
        entry: entry,
        confidence: entry.requestId == null
            ? LessonEditorRuntimeTimelineConfidence.low
            : LessonEditorRuntimeTimelineConfidence.deterministic,
      );
      return;
    }
    if (entry.sourceEventName ==
        'course_editor.finish_lesson_document_boot.applied') {
      _completeSpan(
        key: 'editor_boot:${entry.requestId ?? entry.sourceEventSequence}',
        entry: entry,
        status: 'completed',
      );
      return;
    }
    if (entry.sourceEventName.contains('boot_selected') &&
        entry.sourceEventName.endsWith('.read_failed')) {
      _completeSpan(
        key: 'editor_boot:${entry.requestId ?? entry.sourceEventSequence}',
        entry: entry,
        status: 'failed',
      );
    }
  }

  void _startSpan({
    required String key,
    required String category,
    required LessonEditorRuntimeTimelineEntry entry,
    required String confidence,
  }) {
    if (_openSpans.containsKey(key)) {
      _ambiguousEntries += 1;
      return;
    }
    _openSpans[key] = _OpenTimelineSpan(
      category: category,
      confidence: confidence,
      startEntry: entry,
    );
  }

  void _completeSpan({
    required String key,
    required LessonEditorRuntimeTimelineEntry entry,
    required String status,
  }) {
    final span = _openSpans.remove(key);
    if (span == null) {
      _ambiguousEntries += 1;
      return;
    }
    _completedSpans.add(
      LessonEditorRuntimeTimelineSpan(
        category: span.category,
        status: status,
        confidence: span.confidence,
        startSequence: span.startEntry.sourceEventSequence,
        endSequence: entry.sourceEventSequence,
        durationMs: _durationMs(span.startEntry, entry),
      ),
    );
  }

  void _closeOpenSpansAsIncomplete() {
    final open = List<_OpenTimelineSpan>.from(_openSpans.values);
    _openSpans.clear();
    for (final span in open) {
      _completedSpans.add(
        LessonEditorRuntimeTimelineSpan(
          category: span.category,
          status: 'incomplete',
          confidence: LessonEditorRuntimeTimelineConfidence.incomplete,
          startSequence: span.startEntry.sourceEventSequence,
          endSequence: null,
          durationMs: null,
        ),
      );
    }
  }

  void _emitSessionSummary({required String reason}) {
    final timelineSessionId = _timelineSessionId;
    if (timelineSessionId == null) return;
    final startMs = _sessionStartMs;
    final nowMs = AveliObservability.currentMonotonicMs;
    final longestSpan = _longestSpan();
    final longestNetworkSpan = _longestNetworkSpan();
    final summaryData = <String, Object?>{
      'timeline_session_id': timelineSessionId,
      if (_editorSessionId != null) 'editor_session_id': _editorSessionId,
      if (_lessonId != null) 'lesson_id': _lessonId,
      if (_exerciseId != null) 'exercise_id': _exerciseId,
      if (_courseId != null) 'course_id': _courseId,
      'reason': reason,
      'session_duration_ms': startMs == null
          ? null
          : (nowMs - startMs).clamp(0.0, double.infinity).round(),
      'timeline_entries_observed': _entriesObserved,
      'timeline_entries_retained': _entries.length,
      'timeline_entries_dropped': _entriesDropped,
      'coverage_completeness': _coverageCompleteness(),
      'incomplete_operations': _spanCountByStatus('incomplete'),
      'boot_duration_ms': _durationForCategory('editor_boot'),
      'time_to_first_editor_build_ms': _timeToFirstEditorBuildMs,
      'time_to_first_usable_frame_ms': _timeToFirstUsableFrameMs,
      'interaction_count': _interactionCount,
      'network_operation_count': _networkOperationCount,
      'save_operation_count': _saveOperationCount,
      'frames_observed': _framesObserved,
      'over_budget_frames': _overBudgetFrames,
      'severe_jank_frames': _severeJankFrames,
      'longest_operation_category': longestSpan?.category,
      'longest_operation_duration_ms': longestSpan?.durationMs,
      'longest_network_wait_ms': longestNetworkSpan?.durationMs,
      'longest_action_to_frame_ms': _longestActionToFrameMs,
      'ambiguous_entries': _ambiguousEntries,
      'unavailable_coverage': Map<String, int>.unmodifiable(
        _unavailableCoverage,
      ),
      'content_safety_passed': true,
      'category_counts': Map<String, int>.unmodifiable(_categoryCounts),
      if (_emitDetailedDiagnostic)
        'diagnostic_timeline': _diagnosticTimelineLines(),
    };
    AveliObservability.emit(
      eventName: lessonEditorRuntimeTimelineSummaryEvent,
      category: ObservabilityCategory.editor,
      phase: 'runtime_timeline_summary',
      owner: 'lesson_editor_runtime_timeline',
      severity: ObservabilitySeverity.debug,
      consolePrefix: '[AveliEditorTrace]',
      data: summaryData,
    );
  }

  List<String> _diagnosticTimelineLines() {
    final startMs = _sessionStartMs;
    if (startMs == null) return const <String>[];
    return _entries
        .take(_maxDiagnosticEntries)
        .map((entry) {
          final elapsed = (entry.sourceMonotonicMs - startMs)
              .clamp(0.0, double.infinity)
              .round();
          final summary = _entrySummary(entry);
          return '+$elapsed ms ${summary.trim()}';
        })
        .toList(growable: false);
  }

  String _entrySummary(LessonEditorRuntimeTimelineEntry entry) {
    if (entry.normalizedCategory ==
        LessonEditorRuntimeTimelineCategory.frameTiming) {
      final classification = entry.safeSummaryFields['jank_classification'];
      return 'frame observed: ${classification ?? entry.sourceEventName}';
    }
    if (entry.normalizedCategory ==
        LessonEditorRuntimeTimelineCategory.network) {
      final endpoint = entry.safeSummaryFields['endpoint_category'];
      if (entry.sourceEventName.endsWith('.started')) {
        return '${endpoint ?? 'network'} started';
      }
      if (entry.sourceEventName.endsWith('.completed')) {
        return '${endpoint ?? 'network'} completed';
      }
      if (entry.sourceEventName.endsWith('.failed')) {
        return '${endpoint ?? 'network'} failed';
      }
    }
    if (entry.normalizedCategory ==
        LessonEditorRuntimeTimelineCategory.userInteraction) {
      return entry.sourceEventName.replaceAll('.', ' ');
    }
    return entry.sourceEventName;
  }

  String _coverageCompleteness() {
    if (_entriesDropped > 0) return 'partial_overflow';
    if (_unavailableCoverage.isNotEmpty) return 'partial_unavailable';
    if (_spanCountByStatus('incomplete') > 0) return 'partial_incomplete';
    if (_ambiguousEntries > 0) return 'partial_ambiguous';
    return 'complete';
  }

  int? _durationForCategory(String category) {
    final matching = _completedSpans
        .where((span) => span.category == category && span.durationMs != null)
        .toList(growable: false);
    if (matching.isEmpty) return null;
    return matching.last.durationMs;
  }

  int _spanCountByStatus(String status) {
    return _completedSpans.where((span) => span.status == status).length;
  }

  LessonEditorRuntimeTimelineSpan? _longestSpan() {
    LessonEditorRuntimeTimelineSpan? longest;
    for (final span in _completedSpans) {
      final duration = span.durationMs;
      if (duration == null) continue;
      final longestDuration = longest?.durationMs;
      if (longestDuration == null || duration > longestDuration) {
        longest = span;
      }
    }
    return longest;
  }

  LessonEditorRuntimeTimelineSpan? _longestNetworkSpan() {
    LessonEditorRuntimeTimelineSpan? longest;
    for (final span in _completedSpans) {
      if (!span.category.startsWith('network:')) continue;
      final duration = span.durationMs;
      if (duration == null) continue;
      final longestDuration = longest?.durationMs;
      if (longestDuration == null || duration > longestDuration) {
        longest = span;
      }
    }
    return longest;
  }

  int _elapsedFromSessionStart(LessonEditorRuntimeTimelineEntry entry) {
    final startMs = _sessionStartMs;
    if (startMs == null) return 0;
    return (entry.sourceMonotonicMs - startMs)
        .clamp(0.0, double.infinity)
        .round();
  }

  int _durationMs(
    LessonEditorRuntimeTimelineEntry start,
    LessonEditorRuntimeTimelineEntry end,
  ) {
    return (end.sourceMonotonicMs - start.sourceMonotonicMs)
        .clamp(0.0, double.infinity)
        .round();
  }

  bool _hasOrderingAmbiguity({required double sourceMonotonicMs}) {
    final previous = _entries.isEmpty ? null : _entries.last;
    if (previous == null) return false;
    return previous.sourceMonotonicMs == sourceMonotonicMs;
  }

  void _resetSessionState() {
    _entries.clear();
    _openSpans.clear();
    _completedSpans.clear();
    _categoryCounts.clear();
    _unavailableCoverage.clear();
    _sessionStartMs = null;
    _timelineSequence = 0;
    _entriesObserved = 0;
    _entriesDropped = 0;
    _ambiguousEntries = 0;
    _interactionCount = 0;
    _networkOperationCount = 0;
    _saveOperationCount = 0;
    _framesObserved = 0;
    _overBudgetFrames = 0;
    _severeJankFrames = 0;
    _timeToFirstEditorBuildMs = null;
    _timeToFirstUsableFrameMs = null;
    _longestActionToFrameMs = null;
  }

  void _releaseSessionState() {
    _attached = false;
    _timelineSessionId = null;
    _editorSessionId = null;
    _lessonId = null;
    _exerciseId = null;
    _courseId = null;
    _resetSessionState();
  }

  static Map<String, Object?> _dataFromPayload(Map<String, Object?> payload) {
    final data = payload['data'];
    if (data is Map) return Map<String, Object?>.from(data);
    return const <String, Object?>{};
  }

  static String _normalizedCategory({
    required String eventName,
    required String? phase,
    required Map<String, Object?> data,
  }) {
    if (eventName == 'lesson_editor.causal_chain.completed') {
      return LessonEditorRuntimeTimelineCategory.causalSummary;
    }
    if (eventName.startsWith('lesson_editor.frame_timing.')) {
      return LessonEditorRuntimeTimelineCategory.frameTiming;
    }
    if (eventName.startsWith('lesson_editor.network.')) {
      return LessonEditorRuntimeTimelineCategory.network;
    }
    if (eventName.contains('provider.')) {
      return LessonEditorRuntimeTimelineCategory.provider;
    }
    if (eventName.contains('upload_queue')) {
      return LessonEditorRuntimeTimelineCategory.upload;
    }
    if (eventName.contains('media') || eventName.contains('poll')) {
      return LessonEditorRuntimeTimelineCategory.media;
    }
    if (eventName.contains('save') ||
        eventName.contains('serialization') ||
        eventName.contains('patch') ||
        eventName.contains('acknowledge')) {
      return LessonEditorRuntimeTimelineCategory.persistence;
    }
    if (eventName.contains('replace_target_text') ||
        eventName.contains('formatting_action') ||
        eventName.contains('lesson_title_change') ||
        eventName.contains('media_insert_requested')) {
      return LessonEditorRuntimeTimelineCategory.userInteraction;
    }
    if (eventName.contains('apply_document') ||
        eventName.contains('revision') ||
        data.containsKey('dirty') ||
        data.containsKey('saveReconciliationRequired')) {
      return LessonEditorRuntimeTimelineCategory.documentState;
    }
    if (eventName.contains('controller') || eventName.contains('focus')) {
      return LessonEditorRuntimeTimelineCategory.controllerFocus;
    }
    if (eventName.contains('.build')) {
      return LessonEditorRuntimeTimelineCategory.rebuild;
    }
    if (eventName.contains('selected_') ||
        eventName.contains('dispose') ||
        eventName.contains('reload')) {
      return LessonEditorRuntimeTimelineCategory.navigation;
    }
    if (phase == 'init' ||
        phase == 'widget_update' ||
        phase == 'session_reset' ||
        eventName.contains('boot') ||
        eventName.contains('initState') ||
        eventName.contains('didUpdateWidget')) {
      return LessonEditorRuntimeTimelineCategory.lifecycle;
    }
    return LessonEditorRuntimeTimelineCategory.unknown;
  }

  static String _timelineRole({
    required String eventName,
    required String category,
    required Map<String, Object?> data,
  }) {
    if (category == LessonEditorRuntimeTimelineCategory.causalSummary) {
      return LessonEditorRuntimeTimelineRole.causalSummary;
    }
    if (category == LessonEditorRuntimeTimelineCategory.frameTiming) {
      final preceding = data['preceding_editor_event_sequence'];
      if (preceding == null) return LessonEditorRuntimeTimelineRole.background;
      return LessonEditorRuntimeTimelineRole.correlated;
    }
    if (category == LessonEditorRuntimeTimelineCategory.upload) {
      return LessonEditorRuntimeTimelineRole.unavailable;
    }
    return LessonEditorRuntimeTimelineRole.observed;
  }

  static String _correlationConfidence({
    required String role,
    required Map<String, Object?> data,
  }) {
    if (role == LessonEditorRuntimeTimelineRole.unavailable) {
      return LessonEditorRuntimeTimelineConfidence.unavailable;
    }
    if (role == LessonEditorRuntimeTimelineRole.background) {
      return LessonEditorRuntimeTimelineConfidence.background;
    }
    final source = data['correlation_confidence']?.toString().toLowerCase();
    return switch (source) {
      'high' => LessonEditorRuntimeTimelineConfidence.high,
      'medium' => LessonEditorRuntimeTimelineConfidence.medium,
      'low' => LessonEditorRuntimeTimelineConfidence.low,
      _ => LessonEditorRuntimeTimelineConfidence.deterministic,
    };
  }

  static Map<String, Object?> _safeSummaryFields({
    required String eventName,
    required Map<String, Object?> data,
  }) {
    final safe = <String, Object?>{
      'source_event_id': eventName.replaceAll('.', ':'),
    };
    for (final key in _safeSummaryKeys) {
      if (!data.containsKey(key)) continue;
      final value = data[key];
      if (_isSafeSummaryValue(value)) {
        safe[_toSnakeCase(key)] = value;
      }
    }
    return Map<String, Object?>.unmodifiable(safe);
  }

  static bool _isSafeSummaryValue(Object? value) {
    if (value == null || value is num || value is bool) return true;
    if (value is String) {
      if (_looksUnsafeString(value)) return false;
      return value.length <= 160;
    }
    if (value is Iterable) {
      return value.every(_isSafeSummaryValue);
    }
    return false;
  }

  static bool _looksUnsafeString(String value) {
    final lower = value.toLowerCase();
    if (lower.startsWith('http://') || lower.startsWith('https://')) {
      return true;
    }
    if (lower.startsWith('bearer ')) return true;
    if (lower.contains('token=') || lower.contains('signature=')) return true;
    return false;
  }

  static const Set<String> _safeSummaryKeys = <String>{
    'acknowledged',
    'acknowledgementStatus',
    'activeDraftSynchronized',
    'backend_document_applied',
    'baselineUpdated',
    'bootPhase',
    'buildCount',
    'build_duration_us',
    'content_changed',
    'controllerDirty',
    'controllerDirtyAfterAcknowledge',
    'correlation_confidence',
    'dirty',
    'dirtyAfterAcknowledge',
    'documentDirty',
    'documentReadyGateOpen',
    'elapsed_from_preceding_event_ms',
    'elapsed_ms',
    'enabled',
    'endpoint_category',
    'failure_class',
    'final_effect',
    'flutter_frame_number',
    'frame_sequence',
    'hasFocus',
    'hostBuildCount',
    'interveningEdits',
    'jank_classification',
    'lessonContentRequestId',
    'mediaCount',
    'nextDirty',
    'nextMediaCount',
    'nextRevision',
    'over_budget_us',
    'previousMediaCount',
    'previousRevision',
    'raster_duration_us',
    'reason',
    'reconciliationRequired',
    'requestId',
    'request_id',
    'root_cause',
    'saveReconciliationRequired',
    'selectedHasFocus',
    'selectionBaseOffset',
    'selectionEndOffset',
    'selectionExtentOffset',
    'selectionIsValid',
    'selectionStartOffset',
    'session_reset_as_consequence',
    'snapshotRevision',
    'status_class',
    'status_code',
    'target_type',
    'timeline_role',
    'timing_data_complete',
    'titleDirty',
    'total_span_us',
    'trigger',
    'wasDirty',
  };

  static String? _networkBase(String eventName) {
    const prefix = 'lesson_editor.network.';
    if (!eventName.startsWith(prefix)) return null;
    final withoutPrefix = eventName.substring(prefix.length);
    final parts = withoutPrefix.split('.');
    if (parts.length < 2) return null;
    return parts.first;
  }

  static bool _isRuntimeTimelineEvent(String? eventName) {
    return eventName?.startsWith('lesson_editor.runtime_timeline.') ?? false;
  }

  static String? _normalizeString(String? value) {
    final trimmed = value?.trim();
    if (trimmed == null || trimmed.isEmpty || trimmed == 'null') return null;
    return trimmed;
  }

  static String? _firstNonEmpty(Iterable<Object?> values) {
    for (final value in values) {
      final normalized = _normalizeString(value?.toString());
      if (normalized != null) return normalized;
    }
    return null;
  }

  static int? _readInt(Object? value) {
    if (value is int) return value;
    if (value is num) return value.round();
    return int.tryParse(value?.toString() ?? '');
  }

  static double? _readDouble(Object? value) {
    if (value is num) return value.toDouble();
    return double.tryParse(value?.toString() ?? '');
  }

  static String _toSnakeCase(String value) {
    return value
        .replaceAllMapped(
          RegExp(r'([a-z0-9])([A-Z])'),
          (match) => '${match.group(1)}_${match.group(2)}',
        )
        .replaceAll(RegExp(r'[^A-Za-z0-9]+'), '_')
        .toLowerCase()
        .replaceAll(RegExp(r'^_+|_+$'), '');
  }
}

final class _OpenTimelineSpan {
  const _OpenTimelineSpan({
    required this.category,
    required this.confidence,
    required this.startEntry,
  });

  final String category;
  final String confidence;
  final LessonEditorRuntimeTimelineEntry startEntry;
}
