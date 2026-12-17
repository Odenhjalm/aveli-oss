import 'dart:collection';

import 'aveli_observability.dart';
import 'lesson_editor_frame_timing_observer.dart';
import 'lesson_editor_runtime_timeline.dart';

final class LessonEditorCausalChainCorrelator {
  LessonEditorCausalChainCorrelator._();

  static const _chainEventName = 'lesson_editor.causal_chain.completed';
  static const _maxEvents = 80;
  static const _correlationWindowMs = 30000.0;
  static final Queue<_ObservedEditorEvent> _events =
      Queue<_ObservedEditorEvent>();
  static int? _lastSequence;
  static String? _lastStartupTraceId;

  static void observe(Map<String, Object?> payload) {
    final event = _ObservedEditorEvent.fromPayload(payload);
    if (event == null || event.eventName == _chainEventName) return;
    _resetIfTraceRestarted(event);
    _events.add(event);
    while (_events.length > _maxEvents) {
      _events.removeFirst();
    }

    final finalEffect = _finalEffectFor(event);
    if (finalEffect == null) return;
    _emitChain(finalEvent: event, finalEffect: finalEffect);
  }

  static void _resetIfTraceRestarted(_ObservedEditorEvent event) {
    if (_lastStartupTraceId != event.startupTraceId ||
        (_lastSequence != null && event.sequence <= _lastSequence!)) {
      _events.clear();
    }
    _lastStartupTraceId = event.startupTraceId;
    _lastSequence = event.sequence;
  }

  static void _emitChain({
    required _ObservedEditorEvent finalEvent,
    required String finalEffect,
  }) {
    final candidates = _events
        .where((event) => _canCorrelate(event, finalEvent))
        .toList(growable: false);
    final root = _selectRootEvent(candidates, finalEvent, finalEffect);
    final rootCause = root == null ? 'Unknown' : _rootCauseFor(root);
    final confidence = rootCause == 'Unknown' ? 'Low' : 'High';
    final chainEvents = _chainEventsBetween(root, finalEvent, candidates);
    final elapsedMs = root == null
        ? 0
        : (finalEvent.monotonicMs - root.monotonicMs).clamp(
            0.0,
            double.infinity,
          );
    final intermediateCauses = chainEvents
        .where((event) => event.sequence != root?.sequence)
        .where((event) => event.sequence != finalEvent.sequence)
        .map((event) => _intermediateCauseLabel(event))
        .toList(growable: false);

    final payload = AveliObservability.emit(
      eventName: _chainEventName,
      category: ObservabilityCategory.editor,
      phase: 'causal_correlation',
      owner: 'lesson_editor_causal_chain',
      severity: ObservabilitySeverity.debug,
      consolePrefix: '[AveliEditorTrace]',
      data: <String, Object?>{
        'chain_id':
            'chain_${root?.sequence ?? finalEvent.sequence}_${finalEvent.sequence}',
        'editor_session_id':
            finalEvent.editorSessionId ?? root?.editorSessionId,
        'lesson_id': finalEvent.lessonId ?? root?.lessonId,
        'timestamp_utc': finalEvent.wallTimeUtc,
        'root_cause': rootCause,
        'root_event_id': _safeEventId(root?.eventName),
        'intermediate_causes': intermediateCauses,
        'final_effect': finalEffect,
        'final_event_id': _safeEventId(finalEvent.eventName),
        'confidence': confidence,
        'elapsed_ms': elapsedMs.round(),
        'evidence_event_count': chainEvents.length,
        'evidence_event_ids': chainEvents
            .map((event) => _safeEventId(event.eventName))
            .toList(growable: false),
        'root_event_sequence': root?.sequence,
        'final_event_sequence': finalEvent.sequence,
      },
    );
    LessonEditorFrameTimingObserver.observeEditorTracePayload(payload);
    LessonEditorRuntimeTimelineCollector.observePayload(payload);
  }

  static bool _canCorrelate(
    _ObservedEditorEvent event,
    _ObservedEditorEvent finalEvent,
  ) {
    if (event.sequence > finalEvent.sequence) return false;
    if (finalEvent.monotonicMs - event.monotonicMs > _correlationWindowMs) {
      return false;
    }
    if (event.lessonId != null && finalEvent.lessonId != null) {
      return event.lessonId == finalEvent.lessonId;
    }
    if (event.editorSessionId != null && finalEvent.editorSessionId != null) {
      return event.editorSessionId == finalEvent.editorSessionId;
    }
    return true;
  }

