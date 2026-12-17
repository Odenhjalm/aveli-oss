import 'dart:convert';

import 'package:crypto/crypto.dart';

import 'aveli_observability.dart';
import 'lesson_editor_causal_chain.dart';
import 'lesson_editor_frame_timing_observer.dart';
import 'lesson_editor_runtime_timeline.dart';

const String _redacted = '<redacted>';

void emitLessonEditorTrace({
  required String eventName,
  required String phase,
  required String owner,
  Map<String, Object?> data = const <String, Object?>{},
  String outcome = 'mark',
  String severity = ObservabilitySeverity.debug,
  ObservabilityTraceContext? trace,
}) {
  final payload = AveliObservability.emit(
    eventName: eventName,
    category: ObservabilityCategory.editor,
    phase: phase,
    owner: owner,
    data: _sanitizeLessonEditorTraceData(data),
    outcome: outcome,
    severity: severity,
    trace: trace,
    consolePrefix: '[AveliEditorTrace]',
  );
  LessonEditorRuntimeTimelineCollector.observePayload(payload);
  LessonEditorCausalChainCorrelator.observe(payload);
  LessonEditorFrameTimingObserver.observeEditorTracePayload(payload);
}

void emitLessonEditorApiTrace({
  required String eventName,
  required String phase,
  required String owner,
  Map<String, Object?> data = const <String, Object?>{},
  String outcome = 'mark',
  String severity = ObservabilitySeverity.debug,
  ObservabilityTraceContext? trace,
}) {
  final payload = AveliObservability.emit(
    eventName: eventName,
    category: ObservabilityCategory.api,
    phase: phase,
    owner: owner,
    data: _sanitizeLessonEditorTraceData(data),
    outcome: outcome,
    severity: severity,
    trace: trace,
    consolePrefix: '[AveliEditorTrace]',
  );
  LessonEditorRuntimeTimelineCollector.observePayload(payload);
  LessonEditorCausalChainCorrelator.observe(payload);
  LessonEditorFrameTimingObserver.observeEditorTracePayload(payload);
}

String stableTraceHash(String value) {
  return sha256.convert(utf8.encode(value)).toString();
}

Map<String, Object?> _sanitizeLessonEditorTraceData(Map<String, Object?> data) {
  return <String, Object?>{
    for (final entry in data.entries)
      entry.key: _sanitizeLessonEditorTraceValue(entry.value, key: entry.key),
  };
}

Object? _sanitizeLessonEditorTraceValue(Object? value, {required String key}) {
  final normalizedKey = key.toLowerCase();
  if (_mustRedactLessonEditorKey(normalizedKey)) {
    return _redacted;
  }
  if (value is Map) {
    return <String, Object?>{
      for (final entry in value.entries)
        entry.key.toString(): _sanitizeLessonEditorTraceValue(
          entry.value,
          key: entry.key.toString(),
        ),
    };
  }
  if (value is Iterable) {
    return value
        .map(
          (item) => _sanitizeLessonEditorTraceValue(item, key: normalizedKey),
        )
        .toList(growable: false);
  }
  return value;
}

bool _mustRedactLessonEditorKey(String key) {
  final compactKey = key.replaceAll('_', '');
  if (key.endsWith('_id') ||
      key.endsWith('_ids') ||
      key.endsWith('_count') ||
      key.endsWith('_length') ||
      key.endsWith('_present') ||
      key.endsWith('_changed') ||
      key.endsWith('_hash') ||
      key.endsWith('_status') ||
      key.endsWith('_category') ||
      key.endsWith('_class') ||
      key.endsWith('_offset') ||
      key.endsWith('_revision') ||
      compactKey.endsWith('id') ||
      compactKey.endsWith('ids') ||
      compactKey.endsWith('count') ||
      compactKey.endsWith('length') ||
      compactKey.endsWith('present') ||
      compactKey.endsWith('changed') ||
      compactKey.endsWith('hash') ||
      compactKey.endsWith('status') ||
      compactKey.endsWith('category') ||
      compactKey.endsWith('class') ||
      compactKey.endsWith('offset') ||
      compactKey.endsWith('revision')) {
    return false;
  }
  if (key == 'reason' ||
      key == 'phase' ||
      key == 'trigger' ||
      key == 'outcome' ||
      key == 'dirty' ||
      key == 'enabled' ||
      key == 'mounted' ||
      key == 'has_focus' ||
      key == 'has_intervening_edits' ||
      key == 'backend_document_applied' ||
      key == 'session_reset_as_consequence' ||
      key == 'document_ready_gate_open') {
    return false;
  }
  return key.contains('title') ||
      key.contains('text') ||
      key.contains('content_document') ||
      key.contains('raw_content') ||
      key.contains('payload') ||
      key.contains('url') ||
      key.contains('filename') ||
      key.contains('signed') ||
      key.contains('etag') ||
      key.contains('token');
}
