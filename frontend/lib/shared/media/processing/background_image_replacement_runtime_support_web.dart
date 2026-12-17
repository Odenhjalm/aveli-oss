import 'dart:js_interop';
import 'dart:js_interop_unsafe';

import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';
import 'package:aveli/shared/media/processing/video_processing_runtime_support.dart';

VideoProcessingRuntimeSupport backgroundImageReplacementRuntimeSupport({
  TeacherPresenceQualityDiagnosticsSink? diagnosticsSink,
}) {
  final stopwatch = Stopwatch()..start();
  try {
    final bridge = globalContext.getProperty<JSAny?>(
      'AveliLiveKitBackgroundBlur'.toJS,
    );
    if (bridge == null) {
      const support = VideoProcessingRuntimeSupport.unavailable(
        'video_processing_capability.web_bridge_missing',
      );
      _emitBridgeReadiness(
        diagnosticsSink,
        stopwatch,
        support,
        bridgePresent: false,
        outcome: 'unsupported',
      );
      return support;
    }
    final supported = (bridge as JSObject).callMethod<JSAny?>(
      'isImageReplacementSupported'.toJS,
    );
    if ((supported as JSBoolean?)?.toDart ?? false) {
      const support = VideoProcessingRuntimeSupport.available();
      _emitBridgeReadiness(
        diagnosticsSink,
        stopwatch,
        support,
        bridgePresent: true,
        outcome: 'success',
      );
      return support;
    }
    const support = VideoProcessingRuntimeSupport.unavailable(
      'video_processing_capability.background_image_replacement_browser_surface_unsupported',
    );
    _emitBridgeReadiness(
      diagnosticsSink,
      stopwatch,
      support,
      bridgePresent: true,
      outcome: 'unsupported',
    );
    return support;
  } catch (error) {
    const support = VideoProcessingRuntimeSupport.unavailable(
      'video_processing_capability.background_image_replacement_bridge_inspection_failed',
    );
    _emitBridgeReadiness(
      diagnosticsSink,
      stopwatch,
      support,
      bridgePresent: null,
      outcome: 'failure',
      error: error,
    );
    return support;
  }
}

bool isBackgroundImageReplacementRuntimeAvailable() {
  return backgroundImageReplacementRuntimeSupport().available;
}

void _emitBridgeReadiness(
  TeacherPresenceQualityDiagnosticsSink? diagnosticsSink,
  Stopwatch stopwatch,
  VideoProcessingRuntimeSupport support, {
  required bool? bridgePresent,
  required String outcome,
  Object? error,
}) {
  diagnosticsSink?.call(
    TeacherPresenceQualityDiagnostic(
      eventName: 'teacher_presence_web_bridge_readiness_checked',
      boundary: 'js_bridge_readiness',
      durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
      outcome: outcome,
      data: <String, Object?>{
        'processor_mode': 'image',
        'bridge_name': 'AveliLiveKitBackgroundBlur',
        if (bridgePresent != null) 'bridge_present': bridgePresent,
        'runtime_surface': 'flutter_web',
        'bridge_supported': support.available,
        'reason_code': support.reasonCode,
        if (error != null) 'failure_class': error.runtimeType.toString(),
      },
    ),
  );
}