  static _ObservedEditorEvent? _selectRootEvent(
    List<_ObservedEditorEvent> candidates,
    _ObservedEditorEvent finalEvent,
    String finalEffect,
  ) {
    final rootEvents = candidates
        .where((event) => _rootCauseFor(event) != 'Unknown')
        .toList(growable: false);
    if (rootEvents.isEmpty) return null;

    for (final rootCause in _preferredRootCauseOrder(finalEvent, finalEffect)) {
      final matches = rootEvents
          .where((event) => _rootCauseFor(event) == rootCause)
          .toList(growable: false);
      if (matches.isEmpty) continue;
      if (rootCause == 'User Action' || rootCause == 'Save Acknowledge') {
        return matches.last;
      }
      return matches.first;
    }
    return rootEvents.last;
  }

  static List<String> _preferredRootCauseOrder(
    _ObservedEditorEvent finalEvent,
    String finalEffect,
  ) {
    if (finalEffect == 'Editor Reset') {
      return const <String>[
        'Lesson Switch',
        'Explicit Reload',
        'Session Change',
        'Rehydration',
        'Provider Update',
        'Navigation',
        'Initialization',
      ];
    }
    if (finalEffect == 'Save Completed') {
      return const <String>[
        'User Action',
        'Save Acknowledge',
        'Network Response',
      ];
    }
    if (finalEffect == 'Focus Loss' ||
        finalEffect == 'Cursor Loss' ||
        finalEffect == 'Selection Loss' ||
        finalEffect == 'Controller Recreation') {
      return const <String>[
        'Navigation',
        'User Action',
        'Rehydration',
        'Lesson Switch',
        'Explicit Reload',
        'Provider Update',
        'Save Acknowledge',
        'Network Response',
      ];
    }
    if (finalEvent.eventName.contains('acknowledge_save')) {
      return const <String>[
        'Save Acknowledge',
        'User Action',
        'Network Response',
      ];
    }
    if (finalEffect == 'Network Wait') {
      return const <String>['Network Response'];
    }
    if (finalEvent.eventName.contains('lesson_media_refresh')) {
      return const <String>['Media Refresh'];
    }
    if (finalEvent.eventName.contains('upload_queue')) {
      return const <String>['Provider Update'];
    }
    if (finalEffect == 'Document Replacement') {
      return const <String>[
        'User Action',
        'Save Acknowledge',
        'Rehydration',
        'Network Response',
      ];
    }
    return const <String>[
      'User Action',
      'Provider Update',
      'Network Response',
      'Save Acknowledge',
      'Media Refresh',
      'Lesson Switch',
      'Explicit Reload',
      'Session Change',
      'Rehydration',
      'Navigation',
      'Initialization',
    ];
  }

  static List<_ObservedEditorEvent> _chainEventsBetween(
    _ObservedEditorEvent? root,
    _ObservedEditorEvent finalEvent,
    List<_ObservedEditorEvent> candidates,
  ) {
    final startSequence = root?.sequence ?? finalEvent.sequence;
    return candidates
        .where(
          (event) =>
              event.sequence >= startSequence &&
              event.sequence <= finalEvent.sequence,
        )
        .toList(growable: false);
  }

  static String _intermediateCauseLabel(_ObservedEditorEvent event) {
    final rootCause = _rootCauseFor(event);
    if (rootCause != 'Unknown') return rootCause;
    return _safeEventId(event.eventName)!;
  }

  static String? _safeEventId(String? eventName) {
    return eventName?.replaceAll('.', ':');
  }

  static String _rootCauseFor(_ObservedEditorEvent event) {
    final name = event.eventName;
    if (name.contains('lesson_title_change_observed') ||
        name.contains('replace_target_text') ||
        name.contains('formatting_action_requested') ||
        name.contains('media_insert_requested') ||
        name == 'course_editor.save.requested') {
      return 'User Action';
    }
    if (name.contains('explicit_reload')) {
      return 'Explicit Reload';
    }
    if (name.contains('selected_lesson_change') ||
        name.contains('selected_exercise_change')) {
      return 'Lesson Switch';
    }
    if (_isAuthSessionScopedProviderChurn(event) ||
        name.contains('session_change') ||
        name.contains('auth_session')) {
      return 'Session Change';
    }
    if (name.contains('provider.') ||
        name.contains('upload_queue_update_observed')) {
      return 'Provider Update';
    }
    if (name.startsWith('lesson_editor.network.') &&
        (name.endsWith('.completed') || name.endsWith('.failed'))) {
      return 'Network Response';
    }
    if (name.contains('acknowledge_save') ||
        name.contains('save.acknowledge')) {
      return 'Save Acknowledge';
    }
    if (name.contains('lesson_media_refresh') ||
        name.contains('lesson_media_poll')) {
      return 'Media Refresh';
    }
    if (name.contains('start_new_session') ||
        name.contains('finish_lesson_document_boot')) {
      return 'Rehydration';
    }
    if (name.contains('dispose')) return 'Navigation';
    if (name.contains('initState')) return 'Initialization';
    return 'Unknown';
  }

