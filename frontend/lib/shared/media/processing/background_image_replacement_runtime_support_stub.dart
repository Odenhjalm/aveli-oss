import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';
import 'package:aveli/shared/media/processing/video_processing_runtime_support.dart';

VideoProcessingRuntimeSupport backgroundImageReplacementRuntimeSupport({
  TeacherPresenceQualityDiagnosticsSink? diagnosticsSink,
}) {
  final stopwatch = Stopwatch()..start();
  const support = VideoProcessingRuntimeSupport.unavailable(
    'video_processing_capability.web_bridge_unavailable',
  );
  diagnosticsSink?.call(
    TeacherPresenceQualityDiagnostic(
      eventName: 'teacher_presence_web_bridge_readiness_checked',
      boundary: 'js_bridge_readiness',
      durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
      outcome: 'unsupported',
      data: <String, Object?>{
        'processor_mode': 'image',
        'bridge_name': 'AveliLiveKitBackgroundBlur',
        'bridge_present': false,
        'runtime_surface': 'stub',
        'reason_code': support.reasonCode,
      },
    ),
  );
  return support;
}

bool isBackgroundImageReplacementRuntimeAvailable() {
  return backgroundImageReplacementRuntimeSupport().available;
}
