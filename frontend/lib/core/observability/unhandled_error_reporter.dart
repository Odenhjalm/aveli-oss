import 'package:aveli/core/observability/aveli_observability.dart';

void reportUnhandledError({
  required String source,
  required Object error,
  StackTrace? stackTrace,
}) {
  try {
    AveliObservability.emit(
      eventName: 'runtime.unhandled_error',
      category: ObservabilityCategory.runtime,
      phase: 'runtime',
      owner: 'global_error_containment',
      outcome: 'failed',
      severity: ObservabilitySeverity.error,
      level: 1000,
      data: <String, Object?>{
        'source': source,
        'failure_class': AveliObservability.failureClass(error),
        'error': error.toString(),
        'stack': stackTrace?.toString(),
      },
    );
  } catch (_) {
  }
}