  static String? _finalEffectFor(_ObservedEditorEvent event) {
    final name = event.eventName;
    final data = event.data;
    if (name == 'lesson_document_editor.start_new_session.applied') {
      return 'Editor Reset';
    }
    if (name == 'lesson_document_editor.text_controller_dispose') {
      if (_isSelectedControlDisposed(data)) {
        return _isCollapsedSelection(data) ? 'Cursor Loss' : 'Selection Loss';
      }
      return 'Controller Recreation';
    }
    if (name == 'lesson_document_editor.focus_node_dispose' &&
        data['hadFocus'] == true) {
      return 'Focus Loss';
    }
    if (name == 'lesson_document_editor.focus_change' &&
        data['hasFocus'] == false) {
      return 'Focus Loss';
    }
    if (name == 'lesson_document_editor.apply_document.applied' ||
        name == 'course_editor.finish_lesson_document_boot.applied') {
      return 'Document Replacement';
    }
    if (name == 'course_editor.save.acknowledge_completed') {
      return 'Save Completed';
    }
    if (name.startsWith('lesson_editor.network.') &&
        (name.endsWith('.completed') || name.endsWith('.failed'))) {
      return 'Network Wait';
    }
    if (name == 'course_editor.lesson_media_refresh.completed') {
      return data['session_reset_as_consequence'] == true
          ? 'Editor Reset'
          : 'No User Impact';
    }
    if (name == 'course_editor.upload_queue_update_observed' ||
        name == 'course_editor.build' ||
        name == 'course_editor.lesson_editor_host.build' ||
        name == 'lesson_document_editor.build') {
      return 'Rebuild Only';
    }
    return null;
  }

  static bool _isSelectedControlDisposed(Map<String, Object?> data) {
    final controlKey = data['controlKey']?.toString();
    final selectedKey = data['selectedFocusTargetId']?.toString();
    return controlKey != null &&
        controlKey.isNotEmpty &&
        selectedKey != null &&
        selectedKey == controlKey;
  }

  static bool _isCollapsedSelection(Map<String, Object?> data) {
    final start = data['selectionStartOffset'];
    final end = data['selectionEndOffset'];
    return data['selectionIsValid'] == true &&
        start is num &&
        end is num &&
        start == end;
  }

  static bool _isAuthSessionScopedProviderChurn(_ObservedEditorEvent event) {
    if (!event.eventName.contains('provider.')) return false;
    return event.data['dependency_category'] == 'auth_session_scope' ||
        event.data['dependency_owner'] == 'auth_session_scope';
  }
}

final class _ObservedEditorEvent {
  const _ObservedEditorEvent({
    required this.eventName,
    required this.sequence,
    required this.monotonicMs,
    required this.wallTimeUtc,
    required this.startupTraceId,
    required this.data,
    required this.editorSessionId,
    required this.lessonId,
  });

  final String eventName;
  final int sequence;
  final double monotonicMs;
  final String wallTimeUtc;
  final String startupTraceId;
  final Map<String, Object?> data;
  final String? editorSessionId;
  final String? lessonId;

  static _ObservedEditorEvent? fromPayload(Map<String, Object?> payload) {
    final eventName = payload['event_name']?.toString();
    final sequence = payload['sequence'];
    final monotonicMs = payload['monotonic_ms'];
    if (eventName == null || sequence is! int || monotonicMs is! num) {
      return null;
    }
    final data = payload['data'] is Map
        ? Map<String, Object?>.from(payload['data']! as Map)
        : <String, Object?>{};
    return _ObservedEditorEvent(
      eventName: eventName,
      sequence: sequence,
      monotonicMs: monotonicMs.toDouble(),
      wallTimeUtc: payload['wall_time_utc']?.toString() ?? '',
      startupTraceId: payload['startup_trace_id']?.toString() ?? '',
      data: data,
      editorSessionId: _firstString(data, const <String>[
        'sessionId',
        'snapshotSessionId',
        'editor_session_id',
      ]),
      lessonId: _firstString(data, const <String>[
        'lessonId',
        'selectedLessonId',
        'sessionLessonId',
        'widgetLessonId',
        'hostLessonId',
        'targetId',
        'snapshotLessonId',
        'target_id',
      ]),
    );
  }

  static String? _firstString(Map<String, Object?> data, List<String> keys) {
    for (final key in keys) {
      final value = data[key]?.toString().trim();
      if (value != null && value.isNotEmpty && value != 'null') {
        return value;
      }
    }
    return null;
  }
}
