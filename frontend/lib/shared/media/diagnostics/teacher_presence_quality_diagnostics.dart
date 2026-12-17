import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/observability/aveli_observability.dart';

typedef TeacherPresenceQualityDiagnosticsSink =
    void Function(TeacherPresenceQualityDiagnostic diagnostic);

final teacherPresenceQualityDiagnosticsEnabledProvider = Provider<bool>((ref) {
  const enabledByFlag = bool.fromEnvironment(
    'AVELI_TEACHER_PRESENCE_QUALITY_DIAGNOSTICS',
  );
  if (kReleaseMode) {
    return enabledByFlag;
  }
  return const bool.fromEnvironment(
    'AVELI_TEACHER_PRESENCE_QUALITY_DIAGNOSTICS',
    defaultValue: true,
  );
});

final teacherPresenceQualityDiagnosticsSinkProvider =
    Provider<TeacherPresenceQualityDiagnosticsSink?>((ref) {
      if (!ref.watch(teacherPresenceQualityDiagnosticsEnabledProvider)) {
        return null;
      }
      return emitTeacherPresenceQualityDiagnostic;
    });

@immutable
final class TeacherPresenceQualityDiagnostic {
  const TeacherPresenceQualityDiagnostic({
    required this.eventName,
    required this.boundary,
    this.data = const <String, Object?>{},
    this.durationMs,
    this.outcome = 'mark',
    this.severity = ObservabilitySeverity.debug,
  });

  final String eventName;
  final String boundary;
  final Map<String, Object?> data;
  final int? durationMs;
  final String outcome;
  final String severity;

  Map<String, Object?> toData() {
    return <String, Object?>{
      'boundary': boundary,
      if (durationMs != null) 'duration_ms': durationMs,
      ...data,
    };
  }
}

void emitTeacherPresenceQualityDiagnostic(
  TeacherPresenceQualityDiagnostic diagnostic,
) {
  AveliObservability.emit(
    eventName: diagnostic.eventName,
    category: ObservabilityCategory.media,
    phase: 'teacher_presence_quality',
    owner: 'teacher_presence',
    outcome: diagnostic.outcome,
    severity: diagnostic.severity,
    level: 500,
    data: diagnostic.toData(),
  );
}

int teacherPresenceElapsedMilliseconds(Stopwatch stopwatch) {
  return stopwatch.elapsedMicroseconds ~/ 1000;
}

Map<String, Object?> teacherPresenceTrackSettingsData(
  Object? rawSettings, {
  required String prefix,
}) {
  if (rawSettings is! Map) {
    return <String, Object?>{'${prefix}_settings_available': false};
  }
  final frameRate = rawSettings['frameRate'] ?? rawSettings['frame_rate'];
  return <String, Object?>{
    '${prefix}_settings_available': true,
    if (rawSettings['width'] != null) '${prefix}_width': rawSettings['width'],
    if (rawSettings['height'] != null)
      '${prefix}_height': rawSettings['height'],
    if (frameRate != null) '${prefix}_frame_rate': frameRate,
    if (rawSettings['aspectRatio'] != null)
      '${prefix}_aspect_ratio': rawSettings['aspectRatio'],
    if (rawSettings['facingMode'] != null)
      '${prefix}_facing_mode': rawSettings['facingMode'],
    '${prefix}_device_id_present':
        rawSettings['deviceId'] != null || rawSettings['device_id'] != null,
  };
}
