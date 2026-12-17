import 'package:aveli/core/observability/aveli_observability.dart';

class TeacherOperationsObservabilityContext {
  const TeacherOperationsObservabilityContext({
    required this.featureId,
    required this.featureAttemptId,
    required this.routeId,
    required this.routeClass,
  });

  final String featureId;
  final String featureAttemptId;
  final String routeId;
  final String routeClass;
}

void emitTeacherOperationsStartupEvent({
  required TeacherOperationsObservabilityContext? context,
  required String eventName,
  required String boundaryId,
  required String stage,
  required String owner,
  required String result,
  required String outcome,
  Map<String, Object?> data = const <String, Object?>{},
  String? requestId,
  String severity = ObservabilitySeverity.info,
  int level = 800,
}) {
  if (context == null) return;
  AveliObservability.emit(
    eventName: eventName,
    category: ObservabilityCategory.api,
    phase: 'teacher_communication_startup_diagnostic',
    owner: owner,
    outcome: outcome,
    severity: severity,
    level: level,
    trace: AveliObservability.traceContext(
      requestId: requestId,
      correlationId: context.featureAttemptId,
    ),
    consolePrefix: '[TCCUI]',
    data: <String, Object?>{
      'feature_id': context.featureId,
      'feature_attempt_id': context.featureAttemptId,
      'route_id': context.routeId,
      'route_class': context.routeClass,
      'boundary_id': boundaryId,
      'stage': stage,
      'result': result,
      ...data,
    },
  );
}

void emitTeacherOperationsTransportDiagnostic({
  required String eventName,
  required String requestId,
  required Map<String, Object?> data,
}) {
  AveliObservability.emit(
    eventName: eventName,
    category: ObservabilityCategory.api,
    phase: 'teacher_operations_transport_diagnostic',
    owner: 'teacher_operations_repository',
    outcome: 'failed',
    severity: ObservabilitySeverity.error,
    level: 900,
    trace: AveliObservability.traceContext(requestId: requestId),
    consolePrefix: '[TeacherOperations]',
    data: <String, Object?>{
      'feature_id': 'teacher_home',
      'route_id': 'teacher',
      'route_class': 'teacher_authenticated_dashboard',
      'boundary_id': 'teacher_operations_transport',
      'stage': 'transport',
      'result': 'failed',
      ...data,
    },
  );
}

String teacherOperationsTimingClass(int elapsedMs) {
  if (elapsedMs < 0) return 'invalid';
  if (elapsedMs < 500) return 'under_500ms';
  if (elapsedMs < 2000) return 'under_2s';
  if (elapsedMs < 10000) return 'under_10s';
  return 'over_10s';
}
